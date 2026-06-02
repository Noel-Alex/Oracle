"""Live metrics REST + WebSocket endpoints.

These endpoints return aggregated data from worker heartbeats (PUSH model).
Data comes from WorkerCollector which aggregates across all active workers.
No Prometheus querying needed — workers push, API aggregates.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, WebSocket, Request

router = APIRouter()
logger = logging.getLogger(__name__)


def _get_collector(request: Request):
    return getattr(request.app.state, "worker_collector", None)


# ---- REST: ingestion throughput -------------------------------------------

@router.get("/api/v1/live/ingestion/throughput")
async def live_ingestion_throughput(request: Request):
    """Aggregated per-stage throughput from all active workers."""
    collector = _get_collector(request)
    if collector is None:
        return {"error": "worker collector not configured"}

    agg_tp = collector.aggregate_throughput()
    return {
        "parsing_per_sec": agg_tp.get("parsing_per_sec", 0.0),
        "chunking_per_sec": agg_tp.get("chunking_per_sec", 0.0),
        "embedding_per_sec": agg_tp.get("embedding_per_sec", 0.0),
        "extraction_per_sec": agg_tp.get("extraction_per_sec", 0.0),
        "active_workers": collector.active_worker_count,
    }


# ---- REST: ingestion progress --------------------------------------------

@router.get("/api/v1/live/ingestion/progress")
async def live_ingestion_progress(request: Request):
    """Live progress: per-stage rates, queue depths, active task count."""
    collector = _get_collector(request)
    if collector is None:
        return {"error": "worker collector not configured"}

    stages = collector.aggregate_stage_progress()
    active = collector.get_active_workers()

    # Determine current pipeline status
    active_tasks = sum(1 for w in active.values() if w.get("current_task"))
    pipeline_status = "running" if active_tasks > 0 else "idle"

    return {
        "pipeline_status": pipeline_status,
        "active_workers": collector.active_worker_count,
        "active_tasks": active_tasks,
        "stages": stages,
    }


# ---- REST: live workers --------------------------------------------------

@router.get("/api/v1/live/workers")
async def live_workers(request: Request):
    """All active workers with live CPU/GPU/RAM/task data."""
    collector = _get_collector(request)
    if collector is None:
        return {"error": "worker collector not configured"}

    active = collector.get_active_workers()
    workers = []
    for wid, w in active.items():
        hm = w.get("host_metrics", {})
        stats = w.get("stats", {})
        tp = w.get("throughput_rates", {})
        sp = w.get("stage_progress", {})

        workers.append({
            "worker_id": wid,
            "capabilities": w.get("capabilities", []),
            "current_task": w.get("current_task"),
            "pid": w.get("pid"),
            "uptime_seconds": stats.get("uptime_seconds", 0),
            "cpu_percent": hm.get("cpu_percent", 0.0),
            "ram_used": hm.get("ram_used", 0),
            "ram_total": hm.get("ram_total", 0),
            "disk_used": hm.get("disk_used", 0),
            "disk_total": hm.get("disk_total", 0),
            "gpus": hm.get("gpus", []),
            "throughput": {
                "parsing_per_sec": tp.get("parsing_per_sec", 0.0),
                "chunking_per_sec": tp.get("chunking_per_sec", 0.0),
                "embedding_per_sec": tp.get("embedding_per_sec", 0.0),
                "extraction_per_sec": tp.get("extraction_per_sec", 0.0),
            },
            "stage_progress": {
                k: v for k, v in sp.items() if k != "_meta"
            },
            "tasks_succeeded": stats.get("tasks_succeeded", 0),
            "tasks_failed": stats.get("tasks_failed", 0),
        })

    return {
        "workers": workers,
        "active_count": len(workers),
        "aggregate_throughput": collector.aggregate_throughput(),
        "aggregate_cpu_ram": collector.aggregate_cpu_ram(),
    }


# ---- REST: system GPU ----------------------------------------------------

@router.get("/api/v1/live/system/gpu")
async def live_system_gpu(request: Request):
    """All GPUs from all active workers."""
    collector = _get_collector(request)
    if collector is None:
        return {"gpus": []}

    gpus = collector.aggregate_gpu_metrics()
    return {
        "gpus": gpus,
        "total_vram_used": sum(g.get("vram_used", 0) for g in gpus),
        "total_vram_total": sum(g.get("vram_total", 0) for g in gpus),
        "avg_utilization_pct": round(
            sum(g.get("utilization", 0) for g in gpus) / max(len(gpus), 1), 1
        ),
    }


# ---- REST: chunk stats ---------------------------------------------------

@router.get("/api/v1/live/ingestion/chunk-stats")
async def live_chunk_stats(request: Request):
    """Aggregated chunk quality statistics."""
    collector = _get_collector(request)
    if collector is None:
        return {"error": "worker collector not configured"}

    return collector.aggregate_chunk_stats()


# ---- WebSocket: live ingestion -------------------------------------------

@router.websocket("/ws/live/ingestion")
async def ws_live_ingestion(websocket: WebSocket):
    """WebSocket pushing live ingestion throughput + progress every 2s."""
    collector = getattr(websocket.app.state, "worker_collector", None)
    await websocket.accept()
    try:
        while True:
            if collector:
                data = {
                    "throughput": collector.aggregate_throughput(),
                    "progress": collector.aggregate_stage_progress(),
                    "active_workers": collector.active_worker_count,
                    "active_tasks": sum(
                        1 for w in collector.get_active_workers().values()
                        if w.get("current_task")
                    ),
                    "chunk_stats": collector.aggregate_chunk_stats(),
                    "entity_stats": collector.aggregate_entity_stats(),
                }
            else:
                data = {"error": "collector not available"}
            await websocket.send_json(data)
            await asyncio.sleep(2)
    except Exception:
        pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
