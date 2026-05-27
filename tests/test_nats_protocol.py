"""
Comprehensive tests for oracle.ingestion.nats_protocol.

Tests cover:
- Message serialization / deserialization (all message types)
- Message validation (valid, malformed, missing fields, wrong enums)
- TaskCommandMessage round-trip (create, update, complete, fail)
- TaskResultMessage round-trip
- AgentHeartbeatMessage round-trip
- InvestigationLifecycleMessage round-trip (start, pause, resume, complete)
- Correlation ID and investigation ID propagation
- DLQ subject derivation
- NatsConfig defaults and env override
- Subject format correctness
- Protocol constants (stream names, suffixes)
- Enum completeness
- validate_message edge cases

NOTE: No live NATS connection required — all tests are pure unit tests.
Integration tests (with testcontainers) are in test_nats_integration.py.
"""
from __future__ import annotations

import json
import os
import pytest
from datetime import datetime, timezone

# Import the protocol module directly (bypass ingestion __init__ which pulls in heavy deps)
import sys
sys.path.insert(0, "oracle/ingestion")
import nats_protocol as np  # type: ignore

# Re-export for test clarity
NatsConfig = np.NatsConfig
load_nats_config = np.load_nats_config
DEFAULT_NATS_URL = np.DEFAULT_NATS_URL
STREAM_DEFS = np.STREAM_DEFS
STREAM_INGESTION = np.STREAM_INGESTION
STREAM_EXTRACTION = np.STREAM_EXTRACTION
STREAM_EMBEDDING = np.STREAM_EMBEDDING
STREAM_GRAPH_WRITES = np.STREAM_GRAPH_WRITES
STREAM_INVESTIGATION = np.STREAM_INVESTIGATION
STREAM_RESULTS = np.STREAM_RESULTS
DLQ_SUFFIX = np.DLQ_SUFFIX
_dlq_def = np._dlq_def
TaskStatus = np.TaskStatus
TaskAction = np.TaskAction
InvestigationAction = np.InvestigationAction
MessageType = np.MessageType
TaskCommandMessage = np.TaskCommandMessage
TaskResultMessage = np.TaskResultMessage
AgentHeartbeatMessage = np.AgentHeartbeatMessage
InvestigationLifecycleMessage = np.InvestigationLifecycleMessage
TaskMessage = np.TaskMessage
ResultMessage = np.ResultMessage
AgentMessage = np.AgentMessage
validate_message = np.validate_message
_now_iso = np._now_iso
_new_id = np._new_id


# =====================================================================
# Config tests
# =====================================================================
class TestNatsConfig:
    def test_defaults(self):
        cfg = NatsConfig()
        assert cfg.url == DEFAULT_NATS_URL
        assert cfg.connect_timeout == 5.0
        assert cfg.reconnect_time_wait == 2.0
        assert cfg.max_reconnect_attempts == 10
        assert cfg.token is None
        assert cfg.credentials is None
        assert cfg.max_deliver == 5
        assert cfg.ack_wait == 30.0

    def test_custom_values(self):
        cfg = NatsConfig(
            url="nats://custom:4222",
            token="secret",
            max_deliver=3,
            ack_wait=15.0,
        )
        assert cfg.url == "nats://custom:4222"
        assert cfg.token == "secret"
        assert cfg.max_deliver == 3
        assert cfg.ack_wait == 15.0

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("ORACLE_NATS_URL", "nats://env:4222")
        monkeypatch.setenv("ORACLE_NATS_TOKEN", "env-token")
        monkeypatch.setenv("ORACLE_NATS_MAX_DELIVER", "7")
        cfg = load_nats_config(config_dir="/nonexistent")
        assert cfg.url == "nats://env:4222"
        assert cfg.token == "env-token"
        assert cfg.max_deliver == 7

    def test_yaml_config(self, tmp_path, monkeypatch):
        # Clear env so we test YAML only
        for key in ["ORACLE_NATS_URL", "ORACLE_NATS_TOKEN", "ORACLE_NATS_MAX_DELIVER"]:
            monkeypatch.delenv(key, raising=False)

        cfg_dir = tmp_path
        (cfg_dir / "nats.yaml").write_text("url: nats://yaml:4222\nmax_deliver: 3\n")
        cfg = load_nats_config(config_dir=str(cfg_dir))
        assert cfg.url == "nats://yaml:4222"
        assert cfg.max_deliver == 3


# =====================================================================
# Stream definition tests
# =====================================================================
class TestStreamDefs:
    def test_seven_streams(self):
        assert len(STREAM_DEFS) == 7

    def test_all_streams_have_required_keys(self):
        required = {"subjects", "retention", "storage", "max_msgs", "discard", "replicas"}
        for name, cfg in STREAM_DEFS.items():
            for key in required:
                assert key in cfg, f"{name} missing {key}"

    def test_dlq_derivation(self):
        for name in STREAM_DEFS:
            dlq = _dlq_def(name)
            assert dlq["retention"].name == "INTEREST"
            # DLQ subjects should end with .failed
            for subj in dlq["subjects"]:
                assert subj.endswith(".failed")

    def test_stream_names_are_constants(self):
        assert STREAM_INGESTION in STREAM_DEFS
        assert STREAM_EXTRACTION in STREAM_DEFS
        assert STREAM_EMBEDDING in STREAM_DEFS
        assert STREAM_GRAPH_WRITES in STREAM_DEFS
        assert STREAM_INVESTIGATION in STREAM_DEFS
        assert STREAM_RESULTS in STREAM_DEFS


# =====================================================================
# Enum tests
# =====================================================================
class TestEnums:
    def test_task_status_values(self):
        values = {s.value for s in TaskStatus}
        assert "pending" in values
        assert "running" in values
        assert "complete" in values
        assert "failed" in values
        assert "timeout" in values
        assert "cancelled" in values

    def test_task_action_values(self):
        values = {a.value for a in TaskAction}
        assert "task.create" in values
        assert "task.update" in values
        assert "task.complete" in values
        assert "task.fail" in values

    def test_investigation_action_values(self):
        values = {a.value for a in InvestigationAction}
        assert "investigation.start" in values
        assert "investigation.pause" in values
        assert "investigation.resume" in values
        assert "investigation.complete" in values

    def test_message_type_values(self):
        values = {m.value for m in MessageType}
        assert "finding" in values
        assert "challenge" in values
        assert "request" in values
        assert "status" in values
        assert "heartbeat" in values
        assert "error" in values


# =====================================================================
# TaskCommandMessage tests
# =====================================================================
class TestTaskCommandMessage:
    def _make(self, action=TaskAction.CREATE, capability="extraction"):
        return TaskCommandMessage(
            correlation_id="corr-001",
            investigation_id="inv-abc",
            action=action.value if hasattr(action, "value") else action,
            capability=capability,
            payload={"file": "/data/doc.pdf"},
            task_id="task-123",
            priority=8,
            timeout_seconds=7200,
            metadata={"batch_size": 32},
        )

    def test_create(self):
        msg = self._make()
        assert msg.correlation_id == "corr-001"
        assert msg.task_id == "task-123"
        assert msg.priority == 8
        assert msg.timeout_seconds == 7200
        assert msg.action == "task.create"

    def test_to_json_roundtrip(self):
        msg = self._make()
        raw = msg.to_json()
        restored = TaskCommandMessage.from_json(raw)
        assert restored.correlation_id == msg.correlation_id
        assert restored.investigation_id == msg.investigation_id
        assert restored.action == msg.action
        assert restored.capability == msg.capability
        assert restored.payload == msg.payload

    def test_subject_format(self):
        msg = self._make(capability="embedding")
        assert msg.subject() == "oracle.tasks.embedding"

    def test_dlq_subject(self):
        msg = self._make(capability="extraction")
        assert msg.dlq_subject() == "oracle.tasks.extraction.failed"

    def test_all_actions(self):
        for action in TaskAction:
            msg = self._make(action=action)
            assert msg.action == action.value

    def test_default_timestamp(self):
        msg = TaskCommandMessage(
            correlation_id="x",
            investigation_id="y",
            action="task.create",
            capability="test",
            payload={},
        )
        assert msg.created_at is not None
        # Should be valid ISO format
        datetime.fromisoformat(msg.created_at)

    def test_auto_task_id(self):
        msg1 = TaskCommandMessage(
            correlation_id="x", investigation_id="y",
            action="task.create", capability="t", payload={},
        )
        msg2 = TaskCommandMessage(
            correlation_id="x", investigation_id="y",
            action="task.create", capability="t", payload={},
        )
        assert msg1.task_id != msg2.task_id  # should be unique


# =====================================================================
# TaskResultMessage tests
# =====================================================================
class TestTaskResultMessage:
    def _make(self, status="success"):
        return TaskResultMessage(
            correlation_id="corr-001",
            investigation_id="inv-abc",
            task_id="task-123",
            status=status,
            result={"entities": 42},
            worker_id="worker-7",
            duration_ms=1523.5,
        )

    def test_success(self):
        msg = self._make()
        assert msg.status == "success"
        assert msg.result == {"entities": 42}
        assert msg.duration_ms == 1523.5

    def test_failure(self):
        msg = TaskResultMessage(
            correlation_id="corr-001",
            investigation_id="inv-abc",
            task_id="task-123",
            status="failure",
            error="GPU OOM",
        )
        assert msg.error == "GPU OOM"

    def test_to_json_roundtrip(self):
        msg = self._make()
        restored = TaskResultMessage.from_json(msg.to_json())
        assert restored.correlation_id == msg.correlation_id
        assert restored.status == msg.status
        assert restored.result == msg.result

    def test_subject_format(self):
        msg = self._make()
        assert msg.subject() == "oracle.results.inv-abc"

    def test_all_statuses(self):
        for status in TaskStatus:
            msg = TaskResultMessage(
                correlation_id="x",
                investigation_id="y",
                task_id="t1",
                status=status.value,
            )
            assert msg.status == status.value


# =====================================================================
# AgentHeartbeatMessage tests
# =====================================================================
class TestAgentHeartbeatMessage:
    def _make(self):
        return AgentHeartbeatMessage(
            agent_id="agent-1",
            investigation_id="inv-abc",
            worker_id="worker-7",
            state="busy",
            current_task="task-123",
            load_cpu_pct=78.5,
            load_gpu_vram_mb=4096.0,
            queue_depth=15,
            metadata={"gpu_temp": 72},
        )

    def test_heartbeat_fields(self):
        msg = self._make()
        assert msg.state == "busy"
        assert msg.current_task == "task-123"
        assert msg.load_cpu_pct == 78.5
        assert msg.queue_depth == 15

    def test_to_json_roundtrip(self):
        msg = self._make()
        restored = AgentHeartbeatMessage.from_json(msg.to_json())
        assert restored.agent_id == msg.agent_id
        assert restored.load_gpu_vram_mb == msg.load_gpu_vram_mb

    def test_subject_format(self):
        msg = self._make()
        assert msg.subject() == "oracle.agents.inv-abc.heartbeat"

    def test_all_states(self):
        for state in ["alive", "busy", "idle"]:
            msg = AgentHeartbeatMessage(
                agent_id="a", investigation_id="i", worker_id="w", state=state,
            )
            assert msg.state == state


# =====================================================================
# InvestigationLifecycleMessage tests
# =====================================================================
class TestInvestigationLifecycleMessage:
    def _make(self, action="investigation.start"):
        return InvestigationLifecycleMessage(
            investigation_id="inv-xyz",
            action=action,
            user_id="user-42",
            query="What caused the 2008 financial crisis?",
        )

    def test_start(self):
        msg = self._make("investigation.start")
        assert msg.action == "investigation.start"
        assert msg.query == "What caused the 2008 financial crisis?"

    def test_pause(self):
        msg = InvestigationLifecycleMessage(
            investigation_id="inv-xyz",
            action="investigation.pause",
            user_id="user-42",
            checkpoint_path="/tmp/checkpoint.json",
            paused_at=_now_iso(),
        )
        assert msg.action == "investigation.pause"
        assert msg.checkpoint_path == "/tmp/checkpoint.json"

    def test_resume(self):
        msg = InvestigationLifecycleMessage(
            investigation_id="inv-xyz",
            action="investigation.resume",
            user_id="user-42",
        )
        assert msg.action == "investigation.resume"

    def test_complete(self):
        msg = InvestigationLifecycleMessage(
            investigation_id="inv-xyz",
            action="investigation.complete",
            user_id="user-42",
            metadata={"report_path": "/reports/r1.md"},
        )
        assert msg.action == "investigation.complete"
        assert msg.metadata["report_path"] == "/reports/r1.md"

    def test_to_json_roundtrip(self):
        msg = self._make("investigation.start")
        restored = InvestigationLifecycleMessage.from_json(msg.to_json())
        assert restored.investigation_id == msg.investigation_id
        assert restored.action == msg.action

    def test_subject_format(self):
        msg = self._make("investigation.pause")
        assert msg.subject() == "oracle.investigation.inv-xyz.pause"

    def test_all_actions(self):
        for action in InvestigationAction:
            msg = self._make(action.value)
            assert msg.subject() is not None


# =====================================================================
# Legacy compatibility tests
# =====================================================================
class TestLegacyMessages:
    def test_task_message_to_json_roundtrip(self):
        msg = TaskMessage(
            task_id="t1",
            task_type="extraction",
            investigation_id="inv-1",
            payload={"text": "hello"},
        )
        restored = TaskMessage.from_json(msg.to_json())
        assert restored.task_id == msg.task_id

    def test_task_message_to_command(self):
        msg = TaskMessage(
            task_id="t1",
            task_type="extraction",
            investigation_id="inv-1",
            payload={"text": "hello"},
            priority=7,
        )
        cmd = msg.to_command()
        assert cmd.correlation_id == "t1"
        assert cmd.capability == "extraction"
        assert cmd.investigation_id == "inv-1"
        assert cmd.action == "task.create"

    def test_result_message_roundtrip(self):
        msg = ResultMessage(
            task_id="t1",
            investigation_id="inv-1",
            status="success",
            result={"ok": True},
            worker_id="w1",
        )
        restored = ResultMessage.from_json(msg.to_json())
        assert restored.task_id == msg.task_id

    def test_result_to_task_result(self):
        msg = ResultMessage(
            task_id="t1", investigation_id="inv-1", status="success",
        )
        tr = msg.to_task_result(correlation_id="corr-x")
        assert tr.correlation_id == "corr-x"
        assert tr.task_id == "t1"

    def test_agent_message(self):
        msg = AgentMessage(
            agent_id="a1",
            investigation_id="inv-1",
            message_type="finding",
            content="Key entity found",
        )
        restored = AgentMessage.from_json(msg.to_json())
        assert restored.content == "Key entity found"
        assert msg.subject() == "oracle.agents.inv-1.finding"


# =====================================================================
# Validation tests
# =====================================================================
class TestValidateMessage:
    def test_valid_task_command(self):
        msg = TaskCommandMessage(
            correlation_id="c1",
            investigation_id="inv-1",
            action="task.create",
            capability="extraction",
            payload={"x": 1},
        )
        assert validate_message(msg.to_json(), "TaskCommandMessage") is None

    def test_valid_task_result(self):
        msg = TaskResultMessage(
            correlation_id="c1", investigation_id="inv-1",
            task_id="t1", status="success",
        )
        assert validate_message(msg.to_json(), "TaskResultMessage") is None

    def test_valid_heartbeat(self):
        msg = AgentHeartbeatMessage(
            agent_id="a1", investigation_id="inv-1", worker_id="w1",
        )
        assert validate_message(msg.to_json(), "AgentHeartbeatMessage") is None

    def test_valid_investigation_lifecycle(self):
        msg = InvestigationLifecycleMessage(
            investigation_id="inv-1",
            action="investigation.start",
            user_id="u1",
        )
        assert validate_message(msg.to_json(), "InvestigationLifecycleMessage") is None

    def test_invalid_json(self):
        assert "invalid_json" in validate_message(b"not json", "TaskCommandMessage")

    def test_missing_required_keys_task_command(self):
        bad = json.dumps({"correlation_id": "c1"}).encode()
        err = validate_message(bad, "TaskCommandMessage")
        assert err is not None
        assert "missing_required_keys" in err

    def test_missing_required_keys_task_result(self):
        bad = json.dumps({"correlation_id": "c1"}).encode()
        err = validate_message(bad, "TaskResultMessage")
        assert err is not None
        assert "missing_required_keys" in err

    def test_invalid_task_action(self):
        bad = json.dumps({
            "correlation_id": "c1",
            "investigation_id": "inv-1",
            "action": "task.explode",
            "capability": "x",
            "payload": {},
        }).encode()
        err = validate_message(bad, "TaskCommandMessage")
        assert err is not None
        assert "invalid_action" in err

    def test_invalid_task_status(self):
        bad = json.dumps({
            "correlation_id": "c1",
            "investigation_id": "inv-1",
            "task_id": "t1",
            "status": "maybe_success",
        }).encode()
        err = validate_message(bad, "TaskResultMessage")
        assert err is not None
        assert "invalid_status" in err

    def test_invalid_investigation_action(self):
        bad = json.dumps({
            "investigation_id": "inv-1",
            "action": "investigation.destroy",
            "user_id": "u1",
        }).encode()
        err = validate_message(bad, "InvestigationLifecycleMessage")
        assert err is not None
        assert "invalid_action" in err

    def test_missing_agent_heartbeat_keys(self):
        bad = json.dumps({"agent_id": "a1"}).encode()
        err = validate_message(bad, "AgentHeartbeatMessage")
        assert err is not None
        assert "missing_required_keys" in err

    def test_empty_bytes(self):
        assert "invalid_json" in validate_message(b"", "TaskCommandMessage")

    def test_null_bytes(self):
        assert "invalid_json" in validate_message(b"\x00\x00", "TaskCommandMessage")


# =====================================================================
# Correlation ID and investigation ID tests
# =====================================================================
class TestCorrelationAndInvestigationIDs:
    def test_correlation_id_propagation(self):
        """Correlation ID links task command to result."""
        cmd = TaskCommandMessage(
            correlation_id="my-corr-id",
            investigation_id="inv-1",
            action="task.create",
            capability="embedding",
            payload={},
        )
        result = TaskResultMessage(
            correlation_id=cmd.correlation_id,
            investigation_id=cmd.investigation_id,
            task_id=cmd.task_id,
            status="success",
        )
        assert result.correlation_id == cmd.correlation_id
        assert result.investigation_id == cmd.investigation_id

    def test_investigation_scope(self):
        """All messages for one investigation share the ID."""
        inv_id = "inv-session-123"

        cmd = TaskCommandMessage(
            correlation_id="c1", investigation_id=inv_id,
            action="task.create", capability="extraction", payload={},
        )
        hb = AgentHeartbeatMessage(
            agent_id="a1", investigation_id=inv_id, worker_id="w1",
        )
        inv = InvestigationLifecycleMessage(
            investigation_id=inv_id, action="investigation.start", user_id="u1",
        )
        result = TaskResultMessage(
            correlation_id="c1", investigation_id=inv_id,
            task_id="t1", status="success",
        )

        assert {cmd.investigation_id, hb.investigation_id,
                inv.investigation_id, result.investigation_id} == {inv_id}


# =====================================================================
# Helper tests
# =====================================================================
class TestHelpers:
    def test_now_iso(self):
        ts = _now_iso()
        assert isinstance(ts, str)
        datetime.fromisoformat(ts)

    def test_new_id_uniqueness(self):
        ids = {_new_id() for _ in range(100)}
        assert len(ids) == 100

    def test_new_id_length(self):
        # _new_id returns uuid4 hex[:16] = 16 chars
        assert len(_new_id()) == 16
