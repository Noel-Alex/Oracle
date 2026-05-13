# ORACLE Monitoring Stack

## Services

| Service | Host Port | Container Port | Purpose |
|---|---|---|---|
| Grafana | 13000 | 3000 | Dashboard & visualization |
| Prometheus | 19090 | 9090 | Metrics collection & storage |
| Loki | 13100 | 3100 | Log aggregation |
| Promtail | — | 9080 | Log shipper (Docker logs → Loki) |
| Node Exporter | 19100 | 9100 | Host hardware & OS metrics |
| cAdvisor | 18081 | 8080 | Container resource metrics |
| GPU Exporter | 19400 | 9400 | NVIDIA GPU metrics (GPU profile only) |
| Postgres Exporter | 19187 | 9187 | PostgreSQL database metrics |
| Alertmanager | 19093 | 9093 | Alert routing (minimal config) |

## Quick Start

```bash
cd /home/nol/Documents/hermes-projects/oracle

# Start monitoring on its own (requires main ORACLE stack running)
docker compose -f monitoring/docker-compose.monitoring.yml up -d

# Start with GPU exporters
docker compose -f monitoring/docker-compose.monitoring.yml --profile gpu up -d

# Combined one-liner
./scripts/start-with-monitoring.sh

# With GPU
./scripts/start-with-monitoring.sh --gpu
```

## Access

- **Grafana**: http://localhost:13000 (admin / admin)
- **Prometheus**: http://localhost:19090
- **Loki**: http://localhost:13100
- **cAdvisor**: http://localhost:18081

## Scrape Targets

Prometheus scrapes:
- `prometheus` — self-monitoring
- `node-exporter` — host CPU, memory, disk, network
- `cadvisor` — per-container CPU, memory, network, filesystem
- `gpu-exporter` — GPU temperature, utilization, memory, power
- `oracle-postgres-exporter` — DB connections, queries, locks, buffer hit ratio
- `nats` — NATS monitoring endpoint (connections, subscriptions, messages)
- `litellm` — LiteLLM gateway metrics
- `oracle-worker` — worker health and throughput
- `grafana` — Grafana self-monitoring

## Dashboards (auto-provisioned)

1. **ORACLE System Overview** — host CPU, memory, disk, network, uptime
2. **ORACLE Containers** — per-container resource usage and pressure
3. **ORACLE GPU Monitoring** — GPU temperature, utilization, VRAM, power

Additional dashboards can be imported by placing JSON files in `monitoring/grafana/dashboards/`.

## Data Retention

- Prometheus: 15 days (configurable in `storage.tsdb.retention.time`)
- Loki: 30 days (configurable in `limits_config.retention_period`)

## Configuration

| File | Purpose |
|---|---|
| `prometheus/prometheus.yml` | Scrape targets and intervals |
| `loki/loki-config.yml` | Log storage, retention, schema |
| `promtail/promtail-config.yml` | Docker log collection config |
| `grafana/provisioning/` | Auto-provisioned datasources + dashboards |
| `alertmanager/alertmanager.yml` | Alert routing rules |
