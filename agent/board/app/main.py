"""Situation Board API — settings, monitors, alerts, investigate."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db
from .grafana_alerting import make_client
from .investigate import run_investigation
from .monitors import MONITOR_TEMPLATES

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"


class SettingsUpdate(BaseModel):
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    grafana_url: str | None = None
    grafana_token: str | None = None
    infrastructure: str | None = None
    service_map: str | None = None
    runbook_notes: str | None = None
    investigation_hints: str | None = None


class MonitorUpdate(BaseModel):
    enabled: bool | None = None
    threshold: float | None = None
    for_duration: str | None = None
    sync: bool = True


class InvestigateRequest(BaseModel):
    alert: dict[str, Any]
    optional_note: str = ""


async def seed_monitors() -> None:
    existing = {m["id"] for m in await db.list_monitors()}
    for t in MONITOR_TEMPLATES:
        if t["id"] not in existing:
            await db.upsert_monitor(
                {
                    "id": t["id"],
                    "name": t["name"],
                    "monitor_type": t["monitor_type"],
                    "target": t["target"],
                    "enabled": t["enabled"],
                    "threshold": t["threshold"],
                    "for_duration": t["for_duration"],
                    "promql": t["promql"],
                    "grafana_rule_uid": "",
                }
            )


async def sync_all_monitors_to_grafana() -> dict[str, Any]:
    settings = await db.get_settings(include_secrets=True)
    client = await make_client(settings)
    results = []
    for m in await db.list_monitors():
        try:
            uid = await client.upsert_rule(m)
            await db.update_monitor_fields(m["id"], {"grafana_rule_uid": uid})
            results.append({"id": m["id"], "uid": uid, "ok": True})
        except Exception as e:  # noqa: BLE001
            log.exception("sync failed for %s", m["id"])
            results.append({"id": m["id"], "ok": False, "error": str(e)})
    return {"results": results}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await db.init_db()
    await seed_monitors()
    # Best-effort initial sync (Grafana may not be ready yet on first boot)
    async def _bg_sync():
        await asyncio.sleep(5)
        try:
            await sync_all_monitors_to_grafana()
            log.info("Initial Grafana alert rule sync done")
        except Exception:  # noqa: BLE001
            log.warning("Initial Grafana sync failed — use Sync button later", exc_info=True)

    asyncio.create_task(_bg_sync())
    yield


app = FastAPI(title="Grafana Agent Situation Board", lifespan=lifespan)


@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/settings")
async def get_settings():
    return await db.get_settings(include_secrets=False)


@app.put("/api/settings")
async def put_settings(body: SettingsUpdate):
    return await db.update_settings(body.model_dump(exclude_unset=True))


@app.get("/api/monitors")
async def get_monitors():
    monitors = await db.list_monitors()
    # Attach template metadata
    meta = {t["id"]: t for t in MONITOR_TEMPLATES}
    for m in monitors:
        t = meta.get(m["id"], {})
        m["unit"] = t.get("unit", "")
        m["description"] = t.get("description", "")
    return {"monitors": monitors}


@app.patch("/api/monitors/{monitor_id}")
async def patch_monitor(monitor_id: str, body: MonitorUpdate):
    updated = await db.update_monitor_fields(
        monitor_id,
        body.model_dump(exclude_unset=True, exclude={"sync"}),
    )
    if not updated:
        raise HTTPException(404, "monitor not found")
    sync_result = None
    if body.sync:
        settings = await db.get_settings(include_secrets=True)
        client = await make_client(settings)
        try:
            uid = await client.upsert_rule(updated)
            updated = await db.update_monitor_fields(monitor_id, {"grafana_rule_uid": uid})
            sync_result = {"ok": True, "uid": uid}
        except Exception as e:  # noqa: BLE001
            sync_result = {"ok": False, "error": str(e)}
    return {"monitor": updated, "grafana_sync": sync_result}


@app.post("/api/monitors/sync")
async def sync_monitors():
    return await sync_all_monitors_to_grafana()


@app.get("/api/alerts")
async def get_alerts():
    settings = await db.get_settings(include_secrets=True)
    enabled_ids = {m["id"] for m in await db.list_monitors() if m["enabled"]}
    try:
        client = await make_client(settings)
        alerts = await client.list_firing_alerts()
    except Exception as e:  # noqa: BLE001
        return {"alerts": [], "error": str(e)}
    filtered = [a for a in alerts if a.get("monitor_id") in enabled_ids]
    return {"alerts": filtered}


@app.post("/api/investigate")
async def investigate(body: InvestigateRequest):
    settings = await db.get_settings(include_secrets=True)
    if not settings.get("llm_api_key"):
        raise HTTPException(400, "LLM API key is not set. Configure it in Settings.")

    monitors = {m["id"]: m for m in await db.list_monitors()}
    mid = body.alert.get("monitor_id", "")
    promql = monitors.get(mid, {}).get("promql")

    result = await run_investigation(body.alert, body.optional_note, promql=promql)
    return result


@app.get("/api/investigations")
async def investigations():
    return {"investigations": await db.list_investigations()}


@app.get("/api/investigations/{inv_id}")
async def investigation(inv_id: str):
    item = await db.get_investigation(inv_id)
    if not item:
        raise HTTPException(404, "not found")
    return item


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")

