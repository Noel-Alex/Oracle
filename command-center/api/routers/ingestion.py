"""FastAPI REST router and WebSocket handler for ingestion metrics."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, WebSocket, Request

router = APIRouter()
logger = logging.getLogger(__name__)


def _get_collector(request: Request):
    return getattr(request.app.state, "ingestion_collector", None)


# ---- REST endpoints ---------------------------------------------------------

@router.get("/api/v1/ingestion")
async def ingestion_overview(request: Request):
    """Return a snapshot of the ingestion pipeline."""
    collector = _get_collector(request)
    if collector is None:
        return {"error": "ingestion collector not configured"}
    return collector.get_latest() or {}


@router.get("/api/v1/ingestion/stages")
async def ingestion_stages(request: Request):
    """Return per-stage pipeline metrics."""
    collector = _get_collector(request)
    if collector is None:
        return {"stages": []}
    data = collector.get_latest() or {}
    return {"stages": data.get("stages", [])}


@router.get("/api/v1/ingestion/ledger")
async def ingestion_ledger(request: Request, limit: int = 50, offset: int = 0):
    """Paginated document ledger entries."""
    collector = _get_collector(request)
    if collector is None:
        return {"entries": [], "total": 0}
    data = collector.get_latest() or {}
    entries = data.get("ledger_entries", [])
    return {
        "entries": entries[offset : offset + limit],
        "total": len(entries),
        "limit": limit,
        "offset": offset,
    }


@router.get("/api/v1/ingestion/errors")
async def ingestion_errors(request: Request, limit: int = 100):
    """Recent ingestion errors."""
    collector = _get_collector(request)
    if collector is None:
        return {"errors": []}
    data = collector.get_latest() or {}
    return {"errors": data.get("errors", [])[:limit]}


@router.get("/api/v1/ingestion/throughput")
async def ingestion_throughput(request: Request):
    """Throughput time-series data."""
    collector = _get_collector(request)
    if collector is None:
        return {"throughput": []}
    data = collector.get_latest() or {}
    return {"throughput": data.get("throughput", [])}


@router.get("/api/v1/ingestion/bottlenecks")
async def ingestion_bottlenecks(request: Request):
    """Current bottleneck analysis."""
    collector = _get_collector(request)
    if collector is None:
        return {"bottlenecks": []}
    data = collector.get_latest() or {}
    return {"bottlenecks": data.get("bottlenecks", [])}


# ---- WebSocket endpoint ----------------------------------------------------

@router.websocket("/ws/ingestion")
async def ws_ingestion(websocket: WebSocket):
    """WebSocket streaming ingestion pipeline snapshots."""
    collector = getattr(websocket.app.state, "ingestion_collector", None)
    await websocket.accept()
    try:
        while True:
            data = collector.get_latest() if collector else {}
            await websocket.send_json(data or {})
            await asyncio.sleep(5)
    except Exception:
        pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
