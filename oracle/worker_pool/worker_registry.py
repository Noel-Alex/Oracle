"""
ORACLE Worker Registry — tracks worker state, roles, and health.

Maintains an in-memory registry of all workers in the pool, their assigned
roles, capabilities, heartbeat timestamps, and health status. Thread-safe
for concurrent access by the pool manager CLI threads.
"""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional, Set
import threading
import logging

logger = logging.getLogger("oracle.worker_pool.registry")


class WorkerStatus(str, Enum):
    STARTING = "starting"
    RUNNING = "running"
    DRAINING = "draining"
    STOPPED = "stopped"
    DEAD = "dead"


VALID_ROLES = {
    "parser",
    "extractor",
    "embedder",
    "graph-writer",
    "reasoning-worker",
}

# Map from human role names to the worker.py capability strings
ROLE_CAPABILITIES: Dict[str, Set[str]] = {
    "parser": {"parsing"},
    "extractor": {"extraction"},
    "embedder": {"embedding"},
    "graph-writer": set(),  # subscribes via graph_writes stream separately
    "reasoning-worker": set(),  # uses investigation stream
}


@dataclass
class WorkerRecord:
    """Immutable snapshot of a worker's known state at a point in time."""
    worker_id: str
    role: str
    capabilities: Set[str]
    status: WorkerStatus
    pid: Optional[int]
    started_at: float
    last_heartbeat: float
    health_port: int
    current_task: Optional[str]
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def uptime(self) -> float:
        return time.time() - self.started_at

    def to_dict(self) -> Dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "role": self.role,
            "capabilities": list(self.capabilities),
            "status": self.status.value,
            "pid": self.pid,
            "started_at": self.started_at,
            "last_heartbeat": self.last_heartbeat,
            "health_port": self.health_port,
            "current_task": self.current_task,
            "uptime_seconds": round(self.uptime, 1),
            **self.metadata,
        }


class WorkerRegistry:
    """Thread-safe in-memory registry of worker states.

    Stores both live workers (running or draining) and dead workers
    (for task recovery).
    """

    def __init__(
        self,
        heartbeat_timeout: float = 30.0,
        dead_grace_period: float = 60.0,
    ):
        self._lock = threading.RLock()
        self._workers: Dict[str, WorkerRecord] = {}
        # Workers that died with a task in flight:
        # worker_id -> { "task_id": ..., "capability": ..., "died_at": float }
        self._abandoned_tasks: List[Dict[str, Any]] = []
        self._heartbeat_timeout = heartbeat_timeout
        self._dead_grace_period = dead_grace_period

    # --- CRUD ---

    def register(
        self,
        worker_id: Optional[str] = None,
        role: str = "parser",
        capabilities: Optional[Set[str]] = None,
        health_port: int = 8080,
        pid: Optional[int] = None,
    ) -> WorkerRecord:
        """Register a new or restarting worker."""
        if role not in VALID_ROLES:
            raise ValueError(f"Unknown role '{role}', expected one of {sorted(VALID_ROLES)}")

        wid = worker_id or f"worker-{role}-{uuid.uuid4().hex[:8]}"
        caps = capabilities or ROLE_CAPABILITIES.get(role, set())
        now = time.time()

        with self._lock:
            if wid in self._workers:
                existing = self._workers[wid]
                record = WorkerRecord(
                    worker_id=wid,
                    role=role,
                    capabilities=caps,
                    status=WorkerStatus.STARTING if existing.status != WorkerStatus.STARTING else existing.status,
                    pid=pid or existing.pid,
                    started_at=existing.started_at,
                    last_heartbeat=now,
                    health_port=health_port,
                    current_task=existing.current_task,
                    metadata=existing.metadata,
                )
            else:
                record = WorkerRecord(
                    worker_id=wid,
                    role=role,
                    capabilities=caps,
                    status=WorkerStatus.STARTING,
                    pid=pid,
                    started_at=now,
                    last_heartbeat=now,
                    health_port=health_port,
                    current_task=None,
                )
            self._workers[wid] = record
        logger.info("worker_registered id=%s role=%s caps=%s", wid, role, sorted(caps))
        return record

    def update_status(self, worker_id: str, status: WorkerStatus) -> Optional[WorkerRecord]:
        """Transition a worker to a new status."""
        with self._lock:
            rec = self._workers.get(worker_id)
            if rec is None:
                return None
            # If worker was running and is now dead, log abandoned tasks
            if rec.status == WorkerStatus.RUNNING and status == WorkerStatus.DEAD:
                pass  # caller should call record_abandoned_task first
            obj = object.__new__(WorkerRecord)
            obj.__dict__.update(asdict(rec))
            # dataclass asdict doesn't keep Set type, rebuild
            new_rec = WorkerRecord(
                worker_id=rec.worker_id,
                role=rec.role,
                capabilities=rec.capabilities,
                status=status,
                pid=rec.pid,
                started_at=rec.started_at,
                last_heartbeat=(time.time() if status in (WorkerStatus.DRAINING, WorkerStatus.DEAD) else rec.last_heartbeat),
                health_port=rec.health_port,
                current_task=rec.current_task if status not in (WorkerStatus.STOPPED, WorkerStatus.DEAD) else None,
                metadata=dict(rec.metadata),
            )
            self._workers[worker_id] = new_rec
        logger.info("worker_status_change id=%s %s -> %s", worker_id, rec.status.value, status.value)
        return new_rec

    def heartbeat(self, worker_id: str, current_task: Optional[str] = None) -> bool:
        """Record a heartbeat. Returns False if worker not found."""
        with self._lock:
            rec = self._workers.get(worker_id)
            if rec is None:
                return False
            new_rec = WorkerRecord(
                worker_id=rec.worker_id,
                role=rec.role,
                capabilities=rec.capabilities,
                status=rec.status,
                pid=rec.pid,
                started_at=rec.started_at,
                last_heartbeat=time.time(),
                health_port=rec.health_port,
                current_task=current_task,
                metadata=dict(rec.metadata),
            )
            self._workers[worker_id] = new_rec
        return True

    def get(self, worker_id: str) -> Optional[WorkerRecord]:
        with self._lock:
            return self._workers.get(worker_id)

    def list_all(self) -> List[WorkerRecord]:
        with self._lock:
            return list(self._workers.values())

    def list_by_role(self, role: str) -> List[WorkerRecord]:
        with self._lock:
            return [w for w in self._workers.values() if w.role == role]

    def list_alive(self) -> List[WorkerRecord]:
        with self._lock:
            return [w for w in self._workers.values() if w.status in (WorkerStatus.RUNNING, WorkerStatus.STARTING)]

    def list_dead(self) -> List[WorkerRecord]:
        with self._lock:
            return [w for w in self._workers.values() if w.status == WorkerStatus.DEAD]

    def count_by_role(self, role: str) -> int:
        return len(self.list_by_role(role))

    # --- Abandoned task tracking ---

    def record_abandoned_task(
        self, worker_id: str, task_id: str, capability: str,
    ) -> None:
        """Mark that a worker died while processing a task."""
        entry = {
            "worker_id": worker_id,
            "task_id": task_id,
            "capability": capability,
            "died_at": time.time(),
        }
        with self._lock:
            self._abandoned_tasks.append(entry)
        logger.warning("task_abandoned worker=%s task_id=%s capability=%s", worker_id, task_id, capability)

    def drain_abandoned_tasks(self) -> List[Dict[str, Any]]:
        """Return and clear abandoned tasks for re-dispatch."""
        with self._lock:
            tasks = list(self._abandoned_tasks)
            self._abandoned_tasks.clear()
        return tasks

    # --- Health detection ---

    def detect_dead_workers(self) -> List[str]:
        """Return worker_ids that have missed their heartbeat timeout."""
        cutoff = time.time() - self._heartbeat_timeout
        dead = []
        with self._lock:
            for wid, rec in self._workers.items():
                if rec.status in (WorkerStatus.RUNNING, WorkerStatus.STARTING):
                    if rec.last_heartbeat < cutoff:
                        dead.append(wid)
        return dead

    def mark_heartbeat_timeouts_as_dead(self) -> List[str]:
        """Detect and mark timed-out workers as dead. Returns list of newly dead IDs."""
        candidates = self.detect_dead_workers()
        newly_dead = []
        for wid in candidates:
            rec = self.get(wid)
            if rec and rec.status not in (WorkerStatus.DEAD, WorkerStatus.STOPPED):
                self.update_status(wid, WorkerStatus.DEAD)
                newly_dead.append(wid)
        return newly_dead

    def snapshot(self) -> Dict[str, Any]:
        """JSON-serializable snapshot of the entire registry."""
        with self._lock:
            workers = [w.to_dict() for w in self._workers.values()]
            abandoned = list(self._abandoned_tasks)
        return {
            "total_workers": len(workers),
            "alive": sum(1 for w in workers if w["status"] in ("running", "starting")),
            "dead": sum(1 for w in workers if w["status"] == "dead"),
            "draining": sum(1 for w in workers if w["status"] == "draining"),
            "abandoned_tasks": len(abandoned),
            "workers": workers,
            "abandoned": abandoned,
        }
