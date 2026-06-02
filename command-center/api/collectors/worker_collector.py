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
            "aggregate_throughput": {
                "chunks_per_sec": 0.0,
                "entities_per_sec": 0.0,
                "embeddings_per_sec": 0.0,
                "parsing_per_sec": 0.0,
            },
        }

    # ---- lifecycle ----------------------------------------------------------

    async def start(self) -> None:
        if self._task is not None:
            return
        self._started_at = time.time()
        self._latest = self._collect_snapshot()
        self._task = asyncio.create_task(self._poll_loop(), name="worker-collector")
        # Auto-discover Docker workers and bridge their metrics
        self._worker_bridge_task = asyncio.create_task(
            self._worker_bridge_loop(), name="worker-bridge"
        )
        logger.info("WorkerCollector started (poll interval %.1fs)", self._interval)

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        if hasattr(self, "_worker_bridge_task") and self._worker_bridge_task is not None:
            self._worker_bridge_task.cancel()
            try:
                await self._worker_bridge_task
            except asyncio.CancelledError:
                pass
            self._worker_bridge_task = None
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

    # ---- aggregation methods -----------------------------------------------
    # These aggregate data across ALL active workers in _workers_db.

    def get_active_workers(self) -> dict[str, dict]:
        """Return workers with heartbeat in the last 30 seconds."""
        now = time.time()
        return {
            wid: w for wid, w in self._workers_db.items()
            if now - w.get("last_seen", 0) < 30
        }

    @property
    def active_worker_count(self) -> int:
        return len(self.get_active_workers())

    def aggregate_throughput(self) -> dict:
        """Sum throughput rates across all active workers."""
        rates = {"parsing_per_sec": 0.0, "chunking_per_sec": 0.0,
                 "embedding_per_sec": 0.0, "extraction_per_sec": 0.0}
        for w in self.get_active_workers().values():
            tp = w.get("throughput_rates", {})
            for k in rates:
                rates[k] += tp.get(k, 0.0)
        for k in rates:
            rates[k] = round(rates[k], 2)
        return rates

    def aggregate_gpu_metrics(self) -> list[dict]:
        """Return all GPUs from all active workers, labeled by worker_id."""
        gpus = []
        for wid, w in self.get_active_workers().items():
            for gpu in w.get("host_metrics", {}).get("gpus", []):
                gpus.append({
                    "worker_id": wid,
                    **gpu,
                })
        return gpus

    def aggregate_cpu_ram(self) -> dict:
        """Aggregate CPU/RAM across active workers."""
        total_cpu = 0.0
        total_ram_used = 0
        total_ram_total = 0
        count = 0
        for w in self.get_active_workers().values():
            hm = w.get("host_metrics", {})
            total_cpu += hm.get("cpu_percent", 0.0)
            total_ram_used += hm.get("ram_used", 0)
            total_ram_total += hm.get("ram_total", 0)
            count += 1
        return {
            "worker_count": count,
            "avg_cpu_percent": round(total_cpu / max(count, 1), 1),
            "total_ram_used": total_ram_used,
            "total_ram_total": total_ram_total,
            "ram_used_pct": round((total_ram_used / max(total_ram_total, 1)) * 100, 1),
        }

    def aggregate_stage_progress(self) -> dict:
        """Merge stage progress across all active workers."""
        stages = {}
        for w in self.get_active_workers().values():
            sp = w.get("stage_progress", {})
            for stage, info in sp.items():
                if stage == "_meta":
                    continue
                if stage not in stages:
                    stages[stage] = {"rate_per_sec": 0.0, "queue_depth": 0, "workers": 0}
                stages[stage]["rate_per_sec"] += info.get("rate_per_sec", 0.0)
                stages[stage]["queue_depth"] += info.get("queue_depth", 0)
                stages[stage]["workers"] += 1
        for s in stages.values():
            s["rate_per_sec"] = round(s["rate_per_sec"], 2)
        return stages

    def aggregate_chunk_stats(self) -> dict:
        """Aggregate chunk stats across active workers."""
        total_chunks = 0
        total_rate = 0.0
        for w in self.get_active_workers().values():
            cs = w.get("chunk_stats", {})
            total_chunks += cs.get("total_chunks_estimate", 0)
            total_rate += cs.get("chunks_per_sec", 0.0)
        return {
            "total_chunks": total_chunks,
            "aggregate_chunks_per_sec": round(total_rate, 2),
        }

    def aggregate_entity_stats(self) -> dict:
        """Aggregate entity stats across active workers."""
        total_entities = 0
        total_rate = 0.0
        for w in self.get_active_workers().values():
            es = w.get("entity_stats", {})
            total_entities += es.get("total_entities_estimate", 0)
            total_rate += es.get("entities_per_sec", 0.0)
        return {
            "total_entities": total_entities,
            "aggregate_entities_per_sec": round(total_rate, 2),
        }

    def cleanup_stale_workers(self) -> None:
        """Mark workers as stale but preserve them so the UI can show
        every worker that has ever connected, with its current status.

        Workers are removed only after 24h of inactivity to keep the
        database from growing unbounded.
        """
        now = time.time()
        for worker_id in list(self._workers_db.keys()):
            w = self._workers_db[worker_id]
            if now - w.get("last_seen", now) > 86_400:  # 24 hours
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

    # ---- Docker worker bridge -----------------------------------------------

    async def _worker_bridge_loop(self) -> None:
        """Periodically poll Docker worker health endpoints and register heartbeats.

        Workers on the Docker network send heartbeats to the Tailscale coordinator.
        This bridge reads their Prometheus metrics via the host-mapped ports and
        registers them locally so the command-center UI stays live.
        """
        import httpx  # local import so the module loads without httpx at import time
        while True:
            try:
                await self._discover_and_bridge()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Worker bridge poll failed")
            await asyncio.sleep(self._interval)

    async def _discover_and_bridge(self) -> None:
        """Discover Docker workers and self-register their heartbeats."""
        import httpx

        # Known worker endpoints (host-mapped ports from docker-compose)
        worker_endpoints = [
            ("oracle-worker", "http://127.0.0.1:18080"),
        ]

        for worker_id, base_url in worker_endpoints:
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    # Get Prometheus metrics
                    resp = await client.get(f"{base_url}/metrics")
                    if resp.status_code != 200:
                        continue
                    metrics_text = resp.text

                    # Parse capabilities from metrics
                    caps = []
                    for line in metrics_text.split("\n"):
                        if "worker_capability_info" in line and " 1" in line:
                            cap = line.split('capability="')[1].split('"')[0] if 'capability="' in line else None
                            if cap:
                                caps.append(cap)

                    # Parse uptime
                    uptime = 0.0
                    for line in metrics_text.split("\n"):
                        if "worker_uptime_seconds" in line:
                            try:
                                uptime = float(line.split()[-1])
                            except (ValueError, IndexError):
                                pass

                    # Build heartbeat payload from metrics
                    payload = {
                        "worker_id": worker_id,
                        "name": worker_id,
                        "capabilities": caps,
                        "pid": None,
                        "health_port": 8080,
                        "current_task": None,
                        "stats": {
                            "uptime_seconds": int(uptime),
                            "tasks_succeeded": 0,
                            "tasks_failed": 0,
                        },
                        "host_metrics": self._get_host_metrics(),
                        "throughput_rates": {
                            "chunking_per_sec": 0.0,
                            "extraction_per_sec": 0.0,
                            "embedding_per_sec": 0.0,
                            "parsing_per_sec": 0.0,
                        },
                    }

                    # Parse task counts
                    for line in metrics_text.split("\n"):
                        if "worker_tasks_succeeded_total" in line:
                            try:
                                payload["stats"]["tasks_succeeded"] = int(float(line.split()[-1]))
                            except (ValueError, IndexError):
                                pass
                        elif "worker_tasks_failed_total" in line:
                            try:
                                payload["stats"]["tasks_failed"] = int(float(line.split()[-1]))
                            except (ValueError, IndexError):
                                pass

                    self.register_heartbeat(payload, "127.0.0.1")
                    logger.debug("worker_bridge_heartbeat worker=%s caps=%s", worker_id, caps)

            except (httpx.ConnectError, httpx.TimeoutException, OSError):
                pass  # Worker not reachable — skip

    @staticmethod
    def _get_host_metrics() -> dict:
        """Collect host-level metrics for worker registration."""
        try:
            import psutil
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("/")
            cpu = psutil.cpu_percent(interval=0.1)
            return {
                "cpu_percent": cpu,
                "ram_used": mem.used,
                "ram_total": mem.total,
                "disk_used": disk.used,
                "disk_total": disk.total,
                "gpus": [],
            }
        except ImportError:
            return {
                "cpu_percent": 0.0,
                "ram_used": 0,
                "ram_total": 0,
                "disk_used": 0,
                "disk_total": 0,
                "gpus": [],
            }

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
                # Per-worker pipeline throughput rates from the ingestion metrics collector
                "throughput": {
                    "chunks_per_sec": w.get("throughput_rates", {}).get("chunking_per_sec", 0.0),
                    "entities_per_sec": w.get("throughput_rates", {}).get("extraction_per_sec", 0.0),
                    "embeddings_per_sec": w.get("throughput_rates", {}).get("embedding_per_sec", 0.0),
                    "parsing_per_sec": w.get("throughput_rates", {}).get("parsing_per_sec", 0.0),
                },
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

        # Aggregate throughput across all active workers
        aggregate_throughput: dict = {
            "chunks_per_sec": 0.0,
            "entities_per_sec": 0.0,
            "embeddings_per_sec": 0.0,
            "parsing_per_sec": 0.0,
        }
        for w in workers_list:
            tp = w.get("throughput", {})
            aggregate_throughput["chunks_per_sec"] += tp.get("chunks_per_sec", 0.0)
            aggregate_throughput["entities_per_sec"] += tp.get("entities_per_sec", 0.0)
            aggregate_throughput["embeddings_per_sec"] += tp.get("embeddings_per_sec", 0.0)
            aggregate_throughput["parsing_per_sec"] += tp.get("parsing_per_sec", 0.0)
        # Round for display
        for k in aggregate_throughput:
            aggregate_throughput[k] = round(aggregate_throughput[k], 2)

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
            "aggregate_throughput": aggregate_throughput,
        }
