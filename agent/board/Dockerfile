FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

ENV DATA_DIR=/data
ENV GRAFANA_URL=http://grafana:3000
ENV PROMETHEUS_URL=http://prometheus:9090
ENV LOKI_URL=http://loki:3100
ENV TEMPO_URL=http://tempo:3200
ENV GRAFANA_PUBLIC_URL=

EXPOSE 8090
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8090"]

