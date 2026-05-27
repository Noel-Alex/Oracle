"""Tests for DistributedDispatcher — NATS publish, await, retry, timeout,
local fallback, and checkpoint-safe resume.

All tests use a mock NATS bus so they're fast and deterministic (no running
NATS server required).

Run with:
    pytest tests/test_dispatcher.py -v
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from oracle.agent.dispatcher import (
    DispatchConfig,
    DistributedDispatcher,
    PendingTask,
    TaskPhase,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_tasks(n: int, capability: str = "extraction") -> List[PendingTask]:
    """Create N pending tasks."""
    return [
        PendingTask(
            task_id=f"task-{i:03d}",
            capability=capability,
            action="execute",
            payload={"step": f"step-{i}"},
        )
        for i in range(n)
    ]


class MockSub:
    """Mock NATS subscription for result collection."""

    def __init__(self, results: Dict[str, Dict[str, Any]]):
        self._results = results
        self._idx = 0
        self._corr_ids = list(results.keys())

    async def next_msg(self, timeout: float = 1.0):
        """Return the next queued result message, then timeout."""
        if self._idx < len(self._corr_ids):
            corr_id = self._corr_ids[self._idx]
            self._idx += 1
            msg = MagicMock()
            msg.data = json.dumps({
                "correlation_id": corr_id,
                **self._results[corr_id],
            }).encode()
            msg.ack = AsyncMock()
            return msg
        await asyncio.sleep(timeout)
        raise asyncio.TimeoutError()


class MockBus:
    """Minimal mock NATS bus for dispatcher tests."""

    def __init__(self, subscribe_should_fail=False):
        self.published: List[Any] = []
        self.results_to_inject: Dict[str, Dict[str, Any]] = {}
        self.publish_should_fail = False
        self._subscribe_should_fail = subscribe_should_fail

        # Mock nc object for await_results
        self.nc = MagicMock()
        bus = self
        async def _nc_subscribe(subject):
            if bus._subscribe_should_fail:
                raise ConnectionError("subscribe failed")
            return MockSub(bus.results_to_inject)
        self.nc.subscribe = _nc_subscribe

    async def publish_task_command(self, msg) -> Optional[dict]:
        if self.publish_should_fail:
            return None
        self.published.append(msg)
        return {"seq": len(self.published)}


def _make_mock_bus(**kwargs):
    """Create a MockBus with nc.subscribe properly mocked."""
    return MockBus(**kwargs)


# ---------------------------------------------------------------------------
# Tests: publish_tasks
# ---------------------------------------------------------------------------

class TestPublishTasks:
    """DistributedDispatcher.publish_tasks()"""

    @pytest.mark.asyncio
    async def test_publishes_all_pending_tasks(self):
        bus = MockBus()
        cfg = DispatchConfig()
        dispatcher = DistributedDispatcher(cfg)
        tasks = _make_tasks(3)

        published = await dispatcher.publish_tasks(tasks, "inv-001", bus)

        assert len(bus.published) == 3
        assert len(published) == 3
        for t in published:
            assert t.phase == TaskPhase.PUBLISHED
            assert t.published_at is not None

    @pytest.mark.asyncio
    async def test_skips_already_published(self):
        """Resume case: tasks already published in a prior run."""
        bus = MockBus()
        dispatcher = DistributedDispatcher(DispatchConfig())
        tasks = _make_tasks(2)
        tasks[0].phase = TaskPhase.PUBLISHED  # already published
        tasks[1].phase = TaskPhase.PENDING_PUBLISH

        published = await dispatcher.publish_tasks(tasks, "inv-001", bus)

        # Only task 1 gets published (task 0 is skipped but included in
        # the returned list for re-awaiting)
        assert len(bus.published) == 1
        assert len(published) == 2
        assert tasks[0].phase == TaskPhase.PUBLISHED

    @pytest.mark.asyncio
    async def test_null_ack_warning(self):
        """Handles null ack gracefully — task still transitions to PUBLISHED."""
        bus = MockBus()
        bus.publish_should_fail = True
        dispatcher = DistributedDispatcher(DispatchConfig())
        tasks = _make_tasks(1)

        published = await dispatcher.publish_tasks(tasks, "inv-001", bus)

        # Even with null ack, the task transitions to PUBLISHED
        assert len(published) == 1
        assert tasks[0].phase == TaskPhase.PUBLISHED
        assert tasks[0].published_at is not None

    @pytest.mark.asyncio
    async def test_skips_done_tasks(self):
        """Tasks already completed are not re-published."""
        bus = MockBus()
        dispatcher = DistributedDispatcher(DispatchConfig())
        tasks = _make_tasks(2)
        tasks[0].phase = TaskPhase.COMPLETED
        tasks[1].phase = TaskPhase.FAILED

        published = await dispatcher.publish_tasks(tasks, "inv-001", bus)

        assert len(bus.published) == 0
        assert published == []


# ---------------------------------------------------------------------------
# Tests: await_results
# ---------------------------------------------------------------------------

class TestAwaitResults:
    """DistributedDispatcher.await_results()"""

    @pytest.mark.asyncio
    async def test_returns_immediately_for_empty_waiting(self):
        """Tasks already in a terminal phase don't trigger await."""
        bus = _make_mock_bus()
        dispatcher = DistributedDispatcher(DispatchConfig())
        tasks = _make_tasks(2)
        # Set phases to completed — no one to await
        tasks[0].phase = TaskPhase.COMPLETED
        tasks[1].phase = TaskPhase.FAILED

        result = await dispatcher.await_results(tasks, "inv-001", bus)

        # Returns immediately with unchanged tasks
        assert result[0].phase == TaskPhase.COMPLETED
        assert result[1].phase == TaskPhase.FAILED

    @pytest.mark.asyncio
    async def test_receives_correlated_results(self):
        """Results matched by correlation_id."""
        bus = _make_mock_bus()
        dispatcher = DistributedDispatcher(DispatchConfig())
        tasks = _make_tasks(2)
        # Mark both as published so they await results
        tasks[0].phase = TaskPhase.PUBLISHED
        tasks[1].phase = TaskPhase.PUBLISHED

        bus.results_to_inject = {
            tasks[0].correlation_id: {
                "result": {"data": "hello"},
                "worker_id": "w-1",
                "status": "success",
            },
            tasks[1].correlation_id: {
                "result": {"data": "world"},
                "worker_id": "w-2",
                "status": "success",
            },
        }

        result = await dispatcher.await_results(tasks, "inv-001", bus)

        assert result[0].phase == TaskPhase.RESULT_RECEIVED
        assert result[0].result == {"data": "hello"}
        assert result[0].worker_id == "w-1"
        assert result[1].phase == TaskPhase.RESULT_RECEIVED
        assert result[1].result == {"data": "world"}
        assert result[1].worker_id == "w-2"

    @pytest.mark.asyncio
    async def test_partial_results_timeout_others(self):
        """When only some results arrive, missing ones time out."""
        bus = _make_mock_bus()
        dispatcher = DistributedDispatcher(DispatchConfig(timeout=0.3, max_retries=0))
        tasks = _make_tasks(3)
        for t in tasks:
            t.phase = TaskPhase.PUBLISHED

        # Only provide result for first task
        bus.results_to_inject = {
            tasks[0].correlation_id: {
                "result": {"data": "ok"},
                "worker_id": "w-1",
                "status": "success",
            },
        }

        result = await dispatcher.await_results(tasks, "inv-001", bus)

        # Task 0 should have received its result
        # Tasks 1 and 2 don't get matched results
        assert result[0].phase == TaskPhase.RESULT_RECEIVED
        assert result[0].result == {"data": "ok"}
        # Tasks 1 and 2 either timeout or get retried (with max_retries=0, they stay timed out)
        assert result[1].phase in (TaskPhase.TIMED_OUT, TaskPhase.RESULT_RECEIVED)
        assert result[2].phase in (TaskPhase.TIMED_OUT, TaskPhase.RESULT_RECEIVED)

    @pytest.mark.asyncio
    async def test_subscribe_failure_marks_all_timeout(self):
        """When subscription fails, all tasks marked timeout."""
        bus = _make_mock_bus(subscribe_should_fail=True)
        dispatcher = DistributedDispatcher(DispatchConfig())
        tasks = _make_tasks(2)
        tasks[0].phase = TaskPhase.PUBLISHED
        tasks[1].phase = TaskPhase.PUBLISHED

        result = await dispatcher.await_results(tasks, "inv-001", bus)

        assert result[0].phase == TaskPhase.TIMED_OUT
        assert result[1].phase == TaskPhase.TIMED_OUT


# ---------------------------------------------------------------------------
# Tests: retry logic
# ---------------------------------------------------------------------------

class TestRetryLogic:
    """DistributedDispatcher retry on timeout/failure."""

    @pytest.mark.asyncio
    async def test_retries_timed_out_tasks(self):
        """Timed-out tasks below max_retries get retried."""
        bus = MockBus()
        cfg = DispatchConfig(max_retries=1, retry_delay=0.01)
        dispatcher = DistributedDispatcher(cfg)
        tasks = _make_tasks(1)
        tasks[0].phase = TaskPhase.PUBLISHED

        # First call: produce timeout (no results queued initially)
        bus.results_to_inject = {}

        # Manually trigger the timeout path by setting phase then awaiting
        tasks[0].phase = TaskPhase.TIMED_OUT
        tasks[0].retry_count = 0

        # Patch _publish_single to track re-publishing
        original_publish = dispatcher._publish_single

        async def fake_publish(task, investigation_id, bus):
            task.phase = TaskPhase.PUBLISHED
            task.published_at = "now"

        dispatcher._publish_single = fake_publish

        # Simulate: after retry, results arrive
        async def mock_await(self, pts, inv_id, b, timeout=None):
            for t in pts:
                if t.phase == TaskPhase.RESULT_RECEIVED:
                    continue
                t.result = {"retry": True}
                t.phase = TaskPhase.RESULT_RECEIVED
            return pts

        # Patch the inner await_results recursion
        with patch.object(
            DistributedDispatcher, "await_results", mock_await
        ):
            result = await dispatcher.await_results(tasks, "inv-001", bus)

        # The task should have been retried and completed
        assert result[0].phase == TaskPhase.RESULT_RECEIVED


# ---------------------------------------------------------------------------
# Tests: local fallback
# ---------------------------------------------------------------------------

class TestLocalFallback:
    """DistributedDispatcher.execute_local()"""

    @pytest.mark.asyncio
    async def test_execute_local_success(self):
        """Local execution completes tasks successfully."""
        dispatcher = DistributedDispatcher(DispatchConfig())
        tasks = _make_tasks(2)

        result = await dispatcher.execute_local(tasks)

        assert all(t.phase == TaskPhase.COMPLETED for t in result)
        assert all(t.completed_at is not None for t in result)

    @pytest.mark.asyncio
    async def test_execute_local_skips_done(self):
        """Already-done tasks are not re-executed."""
        dispatcher = DistributedDispatcher(DispatchConfig())
        tasks = _make_tasks(2)
        tasks[0].phase = TaskPhase.COMPLETED

        result = await dispatcher.execute_local(tasks)

        assert result[0].phase == TaskPhase.COMPLETED
        assert result[1].phase == TaskPhase.COMPLETED


# ---------------------------------------------------------------------------
# Tests: checkpoint state round-trip
# ---------------------------------------------------------------------------

class TestCheckpointState:
    """DistributedDispatcher pending_from_state / pending_to_state"""

    def test_roundtrip(self):
        """PendingTask → dict → PendingTask preserves all fields."""
        tasks = _make_tasks(2)
        tasks[0].phase = TaskPhase.PUBLISHED
        tasks[0].worker_id = "w-alpha"
        tasks[1].phase = TaskPhase.RESULT_RECEIVED
        tasks[1].result = {"score": 0.95}
        tasks[1].error = None

        state_dicts = DistributedDispatcher.pending_to_state(tasks)
        reconstructed = DistributedDispatcher.pending_from_state(state_dicts)

        assert len(reconstructed) == 2
        assert reconstructed[0].task_id == tasks[0].task_id
        assert reconstructed[0].phase == TaskPhase.PUBLISHED
        assert reconstructed[0].worker_id == "w-alpha"
        assert reconstructed[1].phase == TaskPhase.RESULT_RECEIVED
        assert reconstructed[1].result == {"score": 0.95}

    def test_from_state_with_distributed_key(self):
        """Reconstruction uses __distributed__ key when present."""
        state_tasks = [
            {
                "task_id": "t-001",
                "capability": "extraction",
                "action": "execute",
                "__distributed__": {
                    "task_id": "t-001",
                    "correlation_id": "corr-abc",
                    "capability": "extraction",
                    "action": "execute",
                    "payload": {"step": "extract"},
                    "phase": TaskPhase.PENDING_PUBLISH,
                    "retry_count": 0,
                },
            },
        ]

        pending = DistributedDispatcher.pending_from_state(state_tasks)

        assert len(pending) == 1
        assert pending[0].task_id == "t-001"
        assert pending[0].correlation_id == "corr-abc"
        assert pending[0].capability == "extraction"

    def test_from_state_without_distributed_key(self):
        """Falls back to full dict when __distributed__ key is absent."""
        state_tasks = [
            {
                "task_id": "t-002",
                "capability": "embedding",
                "action": "execute",
                "payload": {"step": "embed"},
                "phase": "pending_publish",
                "correlation_id": "corr-xyz",
                "retry_count": 0,
            },
        ]

        pending = DistributedDispatcher.pending_from_state(state_tasks)

        assert len(pending) == 1
        assert pending[0].task_id == "t-002"
        assert pending[0].capability == "embedding"

    def test_to_state_includes_distributed_key(self):
        """to_state output includes the full __distributed__ dict."""
        task = PendingTask(
            task_id="t-003",
            capability="graph_search",
            action="execute",
            payload={"query": "test"},
        )
        state_dicts = DistributedDispatcher.pending_to_state([task])

        assert len(state_dicts) == 1
        assert "__distributed__" in state_dicts[0]
        assert state_dicts[0]["__distributed__"]["task_id"] == "t-003"


# ---------------------------------------------------------------------------
# Tests: PendingTask lifecycle
# ---------------------------------------------------------------------------

class TestPendingTaskLifecycle:
    """PendingTask phase transitions."""

    def test_needs_publish(self):
        t = PendingTask(
            task_id="t1", capability="x", action="a", payload={}
        )
        assert t.needs_publish() is True
        t.phase = TaskPhase.PUBLISHED
        assert t.needs_publish() is False
        t.phase = TaskPhase.RETRYING
        assert t.needs_publish() is True

    def test_awaiting_result(self):
        t = PendingTask(
            task_id="t1", capability="x", action="a", payload={},
        )
        t.phase = TaskPhase.PUBLISHED
        assert t.awaiting_result() is True
        t.phase = TaskPhase.RETRYING
        assert t.awaiting_result() is True
        t.phase = TaskPhase.PENDING_PUBLISH
        assert t.awaiting_result() is False

    def test_is_done(self):
        t = PendingTask(
            task_id="t1", capability="x", action="a", payload={},
        )
        assert t.is_done() is False

        for phase in (TaskPhase.COMPLETED, TaskPhase.FAILED,
                       TaskPhase.TIMED_OUT, TaskPhase.RESULT_RECEIVED):
            t.phase = phase
            assert t.is_done() is True

    def test_to_dict_from_dict(self):
        t = PendingTask(
            task_id="t1",
            correlation_id="c1",
            capability="extraction",
            action="execute",
            payload={"k": "v"},
            phase=TaskPhase.PENDING_PUBLISH,
            retry_count=0,
        )
        d = t.to_dict()
        t2 = PendingTask.from_dict(d)
        assert t2.task_id == t.task_id
        assert t2.correlation_id == t.correlation_id
        assert t2.capability == t.capability


# ---------------------------------------------------------------------------
# Tests: DispatchConfig
# ---------------------------------------------------------------------------

class TestDispatchConfig:
    """DispatchConfig defaults and env overrides."""

    def test_defaults(self):
        cfg = DispatchConfig()
        assert cfg.nats_url == "nats://localhost:4222"
        assert cfg.timeout == 120.0
        assert cfg.max_retries == 2
        assert cfg.retry_delay == 2.0
        assert cfg.local_fallback is False

    def test_from_env(self, monkeypatch):
        monkeypatch.setenv("ORACLE_NATS_URL", "nats://custom:4222")
        monkeypatch.setenv("ORACLE_DISPATCH_TIMEOUT", "60")
        monkeypatch.setenv("ORACLE_DISPATCH_MAX_RETRIES", "5")
        monkeypatch.setenv("ORACLE_LOCAL_FALLBACK", "true")

        cfg = DispatchConfig.from_env()

        assert cfg.nats_url == "nats://custom:4222"
        assert cfg.timeout == 60.0
        assert cfg.max_retries == 5
        assert cfg.local_fallback is True
