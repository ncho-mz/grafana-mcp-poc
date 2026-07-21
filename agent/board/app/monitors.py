"""Seeded formal monitor templates (latency / error rate / CPU)."""

from __future__ import annotations

from typing import Any

# PromQL is tuned for OTel Demo + node-exporter on the observability host.
# Labels may differ slightly by collector version — adjust in UI/docs if needed.
MONITOR_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "latency_checkout",
        "name": "Checkout latency p95",
        "monitor_type": "latency",
        "target": "checkout",
        "enabled": True,
        "threshold": 14.0,
        "for_duration": "5m",
        "promql": (
            'histogram_quantile(0.95, sum by (le) '
            '(rate(http_server_request_duration_seconds_bucket'
            '{service_name="checkout"}[5m])))'
        ),
        "unit": "seconds",
        "description": "Checkout HTTP server p95 latency",
    },
    {
        "id": "latency_frontend",
        "name": "Frontend latency p95",
        "monitor_type": "latency",
        "target": "frontend",
        "enabled": True,
        "threshold": 5.0,
        "for_duration": "5m",
        "promql": (
            'histogram_quantile(0.95, sum by (le) '
            '(rate(http_server_request_duration_seconds_bucket'
            '{service_name="frontend"}[5m])))'
        ),
        "unit": "seconds",
        "description": "Frontend HTTP server p95 latency",
    },
    {
        "id": "latency_payment",
        "name": "Payment latency p95",
        "monitor_type": "latency",
        "target": "payment",
        "enabled": False,
        "threshold": 5.0,
        "for_duration": "5m",
        "promql": (
            'histogram_quantile(0.95, sum by (le) '
            '(rate(http_server_request_duration_seconds_bucket'
            '{service_name="payment"}[5m])))'
        ),
        "unit": "seconds",
        "description": "Payment HTTP server p95 latency",
    },
    {
        "id": "error_checkout",
        "name": "Checkout error rate",
        "monitor_type": "error_rate",
        "target": "checkout",
        "enabled": True,
        "threshold": 0.05,
        "for_duration": "5m",
        "promql": (
            'sum(rate(http_server_request_duration_seconds_count'
            '{service_name="checkout",http_response_status_code=~"5.."}[5m])) '
            '/ clamp_min(sum(rate(http_server_request_duration_seconds_count'
            '{service_name="checkout"}[5m])), 1e-9)'
        ),
        "unit": "ratio",
        "description": "Checkout 5xx ratio (0.05 = 5%)",
    },
    {
        "id": "error_frontend",
        "name": "Frontend error rate",
        "monitor_type": "error_rate",
        "target": "frontend",
        "enabled": False,
        "threshold": 0.05,
        "for_duration": "5m",
        "promql": (
            'sum(rate(http_server_request_duration_seconds_count'
            '{service_name="frontend",http_response_status_code=~"5.."}[5m])) '
            '/ clamp_min(sum(rate(http_server_request_duration_seconds_count'
            '{service_name="frontend"}[5m])), 1e-9)'
        ),
        "unit": "ratio",
        "description": "Frontend 5xx ratio",
    },
    {
        "id": "cpu_obs_host",
        "name": "Observability host CPU",
        "monitor_type": "cpu",
        "target": "observability-server",
        "enabled": True,
        "threshold": 80.0,
        "for_duration": "5m",
        "promql": (
            '100 - (avg by (instance) '
            '(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)'
        ),
        "unit": "percent",
        "description": "node-exporter CPU utilization %",
    },
]


def templates_by_id() -> dict[str, dict[str, Any]]:
    return {t["id"]: t for t in MONITOR_TEMPLATES}

