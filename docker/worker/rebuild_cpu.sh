#!/usr/bin/env bash
# Rebuild oracle-worker image (CPU variant) with CPU-only PyTorch
set -euo pipefail
cd /home/nol/Documents/hermes-projects/oracle

docker build --no-cache \
    -f docker/worker/Dockerfile \
    -t oracle-worker:latest \
    . 2>&1
