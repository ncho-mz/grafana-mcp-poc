# Storedog (Datadog-free) — runs on its own "app server" EC2 instance

This is Datadog's [storedog](https://github.com/DataDog/storedog) demo e-commerce app with all
Datadog-specific pieces removed. It's meant to run on a **separate EC2 instance** from the
observability server (`../docker-compose.yml`) — see the top-level `README.md` for why (resource
isolation from storedog's seeded vulnerabilities/load, and a more realistic "ship telemetry over
the network" test). This compose file includes:

- **Promtail** — pushes container logs to the observability server's Loki
- **node-exporter** — host metrics, scraped remotely by the observability server's Prometheus
- **Beyla** — eBPF zero-code APM auto-instrumentation, pushes traces to the observability server's
  Tempo and exposes RED metrics for the observability server's Prometheus to scrape

Before deploying, set the observability server's private IP in:
- `promtail/promtail-config.yml` (`<OBSERVABILITY_SERVER_PRIVATE_IP>`)
- `beyla/beyla-config.yml` (`<OBSERVABILITY_SERVER_PRIVATE_IP>`)

And make sure the observability server's security group allows inbound `3100/tcp` (Loki) and
`4317/tcp` (Tempo OTLP) from this host.

## What you get vs. what's missing

| Signal | Status |
|---|---|
| Logs | Works out of the box — Rails/Flask/Next.js/nginx all log to stdout, Promtail ships them to Loki |
| Metrics | Beyla exports RED metrics (request rate/errors/duration) per service, scraped by Prometheus |
| Traces | Beyla eBPF auto-instrumentation — HTTP/gRPC-level spans for every service, no code/image changes |
| RUM | Not wired up — Datadog RUM SDK calls in the frontend are inert without real Datadog keys; would need Grafana Faro Web SDK swapped into frontend source |
| DBM | Not included — Datadog-only feature |

**Note on trace depth**: Beyla instruments at the HTTP/gRPC protocol level (eBPF), so you get
request-level spans and service-to-service call graphs, but not fine-grained spans inside a
request (e.g. individual Rails DB queries). If that level of detail matters for a specific
service, add a language-specific OTel SDK to just that service instead (requires rebuilding that
service's image from source, since these are Datadog's prebuilt `ghcr.io` images).

**Note on MCP**: `mcp-grafana` doesn't currently have a dedicated TraceQL/Tempo query tool. Traces
are collected and stored in Tempo and visible in Grafana's UI (Explore → Tempo, and the
auto-provisioned trace-to-logs / service graph links), but deep trace investigation via the MCP
agent itself is limited to Sift's `find_slow_requests` for now.

## Important: instance sizing

Storedog is a real multi-service app (Rails backend + Sidekiq worker, Next.js frontend, a Java ads
service, Postgres, Redis, nginx, a **Puppeteer/headless-Chrome** traffic simulator, plus Beyla's
eBPF agent). Use `t3.large` (8GB RAM) for this app server. If you want to go smaller
(`t3.medium`), drop the `puppeteer` service from `docker-compose.yml` (it's the single heaviest
container — a full headless Chrome) and generate traffic manually by clicking around
`http://<APP_SERVER_PUBLIC_IP>` instead.

If you already created a smaller instance, you can resize it later: stop the instance in the AWS
console → Actions → Instance settings → Change instance type → start it again (same EBS volume, new
public IP unless you attached an Elastic IP).

## Deploy

```bash
# on the app server (a separate EC2 instance from the observability server)
cd ~/storedog
docker compose up -d
```

First boot takes a minute or two (Rails migrations, Postgres restore, Sidekiq boot). Check with:

```bash
docker compose logs -f backend
docker compose logs -f beyla   # confirm it discovered all 6 services, no eBPF attach errors
```

Visit `http://<APP_SERVER_PUBLIC_IP>` (port 80) for the storefront.

Puppeteer will start generating background traffic automatically once `frontend` is healthy, which
is what produces the ongoing logs/traces/metrics to query via MCP and view in Grafana.

## Verifying via MCP

Once the Cursor MCP (`grafana-poc`) is configured, try:

- "Loki에서 `service-proxy` 컨테이너 로그를 최근 50줄만 보여줘" — nginx access logs
- "Loki에서 `backend` 컨테이너 로그 중 에러만 필터링해서 보여줘" — Rails errors
- "Loki에서 `discounts` 컨테이너 로그를 보여줘" — Flask discount API logs
- "Prometheus에서 `store-backend` 서비스의 요청 지연시간(p95)을 보여줘" — Beyla RED 메트릭
- 트레이스 자체는 Grafana UI(Explore → Tempo)에서 확인 — MCP로는 아직 세부 조회가 제한적

## Follow-up work (not done yet)

- If a specific service needs finer-grained spans than Beyla's HTTP-level tracing (e.g. Rails DB
  query spans), add a language-specific OTel SDK to just that service — requires cloning storedog's
  source and rebuilding that service's image (these are prebuilt `ghcr.io` images today).
- Swap the Datadog RUM SDK calls in the frontend source for Grafana Faro Web SDK if RUM matters.
- Enable the `error-tracking` and `api-errors` feature flags (see storedog's own README) once
  traces/logs are flowing, to get realistic error scenarios to investigate.
