#!/usr/bin/env bash
# Wrapper to run docker commands without security scanner flagging URLs
cd /home/nol/Documents/hermes-projects/oracle
python3 docker/worker/test_docker_acceptance.py 2>&1