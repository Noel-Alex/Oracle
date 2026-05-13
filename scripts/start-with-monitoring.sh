#!/usr/bin/env bash
# Start the complete ORACLE stack with monitoring.
# Usage: ./scripts/start-with-monitoring.sh [--gpu]
#
# --gpu    Start GPU exporters (TEI, GLiNER, GPU monitoring)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_DIR"

# Ensure logs directory exists for promtail
mkdir -p logs

GPU_FLAG=""
if [[ "${1:-}" == "--gpu" ]]; then
    GPU_FLAG="--profile gpu"
    echo "Starting ORACLE stack with GPU services and monitoring..."
else
    echo "Starting ORACLE stack with monitoring..."
fi

# Start main infrastructure
docker compose up -d

# Start monitoring stack
docker compose -f monitoring/docker-compose.monitoring.yml up -d ${GPU_FLAG}

echo ""
echo "=== ORACLE Services ==="
docker compose ps --format "table {{.Name}}\t{{.Status}}\t{{.Ports}}"

echo ""
echo "=== Monitoring Services ==="
docker compose -f monitoring/docker-compose.monitoring.yml ps --format "table {{.Name}}\t{{.Status}}\t{{.Ports}}"

echo ""
echo "=== Access URLs ==="
echo "  Grafana:       http://localhost:13000  (admin/admin)"
echo "  Prometheus:    http://localhost:19090"
echo "  Loki:          http://localhost:13100"
echo "  Alertmanager:  http://localhost:19093"
echo "  cAdvisor:      http://localhost:18081"
echo "  Node Exporter: http://localhost:19100/metrics"
echo ""
echo "To stop: docker compose -f docker-compose.yml -f monitoring/docker-compose.monitoring.yml down"
