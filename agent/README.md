# Agent Situation Board

관측 EC2의 Grafana 옆에 붙는 **커스텀 상황판 + 조사 워커**입니다. Grafana 빌트인이 아닙니다.

## URL

- 상황판: `http://<OBS_PUBLIC_IP>:8090`
- Grafana Alert rules: `http://<OBS_PUBLIC_IP>:3000` → **Alerting → Alert rules** (folder `agent-monitors`)

## 동작

1. **Settings** — LLM provider/model/API key + Agent Context 저장 (SQLite)
2. **Monitors** — latency / error rate / CPU 템플릿 on·off·임계값 수정 → **Grafana Unified Alerting**에 동기화
3. **Alerts** — `managed_by=agent-board` 이면서 firing인 알림만 표시 → **Investigate**
4. Investigate — Prom/Loki 조회 + 선택 LLM으로 리포트

## 환경 변수 (`docker-compose`)

| 변수 | 기본 | 설명 |
|------|------|------|
| `GRAFANA_URL` | `http://grafana:3000` | 내부 API |
| `GRAFANA_USER` / `GRAFANA_PASSWORD` | admin/admin | 토큰 없을 때 Basic auth |
| `GRAFANA_TOKEN` | (비움) | Service Account 토큰 권장 |
| `GRAFANA_PUBLIC_URL` | (비움) | 리포트 딥링크용 공개 URL |
| `PROMETHEUS_DS_UID` | `prometheus-poc` | Grafana datasource UID |

## 배포

observability 서버에서 repo pull 후:

```bash
docker compose up -d --build agent-board
# 또는 전체
docker compose up -d --build
```

보안그룹에 **8090/tcp** (내 IP만) 추가.

## 첫 사용

1. `http://<IP>:8090` → Settings에서 LLM API 키 저장
2. Monitors → **Sync → Grafana Alert rules** (또는 개별 Save)
3. Grafana Alerting에서 룰 확인
4. 알림이 나면 Alerts 탭에서 Investigate

