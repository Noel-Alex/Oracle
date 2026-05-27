"""WebSocket handler for real-time system metrics."""

import asyncio
import logging

from fastapi import WebSocket, WebSocketDisconnect

from collectors.system_collector import SystemCollector

logger = logging.getLogger(__name__)


async def system_metrics_websocket(websocket: WebSocket, collector: SystemCollector):
    """WebSocket endpoint that pushes system metrics to connected clients.

    Connects clients receive the latest snapshot every `poll_interval` seconds.
    Disconnects are handled gracefully.
    """
    await websocket.accept()
    logger.info("WebSocket client connected")

    try:
        while True:
            # Wait for the polling interval before sending next update
            await asyncio.sleep(collector._interval)

            snapshot = collector.get_latest()
            if snapshot is not None:
                import json
                await websocket.send_json(snapshot)
    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected")
    except Exception:
        logger.exception("WebSocket error")
    finally:
        # Ensure the connection is properly closed
        try:
            await websocket.close()
        except Exception:
            pass
