"""
Tests for ORACLE Worker Pool Manager.

Covers:
- WorkerRegistry CRUD and status transitions
- Abandoned task tracking
- Health detection / heartbeat timeouts
- PoolManager start/stop/drain (mocked subprocess)
"""
from __future__ import annotations

import time
import unittest
from unittest.mock import patch, MagicMock
from oracle.worker_pool.worker_registry import (
    WorkerRegistry,
    WorkerRecord,
    WorkerStatus,
    VALID_ROLES,
)


# =====================================================================
# WorkerRegistry tests
# =====================================================================

class TestWorkerRegistryRegister(unittest.TestCase):
    """Test worker registration."""

    def setUp(self):
        self.reg = WorkerRegistry(heartbeat_timeout=5.0)

    def test_register_parser(self):
        rec = self.reg.register(role="parser")
        self.assertEqual(rec.role, "parser")
        self.assertEqual(rec.capabilities, {"parsing"})
        self.assertEqual(rec.status, WorkerStatus.STARTING)
        self.assertIn("parsing", rec.capabilities)

    def test_register_embedder(self):
        rec = self.reg.register(role="embedder")
        self.assertEqual(rec.role, "embedder")
        self.assertEqual(rec.capabilities, {"embedding"})

    def test_register_extractor(self):
        rec = self.reg.register(role="extractor")
        self.assertEqual(rec.role, "extractor")
        self.assertEqual(rec.capabilities, {"extraction"})

    def test_register_graph_writer(self):
        rec = self.reg.register(role="graph-writer")
        self.assertEqual(rec.role, "graph-writer")
        self.assertEqual(rec.capabilities, set())

    def test_register_reasoning_worker(self):
        rec = self.reg.register(role="reasoning-worker")
        self.assertEqual(rec.role, "reasoning-worker")
        self.assertEqual(rec.capabilities, set())

    def test_register_invalid_role(self):
        with self.assertRaises(ValueError):
            self.reg.register(role="unknown-role")

    def test_register_with_custom_id(self):
        rec = self.reg.register(worker_id="my-worker", role="parser")
        self.assertEqual(rec.worker_id, "my-worker")

    def test_register_with_custom_capabilities(self):
        rec = self.reg.register(role="parser", capabilities={"parsing", "extraction"})
        self.assertEqual(rec.capabilities, {"parsing", "extraction"})

    def test_register_generates_worker_id(self):
        rec = self.reg.register(role="parser")
        self.assertTrue(rec.worker_id.startswith("worker-parser-"))

    def test_duplicate_register_preserves_started_at(self):
        import time
        rec1 = self.reg.register(worker_id="dup", role="parser")
        t1 = rec1.started_at
        time.sleep(0.01)
        rec2 = self.reg.register(worker_id="dup", role="extractor")
        self.assertEqual(rec2.started_at, t1)


class TestWorkerRegistryStatus(unittest.TestCase):
    """Test status transitions."""

    def setUp(self):
        self.reg = WorkerRegistry(heartbeat_timeout=5.0)
        self.reg.register(worker_id="w1", role="parser")

    def test_update_status(self):
        rec = self.reg.update_status("w1", WorkerStatus.RUNNING)
        self.assertEqual(rec.status, WorkerStatus.RUNNING)

    def test_update_status_not_found(self):
        rec = self.reg.update_status("nonexistent", WorkerStatus.RUNNING)
        self.assertIsNone(rec)

    def test_update_to_draining(self):
        self.reg.update_status("w1", WorkerStatus.RUNNING)
        rec = self.reg.update_status("w1", WorkerStatus.DRAINING)
        self.assertEqual(rec.status, WorkerStatus.DRAINING)

    def test_update_to_dead(self):
        self.reg.update_status("w1", WorkerStatus.RUNNING)
        rec = self.reg.update_status("w1", WorkerStatus.DEAD)
        self.assertEqual(rec.status, WorkerStatus.DEAD)
        self.assertIsNone(rec.current_task)


class TestWorkerRegistryHeartbeat(unittest.TestCase):
    """Test heartbeat tracking and dead worker detection."""

    def setUp(self):
        self.reg = WorkerRegistry(heartbeat_timeout=0.1)  # very short for testing
        self.reg.register(worker_id="w1", role="parser")

    def test_heartbeat(self):
        result = self.reg.heartbeat("w1")
        self.assertTrue(result)

    def test_heartbeat_unknown_worker(self):
        result = self.reg.heartbeat("unknown")
        self.assertFalse(result)

    def test_heartbeat_updates_timestamp(self):
        rec = self.reg.get("w1")
        t1 = rec.last_heartbeat
        time.sleep(0.02)
        self.reg.heartbeat("w1")
        rec2 = self.reg.get("w1")
        self.assertGreater(rec2.last_heartbeat, t1)

    def test_detect_dead_workers(self):
        # w1 registered with last_heartbeat = now; sleep past timeout
        time.sleep(0.15)
        dead = self.reg.mark_heartbeat_timeouts_as_dead()
        self.assertIn("w1", dead)
        rec = self.reg.get("w1")
        self.assertEqual(rec.status, WorkerStatus.DEAD)

    def test_alive_workers_not_detected_as_dead(self):
        time.sleep(0.05)
        self.reg.heartbeat("w1")  # keep alive
        time.sleep(0.05)
        dead = self.reg.mark_heartbeat_timeouts_as_dead()
        self.assertEqual(dead, [])


class TestWorkerRegistryListing(unittest.TestCase):
    """Test listing workers."""

    def setUp(self):
        self.reg = WorkerRegistry()
        self.reg.register(worker_id="p1", role="parser")
        self.reg.register(worker_id="p2", role="parser")
        self.reg.register(worker_id="e1", role="embedder")
        self.reg.update_status("p2", WorkerStatus.RUNNING)
        self.reg.update_status("p2", WorkerStatus.DEAD)

    def test_list_all(self):
        all_workers = self.reg.list_all()
        self.assertEqual(len(all_workers), 3)

    def test_list_by_role(self):
        parsers = self.reg.list_by_role("parser")
        self.assertEqual(len(parsers), 2)

    def test_list_alive(self):
        alive = self.reg.list_alive()
        self.assertEqual(len(alive), 2)  # p1 (starting), e1 (starting)

    def test_list_dead(self):
        dead = self.reg.list_dead()
        self.assertEqual(len(dead), 1)
        self.assertEqual(dead[0].worker_id, "p2")

    def test_count_by_role(self):
        self.assertEqual(self.reg.count_by_role("parser"), 2)
        self.assertEqual(self.reg.count_by_role("embedder"), 1)
        self.assertEqual(self.reg.count_by_role("extractor"), 0)


class TestAbandonedTasks(unittest.TestCase):
    """Test abandoned task tracking."""

    def setUp(self):
        self.reg = WorkerRegistry()
        self.reg.register(worker_id="w1", role="parser")

    def test_record_abandoned_task(self):
        self.reg.record_abandoned_task("w1", "task-123", "parsing")
        abandoned = self.reg.drain_abandoned_tasks()
        self.assertEqual(len(abandoned), 1)
        self.assertEqual(abandoned[0]["task_id"], "task-123")
        self.assertEqual(abandoned[0]["worker_id"], "w1")

    def test_drain_clears_tasks(self):
        self.reg.record_abandoned_task("w1", "task-123", "parsing")
        self.reg.drain_abandoned_tasks()
        second = self.reg.drain_abandoned_tasks()
        self.assertEqual(second, [])

    def test_multiple_abandoned_tasks(self):
        self.reg.record_abandoned_task("w1", "t1", "parsing")
        self.reg.record_abandoned_task("w1", "t2", "parsing")
        abandoned = self.reg.drain_abandoned_tasks()
        self.assertEqual(len(abandoned), 2)


class TestWorkerRegistrySnapshot(unittest.TestCase):
    """Test JSON snapshot."""

    def setUp(self):
        self.reg = WorkerRegistry()
        self.reg.register(worker_id="w1", role="parser")
        self.reg.register(worker_id="e1", role="embedder")
        self.reg.update_status("w1", WorkerStatus.RUNNING)
        self.reg.record_abandoned_task("w1", "t1", "parsing")

    def test_snapshot(self):
        snap = self.reg.snapshot()
        self.assertEqual(snap["total_workers"], 2)
        self.assertEqual(snap["alive"], 2)
        self.assertEqual(snap["dead"], 0)
        self.assertEqual(snap["abandoned_tasks"], 1)
        self.assertEqual(snap["abandoned"][0]["task_id"], "t1")

    def test_snapshot_is_json_serializable(self):
        import json
        snap = self.reg.snapshot()
        # This will raise if not serializable
        json.dumps(snap)


class TestWorkerRecordToDict(unittest.TestCase):
    """Test WorkerRecord.to_dict method."""

    def test_to_dict(self):
        rec = WorkerRecord(
            worker_id="w1",
            role="parser",
            capabilities={"parsing"},
            status=WorkerStatus.RUNNING,
            pid=12345,
            started_at=1000.0,
            last_heartbeat=1010.0,
            health_port=8080,
            current_task="task-1",
        )
        d = rec.to_dict()
        self.assertEqual(d["worker_id"], "w1")
        self.assertEqual(d["role"], "parser")
        self.assertEqual(d["capabilities"], ["parsing"])
        self.assertEqual(d["status"], "running")
        self.assertEqual(d["pid"], 12345)
        self.assertEqual(d["health_port"], 8080)
        self.assertEqual(d["current_task"], "task-1")
        self.assertIn("uptime_seconds", d)


# =====================================================================
# PoolManager tests (mocked)
# =====================================================================

class TestPoolManagerMocked(unittest.TestCase):
    """Test PoolManager with mocked subprocess calls."""

    def setUp(self):
        from oracle.worker_pool.pool_manager import PoolManager
        self.pm = PoolManager(
            project_root="/tmp",
            nats_url="nats://localhost:4222",
            base_health_port=28080,
        )

    @patch("oracle.worker_pool.pool_manager.subprocess.Popen")
    def test_start_worker(self, mock_popen):
        mock_proc = MagicMock()
        mock_proc.pid = 12345
        mock_popen.return_value = mock_proc

        rec = self.pm.start_worker(role="parser", worker_id="test-parser-1")

        self.assertEqual(rec.worker_id, "test-parser-1")
        self.assertEqual(rec.role, "parser")
        self.assertEqual(rec.pid, 12345)
        self.assertEqual(rec.health_port, 28080)
        self.assertIn("test-parser-1", self.pm._processes)

        mock_popen.assert_called_once()
        call_kwargs = mock_popen.call_args[1]
        self.assertEqual(call_kwargs["cwd"], "/tmp")

    @patch("oracle.worker_pool.pool_manager.subprocess.Popen")
    def test_start_worker_invalid_role(self, mock_popen):
        with self.assertRaises(ValueError):
            self.pm.start_worker(role="invalid")
        mock_popen.assert_not_called()

    @patch("oracle.worker_pool.pool_manager.subprocess.Popen")
    def test_start_multiple_workers_different_ports(self, mock_popen):
        mock_popen.return_value = MagicMock(pid=100)

        r1 = self.pm.start_worker(role="parser", worker_id="p1")
        r2 = self.pm.start_worker(role="embedder", worker_id="e1")

        self.assertNotEqual(r1.health_port, r2.health_port)

    @patch("oracle.worker_pool.pool_manager.subprocess.Popen")
    def test_start_worker_capabilities_match_role(self, mock_popen):
        mock_popen.return_value = MagicMock(pid=100)

        rec = self.pm.start_worker(role="extractor", worker_id="ex1")

        expected_cmd = mock_popen.call_args[0][0]
        self.assertIn("--capabilities", expected_cmd)
        caps_idx = expected_cmd.index("--capabilities")
        cap_val = expected_cmd[caps_idx + 1]
        self.assertIn("extraction", cap_val)

    def test_status_shows_all(self):
        snap = self.pm.status()
        self.assertIn("total_workers", snap)
        self.assertIn("workers", snap)
        self.assertIn("abandoned", snap)


class TestPoolManagerHealthMock(unittest.TestCase):
    """Test health checking logic."""

    def setUp(self):
        from oracle.worker_pool.pool_manager import PoolManager
        from oracle.worker_pool.worker_registry import WorkerRecord, WorkerStatus
        self.pm = PoolManager(project_root="/tmp", base_health_port=29080)
        rec = self.pm.registry.register(worker_id="w1", role="parser", health_port=29080)
        # Give the worker a PID so _check_alive is called with an int
        mock_record = WorkerRecord(
            worker_id="w1",
            role="parser",
            capabilities=rec.capabilities,
            status=WorkerStatus.RUNNING,
            pid=99999,
            started_at=rec.started_at,
            last_heartbeat=rec.last_heartbeat,
            health_port=29080,
            current_task=None,
        )
        self.pm.registry._workers["w1"] = mock_record

    @patch("oracle.worker_pool.pool_manager._probe_health")
    @patch("oracle.worker_pool.pool_manager._check_alive")
    def test_check_health_alive(self, mock_alive, mock_probe):
        mock_alive.return_value = True
        mock_probe.return_value = {"status": "ok", "uptime_seconds": 60}

        result = self.pm.check_health("w1")
        self.assertTrue(result["process_alive"])
        self.assertTrue(result["http_healthy"])


if __name__ == "__main__":
    unittest.main()
