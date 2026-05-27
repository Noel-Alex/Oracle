"""FastAPI REST router and WebSocket handler for worker pool metrics."""

from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, WebSocket, Request, Response

router = APIRouter()
logger = logging.getLogger(__name__)


def _get_collector(request: Request):
    return getattr(request.app.state, "worker_collector", None)


# ---- REST endpoints ---------------------------------------------------------

@router.post("/api/v1/workers/heartbeat")
async def worker_heartbeat(request: Request):
    """Register/heartbeat endpoint for active workers."""
    collector = _get_collector(request)
    if collector is None:
        return {"error": "worker collector not configured"}
    payload = await request.json()
    ip = request.client.host if request.client else "unknown"
    collector.register_heartbeat(payload, ip)
    return {"status": "ok"}


@router.get("/api/v1/workers/metrics")
async def worker_metrics(request: Request):
    """Expose Prometheus exposition metrics for all active workers."""
    collector = _get_collector(request)
    if collector is None:
        return Response(content="# Worker collector not configured\n", media_type="text/plain")

    # Clean stale entries before generating metrics
    collector.cleanup_stale_workers()

    lines = []
    # Help/Type annotations
    lines.append("# HELP worker_tasks_received_total Total tasks received by the worker.")
    lines.append("# TYPE worker_tasks_received_total counter")
    lines.append("# HELP worker_tasks_succeeded_total Total tasks succeeded by the worker.")
    lines.append("# TYPE worker_tasks_succeeded_total counter")
    lines.append("# HELP worker_tasks_failed_total Total tasks failed by the worker.")
    lines.append("# TYPE worker_tasks_failed_total counter")
    lines.append("# HELP worker_uptime_seconds Worker process uptime in seconds.")
    lines.append("# TYPE worker_uptime_seconds gauge")
    lines.append("# HELP worker_heartbeat_age_seconds Seconds since the last heartbeat from this worker.")
    lines.append("# TYPE worker_heartbeat_age_seconds gauge")
    lines.append("# HELP worker_cpu_utilization_percent Host CPU utilization percentage.")
    lines.append("# TYPE worker_cpu_utilization_percent gauge")
    lines.append("# HELP worker_memory_used_bytes Host memory used in bytes.")
    lines.append("# TYPE worker_memory_used_bytes gauge")
    lines.append("# HELP worker_memory_total_bytes Host memory total in bytes.")
    lines.append("# TYPE worker_memory_total_bytes gauge")
    lines.append("# HELP worker_disk_used_bytes Host disk used in bytes.")
    lines.append("# TYPE worker_disk_used_bytes gauge")
    lines.append("# HELP worker_disk_total_bytes Host disk total in bytes.")
    lines.append("# TYPE worker_disk_total_bytes gauge")
    lines.append("# HELP gpu_vram_used_bytes GPU VRAM used in bytes.")
    lines.append("# TYPE gpu_vram_used_bytes gauge")
    lines.append("# HELP gpu_temperature_celsius GPU temperature in degrees Celsius.")
    lines.append("# TYPE gpu_temperature_celsius gauge")
    lines.append("# HELP gpu_utilization_percent GPU core utilization percentage.")
    lines.append("# TYPE gpu_utilization_percent gauge")
    lines.append("# HELP worker_capability_info Worker capability presence indicator.")
    lines.append("# TYPE worker_capability_info gauge")

    now = time.time()
    for worker_id, w in collector._workers_db.items():
        ip = w.get("ip", "unknown")
        stats = w.get("stats", {})
        host_metrics = w.get("host_metrics", {})
        caps = w.get("capabilities", [])
        last_seen = w.get("last_seen", now)
        age = now - last_seen

        labels = f'worker_id="{worker_id}",ip="{ip}"'

        lines.append(f'worker_tasks_received_total{{{labels}}} {stats.get("tasks_received", 0)}')
        lines.append(f'worker_tasks_succeeded_total{{{labels}}} {stats.get("tasks_succeeded", 0)}')
        lines.append(f'worker_tasks_failed_total{{{labels}}} {stats.get("tasks_failed", 0)}')
        lines.append(f'worker_uptime_seconds{{{labels}}} {stats.get("uptime_seconds", 0.0):.1f}')
        lines.append(f'worker_heartbeat_age_seconds{{{labels}}} {age:.2f}')

        if "cpu_percent" in host_metrics:
            lines.append(f'worker_cpu_utilization_percent{{{labels}}} {host_metrics["cpu_percent"]}')
        if "ram_used" in host_metrics:
            lines.append(f'worker_memory_used_bytes{{{labels}}} {host_metrics["ram_used"]}')
        if "ram_total" in host_metrics:
            lines.append(f'worker_memory_total_bytes{{{labels}}} {host_metrics["ram_total"]}')
        if "disk_used" in host_metrics:
            lines.append(f'worker_disk_used_bytes{{{labels}}} {host_metrics["disk_used"]}')
        if "disk_total" in host_metrics:
            lines.append(f'worker_disk_total_bytes{{{labels}}} {host_metrics["disk_total"]}')

        for cap in caps:
            lines.append(f'worker_capability_info{{worker_id="{worker_id}",ip="{ip}",capability="{cap}"}} 1')

        # GPUs
        gpus = host_metrics.get("gpus", [])
        for i, gpu in enumerate(gpus):
            gpu_name = gpu.get("name", f"gpu-{i}")
            gpu_labels = f'{labels},gpu_id="{i}",gpu_name="{gpu_name}"'
            if "vram_used" in gpu:
                lines.append(f'gpu_vram_used_bytes{{{gpu_labels}}} {gpu["vram_used"]}')
            if "temperature" in gpu:
                lines.append(f'gpu_temperature_celsius{{{gpu_labels}}} {gpu["temperature"]}')
            if "utilization" in gpu:
                lines.append(f'gpu_utilization_percent{{{gpu_labels}}} {gpu["utilization"]}')

    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@router.get("/api/v1/workers")
async def workers_overview(request: Request):
    """Return a snapshot of the entire worker pool."""
    collector = _get_collector(request)
    if collector is None:
        return {"error": "worker collector not configured"}
    return collector.get_latest() or {}


@router.get("/api/v1/workers/topology")
async def workers_topology(request: Request):
    """Swarm topology connection graph."""
    collector = _get_collector(request)
    if collector is None:
        return {"links": []}
    data = collector.get_latest() or {}
    return {"links": data.get("topology_links", [])}


@router.get("/api/v1/workers/role-summary")
async def workers_role_summary(request: Request):
    """Per-role worker counts."""
    collector = _get_collector(request)
    if collector is None:
        return {"roles": []}
    data = collector.get_latest() or {}
    return {"roles": data.get("role_summary", [])}


@router.get("/api/v1/workers/heatmap")
async def workers_heatmap(request: Request):
    """Resource utilisation heatmap across workers."""
    collector = _get_collector(request)
    if collector is None:
        return {"heatmap": []}
    data = collector.get_latest() or {}
    return {"heatmap": data.get("resource_heatmap", [])}


@router.get("/api/v1/workers/registration-timeline")
async def workers_registration_timeline(request: Request):
    """Worker join/leave events."""
    collector = _get_collector(request)
    if collector is None:
        return {"events": []}
    data = collector.get_latest() or {}
    return {"events": data.get("registration_events", [])}


@router.get("/api/v1/workers/abandoned-tasks")
async def workers_abandoned_tasks(request: Request):
    """Abandoned tasks from dead workers."""
    collector = _get_collector(request)
    if collector is None:
        return {"tasks": []}
    data = collector.get_latest() or {}
    return {"tasks": data.get("abandoned_tasks", [])}


# ---- WebSocket endpoint ----------------------------------------------------

@router.websocket("/ws/workers")
async def ws_workers(websocket: WebSocket):
    """WebSocket streaming worker pool snapshots."""
    collector = getattr(websocket.app.state, "worker_collector", None)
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
