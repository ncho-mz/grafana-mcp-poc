#!/usr/bin/env bash
# Run on the app server (a fresh Ubuntu 22.04 EC2 instance, separate from the
# observability server). Installs Docker, clones the official OpenTelemetry
# Demo (Astronomy Shop), overlays our otelcol-config-extras.yml so its
# collector ships telemetry to our Tempo/Loki/Prometheus instead of the
# demo's own bundled Jaeger/Prometheus/Grafana/OpenSearch, then starts it
# plus a supplemental Promtail.
#
# Usage: chmod +x deploy.sh && ./deploy.sh
set -euo pipefail

REPO_URL="https://github.com/open-telemetry/opentelemetry-demo.git"
REPO_DIR="opentelemetry-demo"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "==> Installing Docker Engine + Compose plugin (skips if already installed)"
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl gnupg git
  sudo install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
  echo \
    "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
    $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
    sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
  sudo apt-get update -y
  sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  sudo usermod -aG docker "$USER"
fi

echo "==> Cloning/updating the OpenTelemetry Demo repo"
if [ -d "$REPO_DIR" ]; then
  (cd "$REPO_DIR" && sudo git pull --ff-only)
else
  sudo git clone --depth 1 "$REPO_URL" "$REPO_DIR"
fi

echo "==> Overlaying our otelcol-config-extras.yml"
sudo cp "$SCRIPT_DIR/otelcol-config-extras.yml" "$REPO_DIR/src/otel-collector/otelcol-config-extras.yml"

echo "==> Starting the demo (core services only — compose.observability.yaml is intentionally NOT included,"
echo "    since we don't want its bundled Jaeger/Prometheus/Grafana/OpenSearch)"
(cd "$REPO_DIR" && sudo docker compose -f compose.yaml up -d --no-build)

echo "==> Starting the supplemental Promtail"
cd "$SCRIPT_DIR"
sudo docker compose -f promtail-compose.yml up -d

echo "==> Done. Core demo containers:"
(cd "$REPO_DIR" && sudo docker compose -f compose.yaml ps)
echo
echo "Web store: http://<APP_SERVER_PUBLIC_IP>:8080"
echo "Load Generator UI (traffic control): http://<APP_SERVER_PUBLIC_IP>:8089"
