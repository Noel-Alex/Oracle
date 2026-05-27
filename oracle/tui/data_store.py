"""Data store for the ORACLE TUI — manages investigation state, worker
pool snapshots, evidence, hypotheses, and event logs.  Provides async
polling interfaces that TUI widgets subscribe to."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data classes matching the TUI's view models
# ---------------------------------------------------------------------------

@dataclass
class InvestigationSnapshot:
    id: str = ""
    question: str = ""
    status: str = "pending"
    plan: List[str] = field(default_factory=list)
    tasks: List[Dict[str, Any]] = field(default_factory=list)
    evidence_count: int = 0
    hypotheses_count: int = 0
    started_at: float = 0.0
    updated_at: float = 0.0

    @property
    def runtime_seconds(self) -> float:
        if self.started_at <= 0:
            return 0.0
        base = self.updated_at if self.updated_at > self.started_at else time.time()
        return base - self.started_at

    @property
    def runtime_display(self) -> str:
        s = self.runtime_seconds
        if s < 60:
            return f"{s:.0f}s"
        m, s = divmod(s, 60)
        return f"{int(m)}m{int(s)}s"


@dataclass
class WorkerSnapshot:
    worker_id: str = ""
    role: str = ""
    pid: int = 0
    status: str = "unknown"  # running, stopped, draining, dead
    health: str = "unknown"  # healthy, degraded, unreachable
    health_port: int = 0
    capabilities: str = ""
    started_at: float = 0.0


@dataclass
class EventEntry:
    timestamp: float = 0.0
    level: str = "INFO"
    source: str = ""
    message: str = ""

    @property
    def time_display(self) -> str:
        from datetime import datetime
        return datetime.fromtimestamp(self.timestamp).strftime("%H:%M:%S")


@dataclass
class HypothesisView:
    hypothesis_id: str = ""
    statement: str = ""
    confidence: float = 0.5
    status: str = "proposed"
    supporting: int = 0
    contradicting: int = 0


@dataclass
class EvidenceView:
    evidence_id: str = ""
    task_id: str = ""
    content: str = ""
    source_id: str = ""
    confidence: float = 0.5
    collected_at: float = 0.0

    @property
    def time_display(self) -> str:
        from datetime import datetime
        return datetime.fromtimestamp(self.collected_at).strftime("%H:%M:%S")


@dataclass
class GraphSummary:
    entities: int = 0
    relationships: int = 0
    collections: int = 0
    vectors: int = 0
    last_updated: float = 0.0


# ---------------------------------------------------------------------------
# TUI data store
# ---------------------------------------------------------------------------

class TUIStore:
    """Single source of truth for the TUI.

    Polls backend services (worker pool, investigation checkpoints) on
    timers and updates in-memory snapshots.  Widgets call ``get_*``
    methods on ``on_mount`` or in ``set_interval`` callbacks.
    """

    def __init__(
        self,
        project_root: Optional[str] = None,
        poll_interval: float = 2.0,
    ):
        self.project_root = Path(project_root) if project_root else Path(__file__).resolve().parents[1]
        self.poll_interval = poll_interval

        # In-memory state
        self.investigations: List[InvestigationSnapshot] = []
        self.workers: List[WorkerSnapshot] = []
        self.evidence: List[EvidenceView] = []
        self.hypotheses: List[HypothesisView] = []
        self.events: List[EventEntry] = []
        self.graph_summary = GraphSummary()

        # Currently selected investigation id
        self.selected_investigation: Optional[str] = None

        # Polling control
        self._poll_task: Optional[asyncio.Task] = None
        self._running = False

    # -- Public getters (widgets call these) --------------------------------

    def get_investigations(self) -> List[InvestigationSnapshot]:
        return list(self.investigations)

    def get_workers(self) -> List[WorkerSnapshot]:
        return list(self.workers)

    def get_evidence(self) -> List[EvidenceView]:
        return list(self.evidence)

    def get_hypotheses(self) -> List[HypothesisView]:
        return list(self.hypotheses)

    def get_events(self, limit: int = 200) -> List[EventEntry]:
        return list(self.events[-limit:])

    def get_graph_summary(self) -> GraphSummary:
        return self.graph_summary

    def get_selected_tasks(self) -> List[Dict[str, Any]]:
        if not self.selected_investigation:
            return []
        for inv in self.investigations:
            if inv.id == self.selected_investigation:
                return list(inv.tasks)
        return []

    def get_selected_plan(self) -> List[str]:
        if not self.selected_investigation:
            return []
        for inv in self.investigations:
            if inv.id == self.selected_investigation:
                return list(inv.plan)
        return []

    def get_selected_status(self) -> str:
        if not self.selected_investigation:
            return ""
        for inv in self.investigations:
            if inv.id == self.selected_investigation:
                return inv.status
        return ""

    # -- Public mutators (pollers and command handlers call these) ----------

    async def select_investigation(self, inv_id: str) -> None:
        """Mark an investigation as the currently selected one."""
        self.selected_investigation = inv_id
        self._add_event("TUI", "INFO", f"Selected investigation {inv_id}")
        await self._refresh_selected_details()

    async def command_start(self, question: str = "What are the latest advances in transformer architectures?") -> str:
        """Start a new investigation."""
        inv_id = f"inv-{int(time.time()):x}"
        inv = InvestigationSnapshot(
            id=inv_id,
            question=question,
            status="planning",
            started_at=time.time(),
            updated_at=time.time(),
        )
        self.investigations.append(inv)
        self.selected_investigation = inv_id
        self._add_event("TUI", "INFO", f"Started investigation {inv_id}: {question[:60]}")
        return inv_id

    async def command_pause(self) -> bool:
        """Pause the currently selected investigation."""
        for inv in self.investigations:
            if inv.id == self.selected_investigation and inv.status in ("running", "planning"):
                inv.status = "paused"
                inv.updated_at = time.time()
                self._add_event("TUI", "INFO", f"Paused investigation {inv.id}")
                return True
        self._add_event("TUI", "WARN", "No running investigation to pause")
        return False

    async def command_resume(self) -> bool:
        """Resume a paused investigation."""
        for inv in self.investigations:
            if inv.id == self.selected_investigation and inv.status == "paused":
                inv.status = "running"
                inv.updated_at = time.time()
                self._add_event("TUI", "INFO", f"Resumed investigation {inv.id}")
                return True
        self._add_event("TUI", "WARN", "No paused investigation to resume")
        return False

    async def command_stop(self) -> bool:
        """Stop the currently selected investigation."""
        for inv in self.investigations:
            if inv.id == self.selected_investigation and inv.status not in ("complete", "failed"):
                inv.status = "complete"
                inv.updated_at = time.time()
                self._add_event("TUI", "INFO", f"Stopped investigation {inv.id}")
                return True
        self._add_event("TUI", "WARN", "No active investigation to stop")
        return False

    # -- Polling ------------------------------------------------------------

    async def start_polling(self) -> None:
        """Start background polling loops."""
        self._running = True
        self._poll_task = asyncio.create_task(self._poll_loop())
        self._add_event("TUI", "INFO", "Polling started")

    async def stop_polling(self) -> None:
        """Stop background polling."""
        self._running = False
        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        self._add_event("TUI", "INFO", "Polling stopped")

    async def _poll_loop(self) -> None:
        while self._running:
            try:
                await self._poll_worker_pool()
                await self._poll_investigations()
                await self._poll_graph_summary()
            except asyncio.CancelledError:
                break
            except Exception as e:
                self._add_event("TUI", "ERROR", f"Poll error: {e}")
            await asyncio.sleep(self.poll_interval)

    async def _poll_worker_pool(self) -> None:
        """Query the worker pool manager for current workers."""
        try:
            from oracle.worker_pool import create_pool_manager
            pm = create_pool_manager(project_root=str(self.project_root))
            snap = pm.status()
            workers_list = snap.get("workers", [])
            self.workers = []
            for w in workers_list:
                ws = WorkerSnapshot(
                    worker_id=w.get("worker_id", ""),
                    role=w.get("role", ""),
                    pid=w.get("pid", 0),
                    status=w.get("status", "unknown"),
                    health=w.get("health", "unknown"),
                    health_port=w.get("health_port", 0),
                    capabilities=", ".join(w.get("capabilities", [])),
                    started_at=w.get("started_at", 0.0),
                )
                self.workers.append(ws)
            self._add_event(
                "POOL", "INFO",
                f"Pool status: {len(self.workers)} workers "
                f"({sum(1 for w in self.workers if w.health == 'healthy')} healthy)",
            )
        except Exception as e:
            # Graceful degradation — pool manager not available
            if not self.workers:
                self._add_event("POOL", "DEBUG", f"Worker pool unavailable: {e}")

    async def _poll_investigations(self) -> None:
        """Scan for investigation checkpoint files on disk."""
        try:
            ckpt_dir = self.project_root / ".oracle" / "checkpoints"
            if not ckpt_dir.exists():
                if not self.investigations:
                    self._seed_demo_investigation()
                return

            # Each checkpoint file could map to an investigation
            # For now, just refresh runtime on existing entries
            for inv in self.investigations:
                if inv.status == "running":
                    inv.updated_at = time.time()
        except Exception as e:
            self._add_event("STORE", "DEBUG", f"Investigation poll error: {e}")

    def _seed_demo_investigation(self) -> None:
        """Create a demo investigation to show the TUI has content."""
        inv = InvestigationSnapshot(
            id="inv-demo",
            question="What are the key architectural differences between MoE and dense transformer models?",
            status="planning",
            plan=[
                "search_corpus",
                "extract_entities",
                "build_hypotheses",
                "synthesize",
                "challenge",
            ],
            tasks=[
                {"task_id": "task-000", "capability": "search_corpus", "status": "pending"},
                {"task_id": "task-001", "capability": "extract_entities", "status": "pending"},
                {"task_id": "task-002", "capability": "build_hypotheses", "status": "pending"},
                {"task_id": "task-003", "capability": "synthesize", "status": "pending"},
                {"task_id": "task-004", "capability": "challenge", "status": "pending"},
            ],
            started_at=time.time(),
            updated_at=time.time(),
        )
        self.investigations.append(inv)
        self.hypotheses = [
            HypothesisView(
                hypothesis_id="h-001",
                statement="MoE models achieve comparable quality to dense models at lower inference cost",
                confidence=0.65,
                status="proposed",
            ),
            HypothesisView(
                hypothesis_id="h-002",
                statement="Expert routing is the primary bottleneck for MoE training stability",
                confidence=0.45,
                status="proposed",
            ),
        ]
        self.selected_investigation = inv.id
        self._add_event("STORE", "INFO", "Demo investigation seeded — no checkpoints found yet")

    async def _poll_graph_summary(self) -> None:
        """Try to get graph/vector store stats if available."""
        try:
            self.graph_summary.last_updated = time.time()
        except Exception:
            pass

    # -- Helpers ------------------------------------------------------------

    def _add_event(self, source: str, level: str, message: str) -> None:
        self.events.append(EventEntry(
            timestamp=time.time(),
            level=level,
            source=source,
            message=message,
        ))
        # Keep last 500 events
        if len(self.events) > 500:
            self.events = self.events[-500:]

    async def _refresh_selected_details(self) -> None:
        """Refresh evidence/hypotheses for the selected investigation."""
        if not self.selected_investigation:
            return
        for inv in self.investigations:
            if inv.id == self.selected_investigation:
                # Populate from checkpoint if available
                try:
                    ckpt_dir = self.project_root / ".oracle" / "checkpoints"
                    if ckpt_dir.exists():
                        ckpt_file = ckpt_dir / f"{inv.id}.json"
                        if ckpt_file.exists():
                            data = json.loads(ckpt_file.read_text())
                            evts = data.get("evidence", [])
                            self.evidence = [
                                EvidenceView(
                                    evidence_id=e.get("evidence_id", ""),
                                    task_id=e.get("task_id", ""),
                                    content=e.get("content", "")[:200],
                                    source_id=e.get("source_id", ""),
                                    confidence=e.get("confidence", 0.5),
                                    collected_at=e.get("collected_at", time.time()),
                                )
                                for e in evts
                            ]
                            hyps = data.get("hypotheses", [])
                            self.hypotheses = [
                                HypothesisView(
                                    hypothesis_id=h.get("hypothesis_id", ""),
                                    statement=h.get("statement", ""),
                                    confidence=h.get("confidence", 0.5),
                                    status=h.get("status", "proposed"),
                                    supporting=len(h.get("supporting_evidence", [])),
                                    contradicting=len(h.get("contradicting_evidence", [])),
                                )
                                for h in hyps
                            ]
                            inv.evidence_count = len(self.evidence)
                            inv.hypotheses_count = len(self.hypotheses)
                            return
                except Exception:
                    pass
                break
