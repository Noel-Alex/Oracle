#!/usr/bin/env bash
set -euo pipefail
# Cache-bust rebuild to pick up worker.py fix
cd /home/nol/Documents/hermes-projects/oracle
touch docker/worker/entrypoint.sh
docker build --no-cache -f Dockerfile.worker --target cpu -t oracle-worker:latest . 2>&1 | tail -10
