const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];

let pendingAlert = null;

function switchView(name) {
  $$(".view").forEach((v) => v.classList.remove("active"));
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.view === name));
  $(`#view-${name}`).classList.add("active");
}

$$(".tab").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});

$("#btn-refresh").addEventListener("click", () => {
  loadAlerts();
  loadInvestigations();
  loadMonitors();
});

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  let data;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = { raw: text };
  }
  if (!res.ok) {
    const msg = data.detail || data.error || res.statusText;
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

async function loadSettings() {
  const s = await api("/api/settings");
  const form = $("#settings-form");
  form.llm_provider.value = s.llm_provider || "openai";
  form.llm_model.value = s.llm_model || "";
  form.llm_base_url.value = s.llm_base_url || "";
  form.grafana_url.value = s.grafana_url || "";
  form.infrastructure.value = s.infrastructure || "";
  form.service_map.value = s.service_map || "";
  form.runbook_notes.value = s.runbook_notes || "";
  form.investigation_hints.value = s.investigation_hints || "";
  $("#llm-key-mask").textContent = s.llm_api_key_set
    ? `saved: ${s.llm_api_key_masked}`
    : "not set";
  $("#gf-token-mask").textContent = s.grafana_token_set
    ? `saved: ${s.grafana_token_masked}`
    : "using env / admin fallback";
}

$("#settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const body = {
    llm_provider: form.llm_provider.value,
    llm_model: form.llm_model.value,
    llm_base_url: form.llm_base_url.value,
    grafana_url: form.grafana_url.value,
    infrastructure: form.infrastructure.value,
    service_map: form.service_map.value,
    runbook_notes: form.runbook_notes.value,
    investigation_hints: form.investigation_hints.value,
  };
  if (form.llm_api_key.value) body.llm_api_key = form.llm_api_key.value;
  if (form.grafana_token.value) body.grafana_token = form.grafana_token.value;
  try {
    await api("/api/settings", { method: "PUT", body: JSON.stringify(body) });
    form.llm_api_key.value = "";
    form.grafana_token.value = "";
    $("#settings-status").textContent = "Saved";
    await loadSettings();
  } catch (err) {
    $("#settings-status").textContent = err.message;
  }
});

async function loadMonitors() {
  const { monitors } = await api("/api/monitors");
  const wrap = $("#monitor-list");
  wrap.innerHTML = `
    <table>
      <thead>
        <tr>
          <th>On</th>
          <th>Name</th>
          <th>Type</th>
          <th>Target</th>
          <th>Threshold</th>
          <th>For</th>
          <th></th>
        </tr>
      </thead>
      <tbody>
        ${monitors
          .map(
            (m) => `
          <tr data-id="${m.id}">
            <td><input type="checkbox" class="en" ${m.enabled ? "checked" : ""} /></td>
            <td>
              <strong>${escapeHtml(m.name)}</strong>
              <div class="meta">${escapeHtml(m.description || "")}</div>
            </td>
            <td>${escapeHtml(m.monitor_type)}</td>
            <td>${escapeHtml(m.target)}</td>
            <td><input class="thresh" type="number" step="any" value="${m.threshold}" /></td>
            <td><input class="for-dur" type="text" value="${escapeHtml(m.for_duration)}" /></td>
            <td><button type="button" class="save-mon primary">Save</button></td>
          </tr>`
          )
          .join("")}
      </tbody>
    </table>`;

  wrap.querySelectorAll(".save-mon").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const tr = btn.closest("tr");
      const id = tr.dataset.id;
      const body = {
        enabled: tr.querySelector(".en").checked,
        threshold: parseFloat(tr.querySelector(".thresh").value),
        for_duration: tr.querySelector(".for-dur").value,
        sync: true,
      };
      btn.disabled = true;
      try {
        const res = await api(`/api/monitors/${id}`, {
          method: "PATCH",
          body: JSON.stringify(body),
        });
        const sync = res.grafana_sync;
        $("#sync-status").textContent = sync?.ok
          ? `Synced ${id} → Grafana uid ${sync.uid}`
          : `Saved locally; Grafana sync failed: ${sync?.error || "unknown"}`;
      } catch (err) {
        $("#sync-status").textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });
  });
}

$("#btn-sync").addEventListener("click", async () => {
  $("#sync-status").textContent = "Syncing...";
  try {
    const res = await api("/api/monitors/sync", { method: "POST" });
    const ok = res.results.filter((r) => r.ok).length;
    const bad = res.results.filter((r) => !r.ok);
    $("#sync-status").textContent =
      `Synced ${ok}/${res.results.length}` +
      (bad.length ? ` — errors: ${bad.map((b) => b.id + ": " + b.error).join("; ")}` : "");
    await loadMonitors();
  } catch (err) {
    $("#sync-status").textContent = err.message;
  }
});

async function loadAlerts() {
  const el = $("#alert-list");
  const err = $("#alert-error");
  err.textContent = "";
  try {
    const data = await api("/api/alerts");
    if (data.error) err.textContent = data.error;
    const alerts = data.alerts || [];
    if (!alerts.length) {
      el.innerHTML = `<div class="card"><div><h3>No firing alerts</h3><p class="meta">Enabled monitors with Alerting state = Alerting will appear here.</p></div></div>`;
      return;
    }
    el.innerHTML = alerts
      .map(
        (a) => `
      <div class="card">
        <div>
          <span class="badge firing">${escapeHtml(a.state || "alerting")}</span>
          <h3>${escapeHtml(a.alertname || a.monitor_id || "alert")}</h3>
          <div class="meta">
            monitor: ${escapeHtml(a.monitor_id)} · target: ${escapeHtml(a.target)} · severity: ${escapeHtml(a.severity)}<br/>
            since: ${escapeHtml(a.activeAt || "-")} · value: ${escapeHtml(String(a.value ?? "-"))}
          </div>
        </div>
        <button type="button" class="primary inv-btn" data-alert='${escapeAttr(JSON.stringify(a))}'>Investigate</button>
      </div>`
      )
      .join("");
    el.querySelectorAll(".inv-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        pendingAlert = JSON.parse(btn.dataset.alert);
        $("#modal-alert-summary").textContent =
          `${pendingAlert.alertname || pendingAlert.monitor_id} (${pendingAlert.target})`;
        $("#optional-note").value = "";
        $("#investigate-modal").showModal();
      });
    });
  } catch (e) {
    err.textContent = e.message;
    el.innerHTML = "";
  }
}

$("#investigate-form").addEventListener("submit", async (e) => {
  const val = e.submitter?.value;
  if (val === "cancel" || !pendingAlert) return;
  e.preventDefault();
  const note = $("#optional-note").value;
  $("#investigate-modal").close();
  try {
    const inv = await api("/api/investigate", {
      method: "POST",
      body: JSON.stringify({ alert: pendingAlert, optional_note: note }),
    });
    showReport(inv);
    await loadInvestigations();
  } catch (err) {
    alert(err.message);
  }
});

async function loadInvestigations() {
  const { investigations } = await api("/api/investigations");
  const el = $("#inv-list");
  if (!investigations.length) {
    el.innerHTML = `<div class="card"><div class="meta">No investigations yet.</div></div>`;
    return;
  }
  el.innerHTML = investigations
    .map(
      (i) => `
    <div class="card">
      <div>
        <span class="badge ${i.status === "report_ready" ? "ready" : ""}">${escapeHtml(i.status)}</span>
        <h3>${escapeHtml(i.monitor_id || i.id)}</h3>
        <div class="meta">${escapeHtml(i.updated_at || i.created_at || "")}${i.error ? " · " + escapeHtml(i.error) : ""}</div>
      </div>
      <button type="button" class="ghost open-inv" data-id="${escapeAttr(i.id)}">Open</button>
    </div>`
    )
    .join("");
  el.querySelectorAll(".open-inv").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const inv = await api(`/api/investigations/${btn.dataset.id}`);
      showReport(inv);
    });
  });
}

function showReport(inv) {
  $("#report-body").textContent = inv.report_md || inv.error || "(empty)";
  $("#report-modal").showModal();
}
$("#close-report").addEventListener("click", () => $("#report-modal").close());

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}
function escapeAttr(s) {
  return escapeHtml(s).replaceAll("'", "&#39;");
}

(async function init() {
  await loadSettings();
  await loadMonitors();
  await loadAlerts();
  await loadInvestigations();
  setInterval(() => {
    if ($("#view-board").classList.contains("active")) {
      loadAlerts();
    }
  }, 20000);
})();

