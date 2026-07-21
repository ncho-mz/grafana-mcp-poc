"""SQLite persistence for settings, monitors, and investigation reports."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import aiosqlite

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "agent.db"


async def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "reports").mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                llm_provider TEXT NOT NULL DEFAULT 'openai',
                llm_model TEXT NOT NULL DEFAULT 'gpt-4o-mini',
                llm_base_url TEXT NOT NULL DEFAULT '',
                llm_api_key TEXT NOT NULL DEFAULT '',
                grafana_url TEXT NOT NULL DEFAULT '',
                grafana_token TEXT NOT NULL DEFAULT '',
                infrastructure TEXT NOT NULL DEFAULT '',
                service_map TEXT NOT NULL DEFAULT '',
                runbook_notes TEXT NOT NULL DEFAULT '',
                investigation_hints TEXT NOT NULL DEFAULT ''
            );
            INSERT OR IGNORE INTO settings (id) VALUES (1);

            CREATE TABLE IF NOT EXISTS monitors (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                monitor_type TEXT NOT NULL,
                target TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                threshold REAL NOT NULL,
                for_duration TEXT NOT NULL DEFAULT '5m',
                promql TEXT NOT NULL,
                grafana_rule_uid TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS investigations (
                id TEXT PRIMARY KEY,
                monitor_id TEXT NOT NULL DEFAULT '',
                alert_fingerprint TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                optional_note TEXT NOT NULL DEFAULT '',
                alert_json TEXT NOT NULL DEFAULT '{}',
                report_md TEXT NOT NULL DEFAULT '',
                evidence_json TEXT NOT NULL DEFAULT '[]',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        await db.commit()


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}...{value[-4:]}"


async def get_settings(include_secrets: bool = False) -> dict[str, Any]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM settings WHERE id = 1")
        row = await cur.fetchone()
    data = dict(row) if row else {}
    if not include_secrets:
        data["llm_api_key_set"] = bool(data.get("llm_api_key"))
        data["llm_api_key_masked"] = mask_secret(data.get("llm_api_key", ""))
        data["grafana_token_set"] = bool(data.get("grafana_token"))
        data["grafana_token_masked"] = mask_secret(data.get("grafana_token", ""))
        data.pop("llm_api_key", None)
        data.pop("grafana_token", None)
    return data


async def update_settings(payload: dict[str, Any]) -> dict[str, Any]:
    current = await get_settings(include_secrets=True)
    fields = [
        "llm_provider",
        "llm_model",
        "llm_base_url",
        "infrastructure",
        "service_map",
        "runbook_notes",
        "investigation_hints",
        "grafana_url",
    ]
    for key in fields:
        if key in payload and payload[key] is not None:
            current[key] = payload[key]

    # Only overwrite secrets when a non-empty value is provided
    if payload.get("llm_api_key"):
        current["llm_api_key"] = payload["llm_api_key"]
    if payload.get("grafana_token"):
        current["grafana_token"] = payload["grafana_token"]

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            UPDATE settings SET
              llm_provider=?, llm_model=?, llm_base_url=?, llm_api_key=?,
              grafana_url=?, grafana_token=?,
              infrastructure=?, service_map=?, runbook_notes=?, investigation_hints=?
            WHERE id=1
            """,
            (
                current["llm_provider"],
                current["llm_model"],
                current.get("llm_base_url", ""),
                current.get("llm_api_key", ""),
                current.get("grafana_url", ""),
                current.get("grafana_token", ""),
                current.get("infrastructure", ""),
                current.get("service_map", ""),
                current.get("runbook_notes", ""),
                current.get("investigation_hints", ""),
            ),
        )
        await db.commit()
    return await get_settings(include_secrets=False)


async def list_monitors() -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM monitors ORDER BY monitor_type, name")
        rows = await cur.fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["enabled"] = bool(item["enabled"])
        out.append(item)
    return out


async def upsert_monitor(monitor: dict[str, Any]) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO monitors (
              id, name, monitor_type, target, enabled, threshold, for_duration,
              promql, grafana_rule_uid, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
              name=excluded.name,
              monitor_type=excluded.monitor_type,
              target=excluded.target,
              enabled=excluded.enabled,
              threshold=excluded.threshold,
              for_duration=excluded.for_duration,
              promql=excluded.promql,
              grafana_rule_uid=excluded.grafana_rule_uid,
              updated_at=CURRENT_TIMESTAMP
            """,
            (
                monitor["id"],
                monitor["name"],
                monitor["monitor_type"],
                monitor["target"],
                1 if monitor.get("enabled", True) else 0,
                monitor["threshold"],
                monitor.get("for_duration", "5m"),
                monitor["promql"],
                monitor.get("grafana_rule_uid", ""),
            ),
        )
        await db.commit()


async def update_monitor_fields(monitor_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    monitors = {m["id"]: m for m in await list_monitors()}
    if monitor_id not in monitors:
        return None
    m = monitors[monitor_id]
    if "enabled" in fields and fields["enabled"] is not None:
        m["enabled"] = bool(fields["enabled"])
    if "threshold" in fields and fields["threshold"] is not None:
        m["threshold"] = float(fields["threshold"])
    if "for_duration" in fields and fields["for_duration"]:
        m["for_duration"] = fields["for_duration"]
    if "grafana_rule_uid" in fields:
        m["grafana_rule_uid"] = fields["grafana_rule_uid"] or ""
    await upsert_monitor(m)
    return m


async def save_investigation(inv: dict[str, Any]) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO investigations (
              id, monitor_id, alert_fingerprint, status, optional_note,
              alert_json, report_md, evidence_json, error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
              status=excluded.status,
              report_md=excluded.report_md,
              evidence_json=excluded.evidence_json,
              error=excluded.error,
              updated_at=CURRENT_TIMESTAMP
            """,
            (
                inv["id"],
                inv.get("monitor_id", ""),
                inv.get("alert_fingerprint", ""),
                inv["status"],
                inv.get("optional_note", ""),
                json.dumps(inv.get("alert", {})),
                inv.get("report_md", ""),
                json.dumps(inv.get("evidence", [])),
                inv.get("error", ""),
            ),
        )
        await db.commit()
    if inv.get("report_md"):
        report_path = DATA_DIR / "reports" / f"{inv['id']}.md"
        report_path.write_text(inv["report_md"], encoding="utf-8")


async def get_investigation(inv_id: str) -> dict[str, Any] | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM investigations WHERE id = ?", (inv_id,))
        row = await cur.fetchone()
    if not row:
        return None
    item = dict(row)
    item["alert"] = json.loads(item.pop("alert_json") or "{}")
    item["evidence"] = json.loads(item.pop("evidence_json") or "[]")
    return item


async def list_investigations(limit: int = 20) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM investigations ORDER BY updated_at DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["alert"] = json.loads(item.pop("alert_json") or "{}")
        item["evidence"] = json.loads(item.pop("evidence_json") or "[]")
        out.append(item)
    return out

