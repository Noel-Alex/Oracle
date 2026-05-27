"""ORACLE worker pool collector.

Provides live snapshots of the worker pool state so the command
center Workers page can render real-time worker cards, topology,
and resource utilisation.

When no pool manager is available, returns an empty but well-typed
snapshot so the UI renders zero-states correctly.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class WorkerCollector:
    """Collects worker pool snapshots for the command center.

    In Phase 2 the worker pool may not be running — so snapshots
    carry structural zeros. When the pool manager is connected,
    this class will query it via HTTP health endpoints or the
    in-process registry.
    """

    VALID_ROLES = ["parser", "extractor", "embedder", "graph-writer", "reasoning-worker"]

    def __init__(self, poll_interval: float = 10.0):
        self._interval = poll_interval
        self._task: asyncio.Task | None = None
        self._started_at: float | None = None
        self._workers_db = {}
        self._latest: dict = self._get_default_snapshot()

    def _get_default_snapshot(self) -> dict:
        now = datetime.now(timezone.utc).isoformat()
        return {
            "timestamp": now,
            "pool_status": "idle",
            "uptime_seconds": 0.0,
            "total_workers": 0,
            "running_workers": 0,
            "dead_workers": 0,
            "role_summary": [
                {
                    "role": role,
                    "total_count": 0,
                    "running": 0,
                    "idle": 0,
                    "busy": 0,
                    "dead": 0,
                    "draining": 0,
                }
                for role in self.VALID_ROLES
            ],
            "workers": [],
            "topology_links": [
                {"source": "hive_mind", "target": "nats_jetstream", "type": "control"},
                {"source": "nats_jetstream", "target": "workers", "type": "task_distribution"},
                {"source": "workers", "target": "postgresql_ledger", "type": "status_updates"},
                {"source": "workers", "target": "qdrant", "type": "vector_writes"},
                {"source": "workers", "target": "neo4j", "type": "graph_writes"},
            ],
            "registration_events": [],
            "resource_heatmap": [],
            "abandoned_tasks": [],
        }

    # ---- lifecycle ----------------------------------------------------------

    async def start(self) -> None:
        if self._task is not None:
            return
        self._started_at = time.time()
        self._latest = self._collect_snapshot()
        self._task = asyncio.create_task(self._poll_loop(), name="worker-collector")
        logger.info("WorkerCollector started (poll interval %.1fs)", self._interval)

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None
        logger.info("WorkerCollector stopped")

    def get_latest(self) -> dict | None:
        return self._latest

    async def get_latest_async(self) -> dict | None:
        return self._latest

    def register_heartbeat(self, payload: dict, ip: str) -> None:
        worker_id = payload.get("worker_id")
        if not worker_id:
            return
        self._workers_db[worker_id] = {
            **payload,
            "ip": ip,
            "last_seen": time.time(),
        }

    def cleanup_stale_workers(self) -> None:
        now = time.time()
        for worker_id in list(self._workers_db.keys()):
            w = self._workers_db[worker_id]
            if now - w.get("last_seen", now) > 60.0:
                self._workers_db.pop(worker_id, None)

    def _get_primary_role(self, capabilities: list[str]) -> str:
        if not capabilities:
            return "reasoning-worker"
        for cap in capabilities:
            if cap == "parsing":
                return "parser"
            elif cap == "embedding":
                return "embedder"
            elif cap == "extraction":
                return "extractor"
            elif cap == "graph_writes":
                return "graph-writer"
        for cap in capabilities:
            if cap:
                return "reasoning-worker"
        return "reasoning-worker"

    # ---- internals ----------------------------------------------------------

    async def _poll_loop(self) -> None:
        while True:
            try:
                self._latest = self._collect_snapshot()
            except Exception:
                logger.exception("Error during worker metrics collection")
            await asyncio.sleep(self._interval)

    def _collect_snapshot(self) -> dict:
        self.cleanup_stale_workers()

        now = datetime.now(timezone.utc).isoformat()
        elapsed = time.time() - self._started_at if self._started_at else 0
        now_ts = time.time()

        # Per-role summary
        role_counts = {role: {"total_count": 0, "running": 0, "idle": 0, "busy": 0, "dead": 0, "draining": 0}
                       for role in self.VALID_ROLES}

        total_workers = 0
        running_workers = 0
        dead_workers = 0

        workers_list = []
        resource_heatmap = []

        for worker_id, w in self._workers_db.items():
            last_seen = w.get("last_seen", now_ts)
            age = now_ts - last_seen

            # Determine status
            if age > 10.0:
                status = "dead"
                dead_workers += 1
            else:
                current_task = w.get("current_task")
                if current_task:
                    status = "busy"
                else:
                    status = "idle"
                running_workers += 1

            total_workers += 1

            # Get primary role
            caps = w.get("capabilities", [])
            role = self._get_primary_role(caps)

            # Update role summary
            if role in role_counts:
                role_counts[role]["total_count"] += 1
                if status == "dead":
                    role_counts[role]["dead"] += 1
                elif status == "busy":
                    role_counts[role]["busy"] += 1
                elif status == "idle":
                    role_counts[role]["idle"] += 1

            # Construct WorkerInfo
            stats = w.get("stats", {})
            host_metrics = w.get("host_metrics", {})
            gpus = host_metrics.get("gpus", [])
            gpu_percent = 0
            if gpus:
                gpu_percent = int(sum(g.get("utilization", 0) for g in gpus) / len(gpus))

            worker_info = {
                "worker_id": worker_id,
                "name": w.get("name") or worker_id,
                "role": role,
                "status": status,
                "capabilities": caps,
                "pid": w.get("pid", None),
                "uptime_seconds": int(stats.get("uptime_seconds", 0)),
                "last_heartbeat": int(last_seen),
                "heartbeat_age_sec": round(age, 1),
                "health_port": w.get("health_port", 8080),
                "current_task": w.get("current_task", None),
                "cpu_percent": host_metrics.get("cpu_percent", 0.0),
                "memory_mb": int(host_metrics.get("ram_used", 0) / (1024 * 1024)),
                "ram_total_mb": int(host_metrics.get("ram_total", 0) / (1024 * 1024)),
                "disk_used_gb": round(host_metrics.get("disk_used", 0) / (1024 * 1024 * 1024), 1),
                "disk_total_gb": round(host_metrics.get("disk_total", 0) / (1024 * 1024 * 1024), 1),
                "gpu_percent": gpu_percent,
                "gpus": host_metrics.get("gpus", []),
                "ip": w.get("ip", "unknown"),
                "tasks_completed": stats.get("tasks_succeeded", 0),
                "tasks_failed": stats.get("tasks_failed", 0),
            }
            workers_list.append(worker_info)

            # Construct HeatmapCell
            ram_used = host_metrics.get("ram_used", 0)
            ram_total = host_metrics.get("ram_total", 0) or 1
            memory_percent = (ram_used / ram_total) * 100

            heatmap_cell = {
                "worker_id": worker_id,
                "role": role,
                "cpu_percent": host_metrics.get("cpu_percent", 0.0),
                "memory_mb": int(ram_used / (1024 * 1024)),
                "memory_percent": round(memory_percent, 1),
                "gpu_percent": gpu_percent,
            }
            resource_heatmap.append(heatmap_cell)

        role_summary: list[dict] = []
        for role in self.VALID_ROLES:
            rc = role_counts[role]
            role_summary.append({
                "role": role,
                "total_count": rc["total_count"],
                "running": rc["idle"],
                "idle": rc["idle"],
                "busy": rc["busy"],
                "dead": rc["dead"],
                "draining": rc["draining"],
            })

        # Overall status
        if elapsed < 10:
            pool_status = "standby"
        elif total_workers == 0:
            pool_status = "idle"
        elif dead_workers > 0:
            pool_status = "degraded"
        elif any(w["status"] == "busy" for w in workers_list):
            pool_status = "running"
        else:
            pool_status = "idle"

        # Static topology links
        topology_links: list[dict] = [
            {"source": "hive_mind", "target": "nats_jetstream", "type": "control"},
            {"source": "nats_jetstream", "target": "workers", "type": "task_distribution"},
            {"source": "workers", "target": "postgresql_ledger", "type": "status_updates"},
            {"source": "workers", "target": "qdrant", "type": "vector_writes"},
            {"source": "workers", "target": "neo4j", "type": "graph_writes"},
        ]

        registration_events: list[dict] = []
        abandoned_tasks: list[dict] = []

        return {
            "timestamp": now,
            "pool_status": pool_status,
            "uptime_seconds": round(elapsed, 1),
            "total_workers": total_workers,
            "running_workers": running_workers,
            "dead_workers": dead_workers,
            "role_summary": role_summary,
            "workers": workers_list,
            "topology_links": topology_links,
            "registration_events": registration_events,
            "resource_heatmap": resource_heatmap,
            "abandoned_tasks": abandoned_tasks,
        }
