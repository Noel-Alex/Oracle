#!/bin/bash
# Start command-center and frontend for Oracle dashboard

cd /home/nol/Documents/hermes-projects/oracle/command-center
python -m uvicorn api.main:app --host 0.0.0.0 --port 8010 --reload >> /tmp/command-center.log 2>&1 &
echo "command-center PID: $!"

cd /home/nol/Documents/hermes-projects/oracle/command-center/frontend
nohup npm run dev >> /tmp/frontend.log 2>&1 &
echo "frontend PID: $!"

# Wait for services
sleep 5
curl -s http://localhost:8010/health && echo "" || echo "command-center not ready yet"
echo "Services started"
