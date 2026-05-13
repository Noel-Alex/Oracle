#!/bin/bash
# Quick-start: validate docker-compose.yml syntax and config without starting services
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "Validating docker Compose configuration..."
docker compose config --quiet
echo "Validation passed."
