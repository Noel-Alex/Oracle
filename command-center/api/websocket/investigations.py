"""WebSocket endpoint: push investigation updates from PostgreSQL polling."""
import asyncio
import logging

from fastapi import WebSocket

logger = logging.getLogger(__name__)


async def ws_investigations(websocket: WebSocket, service):
    """Stream investigation list + selected detail.
    Polls the InvestigationService every 5 seconds."""
    await websocket.accept()
    try:
        while True:
            invs = await service.list_investigations()
            msg = {
                "type": "investigations_update",
                "investigations": [
                    {
                        "id": i.id, "name": i.name, "question": i.question,
                        "status": i.status, "completion_pct": i.completion_pct,
                        "created_at": i.created_at, "updated_at": i.updated_at,
                        "duration_seconds": i.duration_seconds,
                        "agent_count": i.agent_count,
                        "tokens_consumed": i.tokens_consumed,
                        "cost_usd": i.cost_usd,
                    }
                    for i in invs
                ],
            }
            await websocket.send_json(msg)
            await asyncio.sleep(5)
    except Exception:
        logger.info("Investigations WebSocket disconnected", exc_info=True)
