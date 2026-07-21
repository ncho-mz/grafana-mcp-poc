"""Investigate pipeline: context + LGTM evidence + LLM report."""

from __future__ import annotations

import uuid
from typing import Any

from . import db, llm
from .lgtm import gather_evidence


SYSTEM_PROMPT = """You are an SRE investigation assistant for an OpenTelemetry Demo + Grafana LGTM stack.
Rules:
1. Only draw conclusions that are supported by the Evidence section below. If evidence is missing or empty, say so and do not invent numbers.
2. Treat Agent Context as hypothesis guidance only — never treat it as observed data.
3. Prefer concrete citations: quote PromQL/LogQL results from Evidence.
4. Output markdown with sections: Summary, Timeline/Impact, Likely cause, Evidence citations, Next checks, Deep links.
"""


async def run_investigation(
    alert: dict[str, Any],
    optional_note: str = "",
    promql: str | None = None,
) -> dict[str, Any]:
    inv_id = str(uuid.uuid4())
    settings = await db.get_settings(include_secrets=True)
    inv = {
        "id": inv_id,
        "monitor_id": alert.get("monitor_id", ""),
        "alert_fingerprint": alert.get("fingerprint", ""),
        "status": "investigating",
        "optional_note": optional_note,
        "alert": alert,
        "report_md": "",
        "evidence": [],
        "error": "",
    }
    await db.save_investigation(inv)

    try:
        evidence = await gather_evidence(alert, promql=promql)
        inv["evidence"] = evidence

        context_block = "\n".join(
            [
                "## Agent Context",
                f"### Infrastructure\n{settings.get('infrastructure') or '(empty)'}",
                f"### Service map\n{settings.get('service_map') or '(empty)'}",
                f"### Runbook notes\n{settings.get('runbook_notes') or '(empty)'}",
                f"### Investigation hints\n{settings.get('investigation_hints') or '(empty)'}",
            ]
        )
        evidence_block = "\n\n".join(
            [
                f"### {e['name']} ({e['source']})\nQuery: `{e.get('query','')}`\nResult:\n```\n{e.get('summary','')}\n```"
                for e in evidence
            ]
        )
        user_prompt = f"""Alert JSON:
```json
{alert}
```

Optional note from operator: {optional_note or '(none)'}

{context_block}

## Evidence
{evidence_block}
"""
        report = await llm.chat_completion(settings, SYSTEM_PROMPT, user_prompt)
        inv["report_md"] = report
        inv["status"] = "report_ready"
        await db.save_investigation(inv)
        return inv
    except Exception as e:  # noqa: BLE001
        inv["status"] = "error"
        inv["error"] = str(e)
        inv["report_md"] = f"# Investigation failed\n\n`{e}`\n"
        await db.save_investigation(inv)
        return inv

