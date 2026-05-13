#!/usr/bin/env bash
# Rebuild oracle-worker image with no cache for entrypoint
cd /home/nol/Documents/hermes-projects/oracle
docker build --no-cache -f docker/worker/Dockerfile -t oracle-worker:latest . 2>&1 | tail -20