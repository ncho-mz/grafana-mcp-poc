# OpenTelemetry Demo (Astronomy Shop) — app server

Replaces the earlier storedog-based app server. This is the
[OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo) — a polyglot (Go, Java,
Python, .NET, Node, Rust, PHP, Kotlin) microservices e-commerce demo built and maintained by the
OpenTelemetry project **specifically** to showcase observability tooling. Unlike storedog, every
service is **already instrumented with real OTel SDKs from the start** — no runtime-install hacks,
no per-language reliability concerns, no Beyla needed.

## Why this is a better fit than storedog

| | storedog (previous) | OpenTelemetry Demo (now) |
|---|---|---|
| Instrumentation | Datadog's `ddtrace`, stripped and replaced via runtime-install workarounds + Beyla eBPF | Native OTel SDKs, built in from the start |
| Ruby reliability concern | Yes (`bundle add` at container startup could fail) | N/A — no Ruby service, and nothing installed at runtime |
| Getting traces/metrics/logs to our stack | Required custom Beyla config + per-service OTLP env vars + Promtail | One override file (`otelcol-config-extras.yml`) — the demo already funnels everything through its own otel-collector |
| Traffic generation | Puppeteer (heavy headless Chrome) | Locust-based Load Generator (lighter, has its own web UI) |
| Host/container metrics | Needed a separate node-exporter | The demo's otel-collector already has `host_metrics` + `docker_stats` receivers — no separate node-exporter needed |

## Architecture

```
[app server]                                            [observability server]
  opentelemetry-demo (compose.yaml — core services only,
  NOT compose.observability.yaml, so no bundled
  Jaeger/Prometheus/Grafana/OpenSearch)
    otel-collector (otelcol-contrib)
      -- traces (OTLP) ------------------------------->   Tempo   :4317
      -- logs (OTLP)   ------------------------------->   Loki    :3100 (also via loki exporter)
      -- metrics (incl. its own host_metrics/           Prometheus :9090 (remote-write)
         docker_stats receivers) ------------------->
  promtail (supplemental, catches any logs the
    collector's OTLP logs pipeline might miss)
      -- push logs ----------------------------------->   Loki    :3100
  frontend-proxy :8080 (web store, my IP only)
  load-generator :8089 (Locust UI, optional, my IP only)
```

## Before deploying

Replace `<OBSERVABILITY_SERVER_PRIVATE_IP>` with the observability server's actual private IP in:
- `otelcol-config-extras.yml`
- `promtail/promtail-config.yml`

And make sure the observability server's security group allows inbound from this app server's
security group (or private IP) on:
- `3100/tcp` (Loki)
- `4317/tcp` (Tempo OTLP gRPC)
- `9090/tcp` (Prometheus remote-write) — **new** compared to the storedog setup

## Instance sizing

The demo's `compose.yaml` core services declare memory limits summing to roughly **4GB** (the
heaviest being `load-generator` at 1.5GB and `recommendation` at 500MB). `t3.large` (8GB) is
comfortable; `t3.medium` (4GB) is tight but workable if nothing else is running on the box.

This is lighter than the storedog setup was (no headless Chrome, no JVM ads service, no separate
node-exporter/Beyla).

## Deploy

```bash
scp -i /path/to/key.pem -r ./otel-demo ubuntu@<APP_PUBLIC_IP>:~/otel-demo
ssh -i /path/to/key.pem ubuntu@<APP_PUBLIC_IP>
cd otel-demo
chmod +x deploy.sh
./deploy.sh
```

`deploy.sh` installs Docker if needed, clones `open-telemetry/opentelemetry-demo` into
`./opentelemetry-demo/`, copies in our `otelcol-config-extras.yml`, and starts the core services
with `docker compose -f compose.yaml up -d --no-build` (pulls prebuilt `ghcr.io/open-telemetry/demo`
images — no local build needed), plus the supplemental Promtail.

Check logs with:

```bash
cd opentelemetry-demo
docker compose -f compose.yaml logs -f otel-collector   # confirm no export errors to Tempo/Loki/Prometheus
```

Visit:
- Web store: `http://<APP_SERVER_PUBLIC_IP>:8080`
- Load Generator UI: `http://<APP_SERVER_PUBLIC_IP>:8089` (traffic starts automatically —
  `LOCUST_AUTOSTART=true` by default)

## Security group for this instance

- `22/tcp` — my IP only
- `8080/tcp` (web store) — my IP only
- `8089/tcp` (Load Generator UI) — my IP only, optional

All the individual per-service ports the demo also publishes (cart, checkout, payment, etc.) are
for local debugging only — leave them unopened in the security group; they're harmless as long as
they're not exposed to the internet.

## Verifying via MCP

Once the Cursor MCP (`grafana-poc`) is configured:

- "Loki에서 `frontend-proxy` 컨테이너 로그를 최근 50줄만 보여줘"
- "Prometheus에서 `checkout` 서비스 관련 메트릭 이름을 찾아줘"
- "Prometheus에서 시스템 메트릭(`system.cpu.utilization` 등)이 들어오는지 확인해줘" — 앱 서버 호스트 메트릭 확인
- 트레이스는 Grafana UI(Explore → Tempo)에서 `service.name`으로 `frontend`, `checkout`, `cart`,
  `payment`, `product-catalog` 등을 검색 (MCP는 TraceQL 직접 조회 전용 도구가 아직 없음)

## Follow-up / optional extras (not enabled)

- `compose.full.yaml` adds `accounting`, `fraud-detection`, `flagd-ui`, `kafka` — more realistic but
  heavier (needs Kafka). Not included here to keep resource usage down.
- `compose.agent.yaml` adds an LLM-based shopping agent/chatbot/MCP endpoint — requires an LLM API
  key (`API_KEY` in `.env`), disabled by default (`MCP_ENABLED=False`). Not needed for this POC.
- Feature-flag driven fault injection (via `flagd`) can simulate errors/slow requests for more
  interesting traces/logs to investigate — see the demo's own docs for available flags.
