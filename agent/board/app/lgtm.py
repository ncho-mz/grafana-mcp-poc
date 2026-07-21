"""Query Prometheus / Loki for investigation evidence."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

import httpx

PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090").rstrip("/")
LOKI_URL = os.environ.get("LOKI_URL", "http://loki:3100").rstrip("/")
GRAFANA_PUBLIC_URL = os.environ.get("GRAFANA_PUBLIC_URL", "").rstrip("/")


async def query_prometheus(expr: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(
            f"{PROMETHEUS_URL}/api/v1/query",
            params={"query": expr},
        )
        r.raise_for_status()
        return r.json()


async def query_loki(logql: str, limit: int = 30) -> dict[str, Any]:
    end_ns = int(datetime.now(timezone.utc).timestamp() * 1e9)
    start_ns = end_ns - int(15 * 60 * 1e9)
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(
            f"{LOKI_URL}/loki/api/v1/query_range",
            params={
                "query": logql,
                "limit": str(limit),
                "start": str(start_ns),
                "end": str(end_ns),
                "direction": "backward",
            },
        )
        r.raise_for_status()
        return r.json()


def summarize_prom_result(result: dict[str, Any]) -> str:
    data = result.get("data", {})
    rtype = data.get("resultType")
    rows = data.get("result") or []
    if not rows:
        return "(no data)"
    parts = []
    for row in rows[:10]:
        metric = row.get("metric") or {}
        value = row.get("value")
        if value and len(value) >= 2:
            parts.append(f"{metric} = {value[1]}")
        elif row.get("values"):
            parts.append(f"{metric} series points={len(row['values'])}")
    return "; ".join(parts) if parts else str(rows)[:500]


def summarize_loki_result(result: dict[str, Any]) -> str:
    data = result.get("data", {})
    streams = data.get("result") or []
    lines: list[str] = []
    for stream in streams[:5]:
        for ts, line in (stream.get("values") or [])[:5]:
            lines.append(line[:300])
    if not lines:
        return "(no logs)"
    return "\n".join(lines)


async def gather_evidence(alert: dict[str, Any], promql: str | None = None) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    target = alert.get("target") or alert.get("labels", {}).get("target") or "checkout"
    exprs = []
    if promql:
        exprs.append(("monitor_promql", promql))
    exprs.extend(
        [
            (
                "latency_p95",
                f'histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket{{service_name="{target}"}}[5m])))',
            ),
            (
                "error_ratio",
                f'sum(rate(http_server_request_duration_seconds_count{{service_name="{target}",http_response_status_code=~"5.."}}[5m])) / clamp_min(sum(rate(http_server_request_duration_seconds_count{{service_name="{target}"}}[5m])), 1e-9)',
            ),
            (
                "cpu",
                '100 - (avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)',
            ),
        ]
    )

    for name, expr in exprs:
        try:
            raw = await query_prometheus(expr)
            evidence.append(
                {
                    "source": "prometheus",
                    "name": name,
                    "query": expr,
                    "summary": summarize_prom_result(raw),
                    "raw_status": raw.get("status"),
                }
            )
        except Exception as e:  # noqa: BLE001
            evidence.append(
                {
                    "source": "prometheus",
                    "name": name,
                    "query": expr,
                    "summary": f"query failed: {e}",
                    "raw_status": "error",
                }
            )

    logql = f'{{service_name="{target}"}} |= "error" or {{service_name="{target}"}} |= "timeout" or {{service_name="{target}"}} |= "504"'
    # Simpler LogQL that works across label schemes
    logql_candidates = [
        f'{{service_name="{target}"}} |~ "(?i)error|timeout|504|exception"',
        f'{{container=~".*{target}.*"}} |~ "(?i)error|timeout|504"',
        '{job=~".+"} |~ "(?i)504|timeout"',
    ]
    for logql in logql_candidates:
        try:
            raw = await query_loki(logql, limit=20)
            summary = summarize_loki_result(raw)
            evidence.append(
                {
                    "source": "loki",
                    "name": "recent_errors",
                    "query": logql,
                    "summary": summary,
                    "raw_status": raw.get("status"),
                }
            )
            if summary != "(no logs)":
                break
        except Exception as e:  # noqa: BLE001
            evidence.append(
                {
                    "source": "loki",
                    "name": "recent_errors",
                    "query": logql,
                    "summary": f"query failed: {e}",
                    "raw_status": "error",
                }
            )

    if GRAFANA_PUBLIC_URL:
        evidence.append(
            {
                "source": "grafana",
                "name": "explore_link",
                "query": "",
                "summary": f"{GRAFANA_PUBLIC_URL}/explore",
                "raw_status": "ok",
            }
        )
    return evidence

