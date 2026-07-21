# Grafana on AWS + MCP 연동 POC

**두 대의 EC2 인스턴스**로 분리된 구성입니다:

- **observability 서버**: Grafana + Prometheus + Loki + Tempo + Promtail(자체 로그) + node-exporter(자체 호스트 메트릭)
- **app 서버**: [OpenTelemetry Demo (Astronomy Shop)](https://github.com/open-telemetry/opentelemetry-demo) —
Go/Java/Python/.NET/Node 등 여러 언어로 된 마이크로서비스 이커머스 데모. **모든 서비스가 처음부터 실제 OTel SDK로
계측되어 있어서**, 별도 계측 작업(OTel 주입, Beyla eBPF 등) 없이 트레이스/메트릭/로그가 다 나옵니다.

> 원래는 Datadog의 storedog 데모로 시작했었는데, Ruby 계측이 불안정해서(컨테이너 시작 시 gem을 설치하는 우회 방식이라
> bundler가 frozen 모드면 실패) OpenTelemetry 공식 데모로 교체했습니다. 이 데모는 애초에 OTel 계측이 완성되어 있어서
> 그런 문제 자체가 없습니다.

분리한 이유 (observability 서버 vs app 서버):

- Datadog(원격 SaaS)을 대체하는 게 목적이므로, 실제로 네트워크로 로그/메트릭/트레이스를 실어 나르는 구성이 더 정확한 테스트
- 앱 서버의 부하가 관측 스택(Grafana/Prometheus/Loki/Tempo)에 영향을 주지 않도록 리소스 격리

```
[app 서버]                                              [observability 서버]
  opentelemetry-demo (compose.yaml, core services만 — 자체 관측 스택인
  compose.observability.yaml은 사용 안 함)
    otel-collector (otelcol-contrib)
      -- traces (OTLP) ------------------------------->   Tempo      :4317 (app 서버 SG만 허용)
      -- logs (OTLP + loki exporter) ------------------>   Loki       :3100 (app 서버 SG만 허용)
      -- metrics (자체 host_metrics/docker_stats        Prometheus :9090 (remote-write, app 서버 SG만 허용)
         리시버 포함, remote-write로 push) ------------->
  promtail (보완용 — 컨테이너 stdout 전부 긁어서 로그 누락 방지)
      -- push logs ----------------------------------->   Loki       :3100
  frontend-proxy :8080 (웹 스토어, 내 IP만)                Grafana    :3000  (외부 노출, 내 IP만)
  load-generator :8089 (Locust UI, 내 IP만, 선택)
```

### APM(트레이스/메트릭)에 대해 알아둘 것

이 데모는 OpenTelemetry 프로젝트가 관측 도구 시연을 위해 직접 만든 앱이라 모든 서비스가 이미 OTel SDK로 계측되어
있습니다. `otel-demo/otelcol-config-extras.yml` 하나만 오버레이해서 데모의 otel-collector가 (자체 내장된
Jaeger/Prometheus/Grafana/OpenSearch 대신) 우리 Tempo/Loki/Prometheus로 보내도록 리다이렉트하는 것으로 끝입니다.
공식 문서에 나온 "Bring your own backend" 방법 그대로입니다.

- otel-collector에 이미 `host_metrics`, `docker_stats` 리시버가 들어있어서 **별도 node-exporter가 필요 없습니다**
(app 서버 호스트/컨테이너 메트릭도 같은 파이프라인으로 우리 Prometheus에 들어옴)
- 트래픽 생성은 Locust 기반 Load Generator가 담당 (storedog의 헤드리스 Chrome Puppeteer보다 훨씬 가벼움)

**단, 지금 쓰는 `mcp-grafana`에는 트레이스를 TraceQL로 직접 조회하는 전용 도구가 없습니다.** 로그(Loki)·메트릭(Prometheus)
은 MCP로 잘 되지만, 트레이스는 Sift의 `find_slow_requests`(느린 요청 탐지) 정도만 간접 지원되고, 트레이스 디테일은
Grafana UI에서 직접 봐야 할 가능성이 높습니다.

## 0. 사전 준비 (AWS 콘솔에서 직접, 인스턴스 2개 생성)

같은 VPC/서브넷에 만들어야 프라이빗 IP로 서로 통신할 수 있습니다.

### observability 서버

- AMI: Ubuntu 22.04 LTS
- 인스턴스 타입: `t3.small`
- 스토리지: 20GB gp3
- 보안그룹 인바운드:
  - `22/tcp` — Source: 내 IP만
  - `3000/tcp` (Grafana) — Source: 내 IP만
  - `8090/tcp` (Agent Situation Board) — Source: 내 IP만
  - `3100/tcp` (Loki) — Source: **app 서버의 보안그룹** (또는 app 서버 프라이빗 IP `/32`)
  - `4317/tcp` (Tempo OTLP gRPC) — Source: **app 서버의 보안그룹**
  - `9090/tcp` (Prometheus remote-write) — Source: **app 서버의 보안그룹**
  - 위 3100/4317/9090은 절대 0.0.0.0/0으로 열지 않기

### app 서버

- AMI: Ubuntu 22.04 LTS
- 인스턴스 타입: `t3.large` 권장 (핵심 서비스 메모리 제한 합이 ~4GB). `t3.medium`도 가능하지만 여유가 적음
- 스토리지: 20GB gp3
- 보안그룹 인바운드:
  - `22/tcp` — Source: 내 IP만
  - `8080/tcp` (웹 스토어) — Source: 내 IP만
  - `8089/tcp` (Load Generator UI, 선택) — Source: 내 IP만

두 인스턴스 생성 후 각각의 **퍼블릭 IP**, **프라이빗 IP**, `.pem` 키 경로를 확인하세요.

## 1. IP를 설정 파일에 채우기

- `otel-demo/otelcol-config-extras.yml`의 `<OBSERVABILITY_SERVER_PRIVATE_IP>` 3곳 → observability 서버 프라이빗 IP
- `otel-demo/promtail/promtail-config.yml`의 `<OBSERVABILITY_SERVER_PRIVATE_IP>` → observability 서버 프라이빗 IP

## 2. observability 서버 배포

```bash
scp -i /path/to/key.pem -r ./ ubuntu@<OBS_PUBLIC_IP>:~/grafana-mcp-poc
ssh -i /path/to/key.pem ubuntu@<OBS_PUBLIC_IP>
cd grafana-mcp-poc
chmod +x bootstrap.sh
./bootstrap.sh   # Docker 설치 + grafana/prometheus/loki/tempo/promtail/node-exporter 기동
```

`http://<OBS_PUBLIC_IP>:3000` 접속 → `admin`/`admin` → 비밀번호 변경.
Prometheus, Loki, Tempo 데이터소스는 자동 등록되어 있습니다 (**Connections → Data sources**).

Agent Situation Board도 같이 기동됩니다: `http://<OBS_PUBLIC_IP>:8090`  
(모니터 on/off·임계값 → Grafana **Alerting → Alert rules** 동기화, firing 알림 Investigate. 자세한 내용: [`agent/README.md`](agent/README.md))

## 3. app 서버 배포

`otel-demo/` 폴더만 app 서버로 보냅니다 (observability 스택 파일은 필요 없음).

```bash
scp -i /path/to/key.pem -r ./otel-demo ubuntu@<APP_PUBLIC_IP>:~/otel-demo
ssh -i /path/to/key.pem ubuntu@<APP_PUBLIC_IP>
cd otel-demo
chmod +x deploy.sh
./deploy.sh   # Docker 설치 + opentelemetry-demo repo clone + 우리 extras 오버레이 + 기동
```

`http://<APP_PUBLIC_IP>:8080` 접속해서 스토어가 뜨는지 확인. Load Generator가 자동으로 백그라운드 트래픽을
만들어서(`LOCUST_AUTOSTART=true`) 로그/트레이스/메트릭이 계속 쌓입니다. 자세한 내용은 `otel-demo/README.md` 참고.

## 4. MCP용 Service Account 토큰 발급 (observability 서버 Grafana에서)

Grafana UI → **Administration → Service accounts → Add service account**

- Name: `mcp-grafana`
- Role: `Editor` (간단한 POC용. 최소 권한으로 좁히려면 `datasources:query` 권한 + `datasources:`* 스코프만 부여)

생성 후 **Add service account token**으로 토큰을 발급받아 복사해둡니다 (한 번만 표시됨).

## 5. 로컬(Windows)에 uv 설치

PowerShell에서:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

설치 후 새 터미널에서 `uv --version`으로 확인합니다. (이미 설치되어 있다면 생략)

## 6. Cursor의 mcp.json에 서버 등록

```json
{
  "mcpServers": {
    "grafana-poc": {
      "command": "uvx",
      "args": ["mcp-grafana"],
      "env": {
        "GRAFANA_URL": "http://<OBS_PUBLIC_IP>:3000",
        "GRAFANA_SERVICE_ACCOUNT_TOKEN": "<발급받은 토큰>"
      }
    }
  }
}
```

Cursor를 재시작하거나 MCP 서버를 리로드하면 `grafana-poc` MCP가 연결됩니다.

## 7. 동작 확인

Cursor 에이전트에게 다음을 시켜보면 됩니다:

- "grafana-poc MCP로 데이터소스 목록을 보여줘" → Prometheus, Loki, Tempo가 나오는지 확인
- "Loki에서 `frontend-proxy` 컨테이너 로그를 최근 50줄만 보여줘" → app 서버 로그가 원격으로 잘 실려왔는지 확인
- "Prometheus에서 `checkout`, `payment` 서비스 관련 메트릭을 찾아줘" → OTel SDK 메트릭 확인
- "Prometheus에서 `system.cpu.utilization` 메트릭을 조회해줘" → otel-collector의 host_metrics 리시버 확인
- 트레이스 디테일은 MCP보다 Grafana UI의 **Explore → Tempo**에서 직접 확인 — `service.name`으로 `frontend`,
`checkout`, `cart`, `payment`, `product-catalog` 등 검색

## 참고 / 후속 작업

- **Agent Situation Board** (`:8090`): Settings에서 LLM 키 입력 → Monitors Sync → Grafana Alert rules에 룰 생성 → firing 시 Investigate. Grafana Alerting이 단일 소스이며, Prometheus `rules/*.yml`과는 별개입니다. 상세: [`agent/README.md`](agent/README.md)
- 이 구성은 HTTP + 보안그룹 IP/SG 제한만으로 POC 목적을 충족합니다. 실사용 전환 시 Caddy/nginx + Let's Encrypt로 TLS를 추가하고,
서버 간 트래픽도 VPN/PrivateLink 등으로 강화하는 걸 고려하세요.
- `compose.full.yaml`(accounting/fraud-detection/kafka 추가)이나 `compose.agent.yaml`(LLM 기반 쇼핑 에이전트/MCP
엔드포인트, API 키 필요)은 이번 범위에서 뺐습니다 — 자세한 내용은 `otel-demo/README.md` 참고.
- POC를 끝내면 AWS 콘솔에서 두 EC2 인스턴스 모두 종료(Terminate)해 과금을 막으세요.

## 앱 서버 상세: OpenTelemetry Demo

`otel-demo/` 폴더에 배포 방법, 아키텍처, 보안그룹, MCP 검증 방법이 정리되어 있습니다 — `otel-demo/README.md` 참고.