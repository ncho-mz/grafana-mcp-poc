"""Grafana Unified Alerting client — sync monitors to Alert rules."""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

log = logging.getLogger(__name__)

FOLDER_TITLE = "agent-monitors"
FOLDER_UID = "agent-monitors"
RULE_GROUP = "agent-monitors"
PROMETHEUS_DS_UID = os.environ.get("PROMETHEUS_DS_UID", "prometheus-poc")
MANAGED_BY = "agent-board"


class GrafanaAlertingClient:
    def __init__(self, base_url: str, token: str):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "X-Disable-Provenance": "true",
        }

    async def ensure_folder(self) -> str:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/api/folders/{FOLDER_UID}",
                headers=self._headers(),
            )
            if r.status_code == 200:
                return FOLDER_UID
            r = await client.post(
                f"{self.base_url}/api/folders",
                headers=self._headers(),
                json={"uid": FOLDER_UID, "title": FOLDER_TITLE},
            )
            if r.status_code not in (200, 201):
                # maybe exists under different path
                if r.status_code == 409:
                    return FOLDER_UID
                r.raise_for_status()
            return FOLDER_UID

    def build_rule(self, monitor: dict[str, Any], folder_uid: str) -> dict[str, Any]:
        threshold = float(monitor["threshold"])
        uid = f"agent-{monitor['id']}"[:40]
        title = monitor["name"]
        for_duration = monitor.get("for_duration") or "5m"
        promql = monitor["promql"]

        return {
            "uid": uid,
            "title": title,
            "ruleGroup": RULE_GROUP,
            "folderUID": folder_uid,
            "orgID": 1,
            "condition": "C",
            "noDataState": "OK",
            "execErrState": "OK",
            "for": for_duration,
            "annotations": {
                "summary": f"{title} threshold {threshold}",
                "description": monitor.get("description", title),
                "monitor_id": monitor["id"],
            },
            "labels": {
                "managed_by": MANAGED_BY,
                "monitor_id": monitor["id"],
                "monitor_type": monitor["monitor_type"],
                "target": monitor["target"],
                "severity": "warning",
            },
            "isPaused": not bool(monitor.get("enabled", True)),
            "data": [
                {
                    "refId": "A",
                    "relativeTimeRange": {"from": 600, "to": 0},
                    "datasourceUid": PROMETHEUS_DS_UID,
                    "model": {
                        "refId": "A",
                        "expr": promql,
                        "instant": True,
                        "range": False,
                        "editorMode": "code",
                        "legendFormat": "__auto",
                    },
                },
                {
                    "refId": "B",
                    "relativeTimeRange": {"from": 600, "to": 0},
                    "datasourceUid": "__expr__",
                    "model": {
                        "refId": "B",
                        "type": "reduce",
                        "expression": "A",
                        "reducer": "last",
                        "settings": {"mode": "dropNN"},
                    },
                },
                {
                    "refId": "C",
                    "relativeTimeRange": {"from": 600, "to": 0},
                    "datasourceUid": "__expr__",
                    "model": {
                        "refId": "C",
                        "type": "threshold",
                        "expression": "B",
                        "conditions": [
                            {
                                "evaluator": {"params": [threshold], "type": "gt"},
                                "operator": {"type": "and"},
                                "query": {"params": ["C"]},
                                "reducer": {"params": [], "type": "last"},
                                "type": "query",
                            }
                        ],
                    },
                },
            ],
        }

    async def upsert_rule(self, monitor: dict[str, Any]) -> str:
        folder_uid = await self.ensure_folder()
        rule = self.build_rule(monitor, folder_uid)
        uid = rule["uid"]
        async with httpx.AsyncClient(timeout=30.0) as client:
            existing = await client.get(
                f"{self.base_url}/api/v1/provisioning/alert-rules/{uid}",
                headers=self._headers(),
            )
            if existing.status_code == 200:
                r = await client.put(
                    f"{self.base_url}/api/v1/provisioning/alert-rules/{uid}",
                    headers=self._headers(),
                    json=rule,
                )
            else:
                r = await client.post(
                    f"{self.base_url}/api/v1/provisioning/alert-rules",
                    headers=self._headers(),
                    json=rule,
                )
            if r.status_code >= 400:
                log.error("Grafana rule upsert failed: %s %s", r.status_code, r.text)
                r.raise_for_status()
        return uid

    async def delete_rule(self, uid: str) -> None:
        if not uid:
            return
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.delete(
                f"{self.base_url}/api/v1/provisioning/alert-rules/{uid}",
                headers=self._headers(),
            )
            if r.status_code not in (200, 204, 404):
                r.raise_for_status()

    async def list_firing_alerts(self) -> list[dict[str, Any]]:
        """Return firing alerts managed by agent-board."""
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(
                f"{self.base_url}/api/prometheus/grafana/api/v1/alerts",
                headers=self._headers(),
            )
            r.raise_for_status()
            payload = r.json()
        data = payload.get("data", {}).get("alerts") or payload.get("alerts") or []
        out = []
        for a in data:
            labels = a.get("labels") or {}
            state = (a.get("state") or a.get("status", {}).get("state") or "").lower()
            if labels.get("managed_by") != MANAGED_BY:
                continue
            # Grafana prometheus API: Normal | Pending | Alerting
            if state not in ("firing", "alerting", "active"):
                continue
            out.append(
                {
                    "fingerprint": a.get("fingerprint")
                    or f"{labels.get('monitor_id')}:{labels.get('alertname')}",
                    "monitor_id": labels.get("monitor_id", ""),
                    "alertname": labels.get("alertname") or labels.get("grafana_folder", ""),
                    "severity": labels.get("severity", "warning"),
                    "monitor_type": labels.get("monitor_type", ""),
                    "target": labels.get("target", ""),
                    "state": state,
                    "activeAt": a.get("activeAt") or a.get("startsAt") or "",
                    "value": a.get("value"),
                    "labels": labels,
                    "annotations": a.get("annotations") or {},
                }
            )
        return out


def resolve_grafana_config(settings: dict[str, Any]) -> tuple[str, str]:
    url = (settings.get("grafana_url") or os.environ.get("GRAFANA_URL") or "http://grafana:3000").rstrip("/")
    token = settings.get("grafana_token") or os.environ.get("GRAFANA_TOKEN") or ""
    # admin fallback for local POC if no SA token
    if not token:
        user = os.environ.get("GRAFANA_USER", "admin")
        password = os.environ.get("GRAFANA_PASSWORD", "admin")
        return url, f"basic:{user}:{password}"
    return url, token


async def make_client(settings: dict[str, Any]) -> GrafanaAlertingClient:
    url, token = resolve_grafana_config(settings)
    if token.startswith("basic:"):
        _, user, password = token.split(":", 2)
        return GrafanaAlertingBasicClient(url, user, password)
    return GrafanaAlertingClient(url, token)


class GrafanaAlertingBasicClient(GrafanaAlertingClient):
    def __init__(self, base_url: str, user: str, password: str):
        super().__init__(base_url, "")
        self.user = user
        self.password = password
        self._auth = (user, password)

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "X-Disable-Provenance": "true",
        }

    async def _request(self, method: str, path: str, **kwargs):
        async with httpx.AsyncClient(timeout=30.0, auth=self._auth) as client:
            return await client.request(method, f"{self.base_url}{path}", headers=self._headers(), **kwargs)

    async def ensure_folder(self) -> str:
        r = await self._request("GET", f"/api/folders/{FOLDER_UID}")
        if r.status_code == 200:
            return FOLDER_UID
        r = await self._request("POST", "/api/folders", json={"uid": FOLDER_UID, "title": FOLDER_TITLE})
        if r.status_code not in (200, 201, 409):
            r.raise_for_status()
        return FOLDER_UID

    async def upsert_rule(self, monitor: dict[str, Any]) -> str:
        folder_uid = await self.ensure_folder()
        rule = self.build_rule(monitor, folder_uid)
        uid = rule["uid"]
        existing = await self._request("GET", f"/api/v1/provisioning/alert-rules/{uid}")
        if existing.status_code == 200:
            r = await self._request("PUT", f"/api/v1/provisioning/alert-rules/{uid}", json=rule)
        else:
            r = await self._request("POST", "/api/v1/provisioning/alert-rules", json=rule)
        if r.status_code >= 400:
            log.error("Grafana rule upsert failed: %s %s", r.status_code, r.text)
            r.raise_for_status()
        return uid

    async def delete_rule(self, uid: str) -> None:
        if not uid:
            return
        r = await self._request("DELETE", f"/api/v1/provisioning/alert-rules/{uid}")
        if r.status_code not in (200, 204, 404):
            r.raise_for_status()

    async def list_firing_alerts(self) -> list[dict[str, Any]]:
        r = await self._request("GET", "/api/prometheus/grafana/api/v1/alerts")
        r.raise_for_status()
        payload = r.json()
        data = payload.get("data", {}).get("alerts") or payload.get("alerts") or []
        out = []
        for a in data:
            labels = a.get("labels") or {}
            state = (a.get("state") or a.get("status", {}).get("state") or "").lower()
            if labels.get("managed_by") != MANAGED_BY:
                continue
            if state not in ("firing", "alerting", "active"):
                continue
            out.append(
                {
                    "fingerprint": a.get("fingerprint")
                    or f"{labels.get('monitor_id')}:{labels.get('alertname')}",
                    "monitor_id": labels.get("monitor_id", ""),
                    "alertname": labels.get("alertname") or "",
                    "severity": labels.get("severity", "warning"),
                    "monitor_type": labels.get("monitor_type", ""),
                    "target": labels.get("target", ""),
                    "state": state,
                    "activeAt": a.get("activeAt") or "",
                    "value": a.get("value"),
                    "labels": labels,
                    "annotations": a.get("annotations") or {},
                }
            )
        return out

