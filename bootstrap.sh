#!/usr/bin/env bash
# Run on a fresh Ubuntu 22.04 EC2 instance to install Docker + the Compose
# plugin, then bring up whatever docker-compose.yml lives next to this
# script. Used by both the observability server (this directory) and the
# app server (storedog/bootstrap.sh) — same install logic, different stack.
#
# Usage (after scp-ing the relevant folder to the instance):
#   chmod +x bootstrap.sh && ./bootstrap.sh
set -euo pipefail

echo "==> Installing Docker Engine + Compose plugin"
sudo apt-get update -y
sudo apt-get install -y ca-certificates curl gnupg

sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update -y
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

echo "==> Adding current user to the docker group (re-login required to take effect without sudo)"
sudo usermod -aG docker "$USER"

echo "==> Starting the stack defined in $(dirname "$0")/docker-compose.yml"
cd "$(dirname "$0")"
sudo docker compose up -d --build

echo "==> Done. Containers:"
sudo docker compose ps
echo ""
echo "Grafana:      http://<PUBLIC_IP>:3000  (admin/admin)"
echo "Agent board:  http://<PUBLIC_IP>:8090  (see agent/README.md)"
