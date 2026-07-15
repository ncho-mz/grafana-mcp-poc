# Grafana on AWS + MCP 연동 POC

**두 대의 EC2 인스턴스**로 분리된 구성입니다:

- **observability 서버**: Grafana + Prometheus + Loki + Tempo + Promtail(자체 로그) + node-exporter(자체 호스트 메트릭)
- **app 서버**: [storedog](https://github.com/DataDog/storedog) (Datadog 제거 버전) + Promtail(로그 push) + node-exporter(메트릭 scrape 대상) + **Beyla**(eBPF 제로코드 APM — 트레이스+RED 메트릭)

분리한 이유:
- storedog은 의도적으로 취약점이 심어진 데모 앱 — 관측/관리 콘솔과 같은 호스트에 두지 않음
- storedog의 부하(Rails+Sidekiq+Java+헤드리스 Chrome)가 Grafana/Prometheus/Loki를 같이 죽이지 않도록 리소스 격리
- Datadog(원격 SaaS)을 대체하는 게 목적이므로, 실제로 네트워크로 로그/메트릭/트레이스를 실어 나르는 구성이 더 정확한 테스트

```
[app 서버]                                    [observability 서버]
  storedog (nginx:80)                           Grafana :3000  (외부 노출, 내 IP만)
  promtail       ---- push logs ------------->   Loki    :3100 (app 서버 SG만 허용)
  beyla (eBPF)   ---- push traces (OTLP) ----->  Tempo   :4317 (app 서버 SG만 허용)
  node-exporter :9100  <---- scrape -----------  Prometheus (내부 전용)
  beyla         :9099  <---- scrape -----------  (app 서버 9100/9099만 observability 서버 SG 허용)
```

### APM(트레이스)에 대해 알아둘 것

storedog은 Ruby/Node/Java/Python이 섞여 있어서 언어별 OTel SDK를 넣으려면 이미지를 다시 빌드해야 합니다. 대신
**Grafana Beyla**(eBPF 기반 제로코드 자동계측)를 app 서버에 컨테이너 하나만 추가해서, 이미지를 전혀 건드리지 않고
모든 storedog 서비스의 트레이스와 RED 메트릭(요청수/에러율/지연시간)을 뽑아냅니다.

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
  - `3100/tcp` (Loki) — Source: **app 서버의 보안그룹** (또는 app 서버 프라이빗 IP `/32`)
  - `4317/tcp` (Tempo OTLP gRPC) — Source: **app 서버의 보안그룹** (또는 그 프라이빗 IP `/32`)
  - 위 3100/4317은 절대 0.0.0.0/0으로 열지 않기

### app 서버
- AMI: Ubuntu 22.04 LTS
- 인스턴스 타입: `t3.large` 권장 (Rails+Sidekiq+Java+헤드리스 Chrome+Beyla eBPF). 메모리를 아끼려면
  `storedog/docker-compose.yml`에서 `puppeteer` 서비스를 빼고 `t3.medium`으로도 가능 — 대신 트래픽은 브라우저로 직접 만들어야 함
- 스토리지: 20GB gp3
- 보안그룹 인바운드:
  - `22/tcp` — Source: 내 IP만
  - `80/tcp` (storedog 웹) — Source: 내 IP만
  - `9100/tcp` (node-exporter) — Source: **observability 서버의 보안그룹**
  - `9099/tcp` (Beyla 메트릭) — Source: **observability 서버의 보안그룹**

두 인스턴스 생성 후 각각의 **퍼블릭 IP**, **프라이빗 IP**, `.pem` 키 경로를 확인하세요.

## 1. IP를 설정 파일에 채우기

- `prometheus/prometheus.yml`의 두 `<APP_SERVER_PRIVATE_IP>` (node-exporter, beyla 잡) → app 서버 프라이빗 IP
- `storedog/promtail/promtail-config.yml`의 `<OBSERVABILITY_SERVER_PRIVATE_IP>` → observability 서버 프라이빗 IP
- `storedog/beyla/beyla-config.yml`의 `<OBSERVABILITY_SERVER_PRIVATE_IP>` → observability 서버 프라이빗 IP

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

## 3. app 서버 배포

`storedog/` 폴더만 app 서버로 보냅니다 (observability 스택 파일은 필요 없음).

```bash
scp -i /path/to/key.pem -r ./storedog ubuntu@<APP_PUBLIC_IP>:~/storedog
ssh -i /path/to/key.pem ubuntu@<APP_PUBLIC_IP>
cd storedog
chmod +x bootstrap.sh
./bootstrap.sh   # Docker 설치 + storedog(+promtail+node-exporter+beyla) 기동
```

`http://<APP_PUBLIC_IP>` 접속해서 스토어가 뜨는지 확인. Puppeteer가 자동으로 백그라운드 트래픽을 만들어서
로그/트레이스/메트릭이 계속 쌓입니다. 자세한 내용은 `storedog/README.md` 참고.

## 4. MCP용 Service Account 토큰 발급 (observability 서버 Grafana에서)

Grafana UI → **Administration → Service accounts → Add service account**

- Name: `mcp-grafana`
- Role: `Editor` (간단한 POC용. 최소 권한으로 좁히려면 `datasources:query` 권한 + `datasources:*` 스코프만 부여)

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
- "node_cpu_seconds_total 메트릭을 Prometheus에서 조회해줘" → `host` 라벨로 observability 서버/app 서버 둘 다 구분되는지 확인
- "Loki에서 `service-proxy` 컨테이너 로그를 최근 50줄만 보여줘" → app 서버의 storedog nginx 로그 확인 (원격으로 잘 실려왔는지가 핵심 검증 포인트)
- "Loki에서 `backend` 컨테이너 로그 중 에러만 필터링해서 보여줘" → storedog Rails 에러 로그
- "Beyla가 export한 `http_server_request_duration_seconds` 계열 메트릭을 서비스별로 보여줘" → APM RED 메트릭 확인
- 트레이스 디테일은 MCP보다 Grafana UI의 **Explore → Tempo**에서 직접 확인하는 걸 권장 (위 제약사항 참고)

## 참고 / 후속 작업

- 이 구성은 HTTP + 보안그룹 IP/SG 제한만으로 POC 목적을 충족합니다. 실사용 전환 시 Caddy/nginx + Let's Encrypt로 TLS를 추가하고,
  서버 간 트래픽도 VPN/PrivateLink 등으로 강화하는 걸 고려하세요.
- Beyla는 eBPF 기반이라 HTTP/gRPC 트래픽 단위의 트레이스/RED 메트릭만 잡습니다. Rails의 DB 쿼리 단위 스팬처럼 더 세밀한
  계측이 필요하면 그 서비스에만 언어별 OTel SDK를 추가하는 하이브리드도 고려할 수 있습니다 (이미지 재빌드 필요).
- POC를 끝내면 AWS 콘솔에서 두 EC2 인스턴스 모두 종료(Terminate)해 과금을 막으세요.

## 실제 애플리케이션 (storedog)

`storedog/` 폴더에 Datadog 종속 부분(`dd-agent`, `ddtrace-run`, `ddprofrb`)만 걷어낸 storedog 구성이 있습니다.
자세한 내용(신호별 현황, 후속 작업)은 `storedog/README.md` 참고.
