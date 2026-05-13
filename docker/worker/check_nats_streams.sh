#!/usr/bin/env bash
set -euo pipefail

# Check what streams exist via NATS monitoring API
echo "=== NATS monitoring ==="
docker exec oracle-nats sh -c 'wget -qO- http://localhost:8222/streamz' 2>/dev/null || echo "Cannot reach streamz endpoint"

echo ""
echo "=== Stream subjects from nats_protocol.py ==="
if [ -f /home/nol/Documents/hermes-projects/oracle/oracle/ingestion/nats_protocol.py ]; then
    grep -n "STREAM_DEFS\|subjects\|name\s*=\|class StreamDef" /home/nol/Documents/hermes-projects/oracle/oracle/ingestion/nats_protocol.py 2>/dev/null | head -40
fi

echo ""
echo "=== init-nats-streams.py stream names ==="
if [ -f /home/nol/Documents/hermes-projects/oracle/scripts/init-nats-streams.py ]; then
    grep -n "stream\|STREAM\|subject" /home/nol/Documents/hermes-projects/oracle/scripts/init-nats-streams.py 2>/dev/null | head -30
fi
