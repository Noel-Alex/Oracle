"""Distributed task dispatch for ORACLE LangGraph agent nodes.

This module refactors the inline dispatcher/executor pattern so that
LangGraph nodes publish investigation subtasks to NATS-backed workers
and await correlated results, while preserving the ability to run tools
locally for debugging.

Key responsibilities:
- Publish investigation subtasks as NATS TaskCommandMessage via JetStream.
- Await correlated TaskResultMessage with configurable timeout.
- Handle worker failure: retry on timeout/failure with backoff.
- Store in-flight pending-task state in the checkpoint so that a resume
  after crash does not lose track of which tasks are still awaiting results.
- Fall back to local tool execution when NATS is unavailable or when
  ``local_fallback`` mode is enabled.

Protocol summary:
1. dispatcher_node creates TaskRecords, publishes each via
   DistributedDispatcher.publish_tasks().
2. Results arrive on oracle.results.<investigation_id>; they are matched
   to pending tasks via correlation_id.
3. executor_node calls await_results() to block until all published tasks
   complete or timeout.
4. On checkpoint resume, in_progress tasks are re-queried — the node
   re-subscribes to the results subject and waits for any that haven't
   yet produced a result.

Usage:
    from oracle.agent.dispatcher import DistributedDispatcher, DispatchConfig

    cfg = DispatchConfig()  # from env defaults
    dispatcher = DistributedDispatcher(cfg)

    # In dispatcher_node:
    await dispatcher.publish_tasks(task_records, investigation_id, bus)

    # In executor_node:
    results = await dispatcher.await_results(task_records, investigation_id, bus)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

DEFAULT_NATS_URL = "nats://localhost:4222"
DEFAULT_TIMEOUT = 120.0  # seconds to wait for a single task result
DEFAULT_MAX_RETRIES = 2
DEFAULT_RETRY_DELAY = 2.0  # base seconds, exponential backoff


@dataclass
class DispatchConfig:
    """Configuration for distributed dispatch."""

    nats_url: str = DEFAULT_NATS_URL
    timeout: float = DEFAULT_TIMEOUT
    max_retries: int = DEFAULT_MAX_RETRIES
    retry_delay: float = DEFAULT_RETRY_DELAY
    local_fallback: bool = False  # when True, use local tools instead of NATS

    @classmethod
    def from_env(cls) -> "DispatchConfig":
        return cls(
            nats_url=os.environ.get("ORACLE_NATS_URL", DEFAULT_NATS_URL),
            timeout=float(os.environ.get("ORACLE_DISPATCH_TIMEOUT", DEFAULT_TIMEOUT)),
            max_retries=int(os.environ.get("ORACLE_DISPATCH_MAX_RETRIES", DEFAULT_MAX_RETRIES)),
            retry_delay=float(os.environ.get("ORACLE_DISPATCH_RETRY_DELAY", DEFAULT_RETRY_DELAY)),
            local_fallback=os.environ.get("ORACLE_LOCAL_FALLBACK", "").lower() in ("1", "true", "yes"),
        )


# ---------------------------------------------------------------------------
# PendingTask — persisted in checkpoint for resume safety
# ---------------------------------------------------------------------------

class TaskPhase(str, Enum):
    """Phase of a dispatched task in the distributed flow."""
    PENDING_PUBLISH = "pending_publish"
    PUBLISHED = "published"        # NATS ack received, awaiting result
    RESULT_RECEIVED = "result_received"
    RETRYING = "retrying"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"


@dataclass
class PendingTask:
    """Tracks an in-flight distributed task so that checkpoint resume
    can re-subscribe to results instead of re-publishing blindly.

    Stored in InvestigationState.tasks[].__distributed__ or alongside
    task records.  All fields are JSON-serialisable for PostgreSQL
    checkpointing.
    """
    task_id: str
    capability: str
    action: str
    payload: Dict[str, Any]
    correlation_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    phase: str = TaskPhase.PENDING_PUBLISH
    worker_id: Optional[str] = None
    retry_count: int = 0
    error: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    published_at: Optional[str] = None
    completed_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PendingTask":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})

    def needs_publish(self) -> bool:
        return self.phase in (TaskPhase.PENDING_PUBLISH, TaskPhase.RETRYING,)

    def awaiting_result(self) -> bool:
        return self.phase in (TaskPhase.PUBLISHED, TaskPhase.RETRYING)

    def is_done(self) -> bool:
        return self.phase in (
            TaskPhase.COMPLETED, TaskPhase.FAILED, TaskPhase.TIMED_OUT,
            TaskPhase.RESULT_RECEIVED,
        )


# ---------------------------------------------------------------------------
# Local tool fallback executor
# ---------------------------------------------------------------------------

async def _execute_local(
    task_id: str,
    capability: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute a task locally via the tool registry.

    Maps capability names to tool names.  When a tool isn't wired,
    the demo executor from the registry produces mock results.
    """
    from oracle.tools.registry import get_registry, run_tool

    # Map capabilities to tool names
    capability_to_tool: Dict[str, str] = {
        "graph_search": "graph_search",
        "vector_search": "vector_search",
        "entity_lookup": "entity_lookup",
        "claim_trace": "claim_trace",
        "source_fetch": "source_fetch",
        "contradiction_check": "contradiction_check",
        "model_call": "model_call",
        "report_note": "report_note",
        # Legacy / broader capabilities
        "extraction": "entity_lookup",
        "embedding": "vector_search",
        "parsing": "source_fetch",
    }

    tool_name = capability_to_tool.get(capability, capability)
    try:
        result = await run_tool(tool_name, payload)
        return {
            "task_id": task_id,
            "status": "success",
            "result": result.model_dump() if hasattr(result, "model_dump") else result,
            "execution_mode": "local",
        }
    except Exception as exc:
        return {
            "task_id": task_id,
            "status": "failure",
            "error": str(exc),
            "execution_mode": "local",
        }


# ---------------------------------------------------------------------------
# DistributedDispatcher — core pub/sub + await + retry logic
# ---------------------------------------------------------------------------

class DistributedDispatcher:
    """Publish tasks to NATS, await correlated results, handle retry/timeout.

    Designed to be used from LangGraph node functions.  The bus is injected
    as a parameter (or created lazily) so that the dispatcher itself is
    easily testable with a mock bus.

    Checkpoint integration:
    - Before publishing, PendingTask objects are serialised into the
      state's ``tasks`` list.  On checkpoint resume, the node inspects
      each task's ``phase`` to decide whether to re-publish or just
      await the result.
    """

    def __init__(self, cfg: Optional[DispatchConfig] = None):
        self.cfg = cfg or DispatchConfig.from_env()

    # -- public API ----------------------------------------------------------

    async def publish_tasks(
        self,
        pending_tasks: List[PendingTask],
        investigation_id: str,
        bus: Any,
    ) -> List[PendingTask]:
        """Publish pending tasks to NATS JetStream.

        Tasks that already have phase=PUBLISHED are skipped (resume case).

        Returns the list of PendingTask objects (updated with correlation_id,
        published_at, and phase transitions).
        """
        published = []
        for task in pending_tasks:
            if task.is_done():
                continue
            if task.phase == TaskPhase.PUBLISHED:
                # Already published in a prior run, just re-await
                published.append(task)
                continue
            if task.needs_publish():
                await self._publish_single(task, investigation_id, bus)
                published.append(task)

        return published

    async def _publish_single(
        self,
        task: PendingTask,
        investigation_id: str,
        bus: Any,
    ) -> None:
        """Publish one task to NATS and update its PendingTask state.

        Constructs a TaskCommandMessage-like dict with the canonical
        protocol shape. A real production bus wrapper would instantiate
        the actual dataclass; this avoids importing oracle.ingestion
        (405-line eager __init__.py) just to publish a message.
        """
        msg = {
            "correlation_id": task.correlation_id,
            "investigation_id": investigation_id,
            "action": "task.create" if task.retry_count == 0 else "task.update",
            "capability": task.capability,
            "payload": task.payload,
            "task_id": task.task_id,
            "priority": 5,
            "timeout_seconds": int(self.cfg.timeout),
        }
        ack = await bus.publish_task_command(msg)
        task.phase = TaskPhase.PUBLISHED
        task.published_at = _now_iso()
        task.worker_id = None  # will be set when result arrives

        if ack is None:
            logger.warning("nats_publish_null_ack task_id=%s", task.task_id)
        else:
            logger.info("nats_task_published task_id=%s corr=%s", task.task_id, task.correlation_id)

    async def await_results(
        self,
        pending_tasks: List[PendingTask],
        investigation_id: str,
        bus: Any,
        timeout: Optional[float] = None,
    ) -> List[PendingTask]:
        """Wait for all pending tasks to produce results.

        Subscribes to oracle.results.<investigation_id>, matches incoming
        TaskResultMessage to pending tasks via correlation_id.

        Tasks that time out are marked TIMED_OUT and optionally retried.

        Returns the updated list of PendingTask objects.
        """
        deadline = time.monotonic() + (timeout or self.cfg.timeout)
        results: Dict[str, Dict[str, Any]] = {}  # correlation_id -> result

        # Collect all corr_ids we're waiting for
        waiting = {
            t.correlation_id for t in pending_tasks
            if t.awaiting_result() or t.needs_publish()
        }

        if not waiting:
            return pending_tasks

        # Subscribe to the results subject
        subject = f"oracle.results.{investigation_id}"
        try:
            sub = await bus.nc.subscribe(subject)
        except Exception as exc:
            logger.error("nats_subscribe_results_error subject=%s error=%s", subject, exc)
            # Fall back: mark all as timeout
            for task in pending_tasks:
                if not task.is_done():
                    task.phase = TaskPhase.TIMED_OUT
                    task.error = str(exc)
            return pending_tasks

        # Message pump
        async def _collector():
            while time.monotonic() < deadline:
                try:
                    msg = await asyncio.wait_for(
                        sub.next_msg(),
                        timeout=max(0.1, deadline - time.monotonic()),
                    )
                    data = json.loads(msg.data.decode())
                    corr_id = data.get("correlation_id")
                    if corr_id in waiting:
                        results[corr_id] = data
                        waiting.discard(corr_id)
                        task = next(
                            (t for t in pending_tasks if t.correlation_id == corr_id),
                            None,
                        )
                        if task:
                            task.phase = TaskPhase.RESULT_RECEIVED
                            task.result = data.get("result", {})
                            task.worker_id = data.get("worker_id")
                            task.completed_at = data.get("completed_at", _now_iso())
                            task.error = data.get("error")

                    # ACK the message
                    try:
                        await msg.ack()
                    except Exception:
                        pass

                    if not waiting:
                        break
                except asyncio.TimeoutError:
                    break
                except Exception:
                    logger.warning("result_collector_error", exc_info=True)
                    await asyncio.sleep(0.1)

        await _collector()

        # Handle remaining tasks (timed out or failed)
        for task in pending_tasks:
            if task.is_done():
                continue
            corr_result = results.get(task.correlation_id)
            if corr_result:
                task.phase = TaskPhase.RESULT_RECEIVED
                task.result = corr_result.get("result")
                task.completed_at = corr_result.get("completed_at", _now_iso())
            else:
                task.phase = TaskPhase.TIMED_OUT
                task.error = "timeout awaiting result"

        # Retry logic for timed-out/failed tasks
        retried = []
        for task in pending_tasks:
            if task.phase in (TaskPhase.TIMED_OUT, TaskPhase.FAILED):
                if task.retry_count < self.cfg.max_retries:
                    task.retry_count += 1
                    task.phase = TaskPhase.RETRYING
                    task.error = None
                    task.published_at = None
                    # Publish again
                    await self._publish_single(task, investigation_id, bus)
                    retried.append(task)
                    # Small backoff before re-awaiting
                    await asyncio.sleep(self.cfg.retry_delay * (2 ** (task.retry_count - 1)))

        if retried:
            # Re-await for retried tasks
            return await self.await_results(
                retried + [t for t in pending_tasks if t.is_done() and not t.needs_publish()],
                investigation_id,
                bus,
                timeout=max(10.0, deadline - time.monotonic()),
            )

        return pending_tasks

    # -- local-fallback path -------------------------------------------------

    async def execute_local(
        self,
        pending_tasks: List[PendingTask],
    ) -> List[PendingTask]:
        """Execute tasks locally via the tool registry instead of NATS.

        Used for debugging or when NATS is unavailable.
        """
        for task in pending_tasks:
            if task.is_done():
                continue
            task.phase = TaskPhase.PUBLISHED  # mark as started
            result = await _execute_local(
                task.task_id,
                task.capability,
                task.payload,
            )
            task.result = result.get("result", result)
            task.error = result.get("error")
            task.phase = (
                TaskPhase.COMPLETED if result["status"] == "success"
                else TaskPhase.FAILED
            )
            task.completed_at = _now_iso()
        return pending_tasks

    # -- checkpoint-safe resume ----------------------------------------------

    @staticmethod
    def pending_from_state(state_tasks: List[Dict[str, Any]]) -> List[PendingTask]:
        """Reconstruct PendingTask objects from the checkpointed state.

        LangGraph stores tasks as dicts in state["tasks"].  This method
        extracts the distributed dispatch metadata from the ``__distributed__``
        key (or uses the full dict if no such key exists).
        """
        pending = []
        for t in state_tasks:
            dist = t.get("__distributed__", t)
            p = PendingTask.from_dict(dist)
            pending.append(p)
        return pending

    @staticmethod
    def pending_to_state(pending: List[PendingTask]) -> List[Dict[str, Any]]:
        """Serialize PendingTask objects into state-compatible dicts."""
        out = []
        for p in pending:
            task_dict = p.to_dict()
            out.append({
                "task_id": p.task_id,
                "capability": p.capability,
                "action": p.action,
                "status": p.phase,
                "payload": p.payload,
                "correlation_id": p.correlation_id,
                "worker_id": p.worker_id,
                "result": p.result,
                "error": p.error,
                "retry_count": p.retry_count,
                "published_at": p.published_at,
                "completed_at": p.completed_at,
                "__distributed__": task_dict,
            })
        return out


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
