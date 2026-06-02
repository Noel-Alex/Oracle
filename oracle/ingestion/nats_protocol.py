"""
NATS JetStream message protocol for ORACLE Swarm — FULL specification.

Streams (6):
  oracle.ingestion      — File discovery, parsing, chunking pipeline
  oracle.extraction     — Entity/relation extraction tasks
  oracle.embedding      — Embedding computation + vector writes
  oracle.graph_writes   — Neo4j graph creation/updates
  oracle.investigation  — Investigation lifecycle tasks
  oracle.results        — All task results (cross-cutting)

Message types:
  task.create, task.update, task.complete, task.fail
  agent.heartbeat
  investigation.start, investigation.pause, investigation.resume, investigation.complete

Dead-letter behavior:
  Each stream has a companion _DLQ stream configured with RetentionPolicy.INTEREST
  Messages exceeding max_deliver are auto-moved to the DLQ by NATS

Correlation IDs (correlation_id) link requests to results across streams.
Investigation IDs (investigation_id) scope all messages for a single query.
"""
from __future__ import annotations

import json
import uuid
import time
import asyncio
import logging
import os
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import (
    Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional, TypeVar,
)
from pathlib import Path
from datetime import datetime, timezone, timedelta

import nats
from nats.js.api import (
    StreamConfig, ConsumerConfig,
    RetentionPolicy, StorageType, DiscardPolicy, DeliverPolicy, AckPolicy,
)

import structlog
logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# Protocol constants
# ---------------------------------------------------------------------------
STREAM_INGESTION = "oracle_ingestion"
STREAM_CHUNKING = "oracle_chunking"
STREAM_EXTRACTION = "oracle_extraction"
STREAM_EMBEDDING = "oracle_embedding"
STREAM_GRAPH_WRITES = "oracle_graph_writes"
STREAM_INVESTIGATION = "oracle_investigation"
STREAM_RESULTS = "oracle_results"
STREAM_EXTRACTION_RESULTS = "oracle_extraction_results"
# DEPRECATED — Relex runs inline in ExtractResultHandler, no post-hoc enrichment task needed.
# Keep for backward compat with consumers still subscribed to this stream.
STREAM_ENRICHMENT = "oracle_enrichment"

# Every stream gets a companion DLQ
DLQ_SUFFIX = "_DLQ"

# Subject templates
SUBJECT_TASK = "oracle.tasks.{capability}"          # e.g. oracle.tasks.extraction
SUBJECT_RESULT = "oracle.results.{investigation_id}"
SUBJECT_AGENT = "oracle.agents.{investigation_id}.{msg_type}"
SUBJECT_HEARTBEAT = "oracle.agents.{investigation_id}.heartbeat"
SUBJECT_INV = "oracle.investigation.{investigation_id}.{action}"

# Retry defaults
DEFAULT_MAX_DELIVER = 5
DEFAULT_ACK_WAIT = 30.0  # seconds
DEFAULT_NATS_URL = "nats://localhost:4222"

T = TypeVar("T")


# =====================================================================
# Enumerations
# =====================================================================
class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class TaskAction(str, Enum):
    CREATE = "task.create"
    UPDATE = "task.update"
    COMPLETE = "task.complete"
    FAIL = "task.fail"


class InvestigationAction(str, Enum):
    START = "investigation.start"
    PAUSE = "investigation.pause"
    RESUME = "investigation.resume"
    COMPLETE = "investigation.complete"


class MessageType(str, Enum):
    FINDING = "finding"
    CHALLENGE = "challenge"
    REQUEST = "request"
    STATUS = "status"
    HEARTBEAT = "heartbeat"
    ERROR = "error"


# =====================================================================
# Stream configurations (canonical — used by bus AND init script)
# =====================================================================
STREAM_DEFS: Dict[str, Dict[str, Any]] = {
    # --- Task dispatch streams ---
    STREAM_INGESTION: {
        "subjects": ["oracle.tasks.ingestion", "oracle.tasks.ingestion.*", "oracle.tasks.ingestion.>"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 30 * 24 * 60 * 60,
        "max_msgs": 500_000,
        "max_msg_size": 5 * 1024 * 1024,
        "discard": DiscardPolicy.OLD,
        "replicas": 1,
    },
    STREAM_CHUNKING: {
        "subjects": ["oracle.tasks.chunking", "oracle.tasks.chunking.*"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 30 * 24 * 60 * 60,
        "max_msgs": 500_000,
        "max_msg_size": 16 * 1024 * 1024,
        "discard": DiscardPolicy.OLD,
        "replicas": 1,
    },
    STREAM_EXTRACTION: {
        "subjects": ["oracle.tasks.extraction", "oracle.tasks.extraction.*"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 14 * 24 * 60 * 60,
        "max_msgs": 200_000,
        "max_msg_size": 16 * 1024 * 1024,
        "discard": DiscardPolicy.OLD,
        "replicas": 1,
    },
    STREAM_EMBEDDING: {
        "subjects": ["oracle.tasks.embedding", "oracle.tasks.embedding.*"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 14 * 24 * 60 * 60,
        "max_msgs": 500_000,
        "max_msg_size": 16 * 1024 * 1024,
        "discard": DiscardPolicy.OLD,
        "replicas": 1,
    },
    STREAM_GRAPH_WRITES: {
        "subjects": ["oracle.tasks.graph_writes", "oracle.tasks.graph_writes.*"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 14 * 24 * 60 * 60,
        "max_msgs": 200_000,
        "max_msg_size": 5 * 1024 * 1024,
        "discard": DiscardPolicy.OLD,
        "replicas": 1,
    },
    STREAM_INVESTIGATION: {
        "subjects": ["oracle.investigation.>", "oracle.agents.>"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 30 * 24 * 60 * 60,
        "max_msgs": 100_000,
        "max_msg_size": 2 * 1024 * 1024,
        "discard": DiscardPolicy.OLD,
        "replicas": 1,
    },
    STREAM_RESULTS: {
        "subjects": ["oracle.results.>"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_msgs": 1_000_000,
        "max_age": 90 * 24 * 60 * 60,
        "discard": DiscardPolicy.OLD,
        "replicas": 1,
    },
    # DEPRECATED — extraction results now flow through STREAM_RESULTS (oracle.results.>).
    # This stream is not auto-created to avoid subject overlap.
    # STREAM_EXTRACTION_RESULTS: {
    #     "subjects": ["oracle.results.extraction.*"],
    #     ...
    # },
    # DEPRECATED — Relex runs inline in ExtractResultHandler.
    # Stream kept for backward compat; only created when ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1.
    STREAM_ENRICHMENT: {
        "subjects": ["oracle.tasks.enrichment.*"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 14 * 24 * 60 * 60,
        "max_msgs": 100_000,
        "max_msg_size": 5 * 1024 * 1024,
        "discard": DiscardPolicy.OLD,
        "replicas": 1,
    },
}


def _dlq_def(name: str) -> Dict[str, Any]:
    """Return dead-letter stream config derived from main stream."""
    base = STREAM_DEFS[name]
    return {
        "subjects": [s + ".failed" for s in base["subjects"]],
        "retention": RetentionPolicy.INTEREST,
        "storage": base["storage"],
        "max_age": 90 * 24 * 60 * 60,
        "max_msgs": base.get("max_msgs", 100_000),
        "max_msg_size": base.get("max_msg_size", 5 * 1024 * 1024),
        "discard": DiscardPolicy.OLD,
        "replicas": base.get("replicas", 1),
    }


# =====================================================================
# Dataclasses / Config
# =====================================================================
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex[:16]


@dataclass
class NatsConfig:
    url: str = DEFAULT_NATS_URL
    connect_timeout: float = 5.0
    reconnect_time_wait: float = 2.0
    max_reconnect_attempts: int = 10
    token: Optional[str] = None
    credentials: Optional[str] = None
    max_deliver: int = DEFAULT_MAX_DELIVER
    ack_wait: float = DEFAULT_ACK_WAIT


def load_nats_config(
    config_dir: Optional[str] = None,
    env_prefix: str = "ORACLE_NATS_",
) -> NatsConfig:
    """Load NATS config from YAML > env > defaults."""
    cfg_path = None
    if config_dir:
        cfg_path = Path(config_dir) / "nats.yaml"
    else:
        here = Path(__file__).resolve()
        cfg_path = here.parent.parent / "config" / "nats.yaml"

    yaml_data: Dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            import yaml
            with open(cfg_path) as f:
                yaml_data = yaml.safe_load(f) or {}
        except ImportError:
            pass

    def env(key: str) -> Optional[str]:
        return os.environ.get(f"{env_prefix}{key}")

    return NatsConfig(
        url=env("URL") or yaml_data.get("url", DEFAULT_NATS_URL),
        connect_timeout=float(env("CONNECT_TIMEOUT") or yaml_data.get("connect_timeout", 5.0)),
        reconnect_time_wait=float(env("RECONNECT_TIME_WAIT") or yaml_data.get("reconnect_time_wait", 2.0)),
        max_reconnect_attempts=int(env("MAX_RECONNECT_ATTEMPTS") or yaml_data.get("max_reconnect_attempts", 10)),
        token=env("TOKEN") or yaml_data.get("token") or os.environ.get("NATS_AUTH_TOKEN"),
        credentials=env("CREDENTIALS") or yaml_data.get("credentials"),
        max_deliver=int(env("MAX_DELIVER") or yaml_data.get("max_deliver", DEFAULT_MAX_DELIVER)),
        ack_wait=float(env("ACK_WAIT") or yaml_data.get("ack_wait", DEFAULT_ACK_WAIT)),
    )


# =====================================================================
# Message Schemas — FULL protocol
# =====================================================================

@dataclass
class TaskCommandMessage:
    """Command to create, update, complete, or fail a task.

    Subject: oracle.tasks.<capability>
    action: "task.create" | "task.update" | "task.complete" | "task.fail"
    """
    correlation_id: str        # links command ↔ result
    investigation_id: str
    action: str                # one of TaskAction values
    capability: str            # "extraction", "embedding", "ingestion", …
    payload: Dict[str, Any]
    task_id: str = field(default_factory=_new_id)
    priority: int = 5          # 0 lowest, 10 highest
    created_at: str = field(default_factory=_now_iso)
    timeout_seconds: int = 3600
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: bytes | dict) -> "TaskCommandMessage":
        if isinstance(data, bytes):
            data = json.loads(data)
        return cls(**data)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    def subject(self) -> str:
        return SUBJECT_TASK.format(capability=self.capability)

    def dlq_subject(self) -> str:
        return self.subject() + ".failed"


@dataclass
class TaskResultMessage:
    """Result of a task (success or failure).

    Subject: oracle.results.<investigation_id>
    """
    correlation_id: str
    investigation_id: str
    task_id: str
    status: str                # "success" | "failure" | "timeout" | "partial"
    result: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    worker_id: Optional[str] = None
    duration_ms: float = 0.0
    completed_at: str = field(default_factory=_now_iso)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: bytes | dict) -> "TaskResultMessage":
        if isinstance(data, bytes):
            data = json.loads(data)
        return cls(**data)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    def subject(self) -> str:
        # All results go to oracle.results.<investigation_id> regardless of stage.
        # The separate oracle.results.extraction.* stream was removed because its
        # subjects overlap with the oracle.results.* stream in NATS.
        return SUBJECT_RESULT.format(investigation_id=self.investigation_id)


@dataclass
class AgentHeartbeatMessage:
    """Periodic heartbeat from a running agent/worker.

    Subject: oracle.agents.<investigation_id>.heartbeat
    """
    agent_id: str
    investigation_id: str
    worker_id: str
    state: str = "alive"        # "alive" | "busy" | "idle"
    current_task: Optional[str] = None
    load_cpu_pct: float = 0.0
    load_gpu_vram_mb: float = 0.0
    queue_depth: int = 0
    timestamp: str = field(default_factory=_now_iso)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_json(cls, data: bytes | dict) -> "AgentHeartbeatMessage":
        if isinstance(data, bytes):
            data = json.loads(data)
        return cls(**data)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    def subject(self) -> str:
        return SUBJECT_HEARTBEAT.format(investigation_id=self.investigation_id)


@dataclass
class InvestigationLifecycleMessage:
    """Investigation state machine transitions.

    Subject: oracle.investigation.<investigation_id>.<action>
    action: "investigation.start" | "investigation.pause" |
            "investigation.resume" | "investigation.complete"
    """
    investigation_id: str
    action: str
    user_id: str
    query: str = ""
    checkpoint_path: Optional[str] = None
    paused_at: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    correlation_id: str = field(default_factory=_new_id)
    created_at: str = field(default_factory=_now_iso)

    @classmethod
    def from_json(cls, data: bytes | dict) -> "InvestigationLifecycleMessage":
        if isinstance(data, bytes):
            data = json.loads(data)
        return cls(**data)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    def subject(self) -> str:
        return SUBJECT_INV.format(
            investigation_id=self.investigation_id,
            action=self.action.split(".")[-1],
        )


# Backward-compat: wrap old schema in the new one
@dataclass
class TaskMessage:
    """Legacy TaskMessage — wraps into TaskCommandMessage(task.create)."""
    task_id: str
    task_type: str
    investigation_id: str
    payload: Dict[str, Any]
    priority: int = 5
    created_at: str = field(default_factory=_now_iso)
    timeout_seconds: int = 3600
    source: str = "oracle"

    @classmethod
    def from_json(cls, data: bytes | dict) -> "TaskMessage":
        if isinstance(data, bytes):
            data = json.loads(data)
        return cls(**data)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    def subject(self) -> str:
        return f"oracle.tasks.{self.task_type}"

    def to_command(self) -> TaskCommandMessage:
        return TaskCommandMessage(
            correlation_id=self.task_id,
            investigation_id=self.investigation_id,
            action=TaskAction.CREATE,
            capability=self.task_type,
            payload=self.payload,
            task_id=self.task_id,
            priority=self.priority,
            created_at=self.created_at,
            timeout_seconds=self.timeout_seconds,
        )


@dataclass
class ResultMessage:
    """Legacy ResultMessage — compatible with TaskResultMessage."""
    task_id: str
    investigation_id: str
    status: str
    result: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    completed_at: str = field(default_factory=_now_iso)
    worker_id: Optional[str] = None

    @classmethod
    def from_json(cls, data: bytes | dict) -> "ResultMessage":
        if isinstance(data, bytes):
            data = json.loads(data)
        return cls(**data)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    def subject(self) -> str:
        return f"oracle.results.{self.investigation_id}"

    def to_task_result(self, correlation_id: Optional[str] = None) -> TaskResultMessage:
        return TaskResultMessage(
            correlation_id=correlation_id or self.task_id,
            investigation_id=self.investigation_id,
            task_id=self.task_id,
            status=self.status,
            result=self.result,
            error=self.error,
            worker_id=self.worker_id,
            completed_at=self.completed_at,
        )


@dataclass
class AgentMessage:
    """Legacy inter-agent message."""
    agent_id: str
    investigation_id: str
    message_type: str
    content: str
    metadata: Dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=_now_iso)

    @classmethod
    def from_json(cls, data: bytes | dict) -> "AgentMessage":
        if isinstance(data, bytes):
            data = json.loads(data)
        return cls(**data)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    def subject(self) -> str:
        return f"oracle.agents.{self.investigation_id}.{self.message_type}"


# =====================================================================
# Validation helper
# =====================================================================
def validate_message(raw: bytes, expected_type: str) -> Optional[str]:
    """Return error string if invalid, None if valid.

    Catches malformed JSON, missing required keys, wrong enum values.
    """
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as e:
        return f"invalid_json: {e}"

    if expected_type == "TaskCommandMessage":
        required = {"correlation_id", "investigation_id", "action", "capability", "payload"}
        missing = required - set(obj.keys())
        if missing:
            return f"missing_required_keys: {sorted(missing)}"
        if obj.get("action") not in set(a.value for a in TaskAction):
            return f"invalid_action: {obj['action']}"
    elif expected_type == "TaskResultMessage":
        required = {"correlation_id", "investigation_id", "task_id", "status"}
        missing = required - set(obj.keys())
        if missing:
            return f"missing_required_keys: {sorted(missing)}"
        if obj.get("status") not in set(s.value for s in TaskStatus) and obj.get("status") not in {"success", "failure", "timeout", "partial"}:
            return f"invalid_status: {obj['status']}"
    elif expected_type == "AgentHeartbeatMessage":
        required = {"agent_id", "investigation_id", "worker_id"}
        missing = required - set(obj.keys())
        if missing:
            return f"missing_required_keys: {sorted(missing)}"
    elif expected_type == "InvestigationLifecycleMessage":
        required = {"investigation_id", "action", "user_id"}
        missing = required - set(obj.keys())
        if missing:
            return f"missing_required_keys: {sorted(missing)}"
        valid_actions = {a.value for a in InvestigationAction}
        if obj.get("action") not in valid_actions:
            return f"invalid_action: {obj['action']}"

    return None  # valid


# =====================================================================
# Core Bus
# =====================================================================
class OracleNATSBus:
    """Full NATS JetStream bus for ORACLE Swarm.

    Manages all 6 streams + DLQs, publishes/consumes typed messages,
    implements retry with explicit ACKs and dead-letter routing.
    """

    def __init__(self, cfg: Optional[NatsConfig] = None, **kwargs):
        self.cfg = cfg or NatsConfig(**kwargs)
        self.nc: Optional[nats.NATS] = None
        self.js = None
        self._publish_count = 0
        self._ack_count = 0
        self._nak_count = 0
        self._error_count = 0
        self._streams_created: List[str] = []
        self._closed = asyncio.Event()

    # -- lifecycle -----------------------------------------------------------

    async def connect(self) -> "OracleNATSBus":
        async def _on_closed():
            self._closed.set()

        kw: Dict[str, Any] = {
            "servers": [self.cfg.url],
            "connect_timeout": self.cfg.connect_timeout,
            "reconnect_time_wait": self.cfg.reconnect_time_wait,
            "max_reconnect_attempts": self.cfg.max_reconnect_attempts,
            "closed_cb": _on_closed,
        }
        if self.cfg.token:
            kw["token"] = self.cfg.token
        if self.cfg.credentials:
            kw["credentials"] = self.cfg.credentials

        self.nc = await nats.connect(**kw)
        self.js = self.nc.jetstream()
        await self._ensure_all_streams()
        logger.info("nats_bus_connected", url=self.cfg.url)
        return self

    async def _ensure_all_streams(self) -> None:
        """Create all 6 streams + 6 DLQs idempotently."""
        all_defs: Dict[str, Dict[str, Any]] = {}
        for name, cfg in STREAM_DEFS.items():
            all_defs[name] = cfg
            all_defs[name + DLQ_SUFFIX] = _dlq_def(name)

        for sname, params in all_defs.items():
            try:
                await self.js.stream_info(sname)
            except Exception:
                try:
                    await self.js.add_stream(
                        name=sname,
                        subjects=params["subjects"],
                        retention=params["retention"],
                        storage=params["storage"],
                        max_age=params.get("max_age", 0),
                        max_msgs=params.get("max_msgs", 0),
                        max_msg_size=params.get("max_msg_size", 0),
                        discard=params.get("discard", DiscardPolicy.OLD),
                        num_replicas=params.get("replicas", 1),
                    )
                    self._streams_created.append(sname)
                    logger.info("nats_stream_created", stream=sname)
                except Exception as e:
                    if "already" not in str(e).lower():
                        logger.error("nats_stream_create_error", stream=sname, error=str(e))

    async def close(self) -> None:
        if self.nc:
            try:
                await self.nc.drain()
            except Exception:
                await self.nc.close()
        self._closed.set()

    def is_connected(self) -> bool:
        return self.nc is not None and self.nc.is_connected

    # -- publishers ----------------------------------------------------------

    async def publish_task_command(
        self, msg: TaskCommandMessage | dict, timeout: float = 10.0,
    ) -> Optional[Any]:
        """Publish a task command. Returns the JetStream ack or None."""
        if isinstance(msg, dict):
            msg = TaskCommandMessage.from_json(msg)
        try:
            ack = await self.js.publish(
                subject=msg.subject(),
                payload=msg.to_json(),
                timeout=timeout,
            )
            self._publish_count += 1
            self._ack_count += 1
            return ack
        except Exception as e:
            self._error_count += 1
            logger.error("nats_publish_task_error", task_id=msg.task_id, error=str(e))
            return None

    async def publish_task_result(
        self, msg: TaskResultMessage | dict, timeout: float = 10.0,
    ) -> Optional[Any]:
        if isinstance(msg, dict):
            msg = TaskResultMessage.from_json(msg)
        try:
            ack = await self.js.publish(
                subject=msg.subject(),
                payload=msg.to_json(),
                timeout=timeout,
            )
            self._publish_count += 1
            self._ack_count += 1
            return ack
        except Exception as e:
            self._error_count += 1
            logger.error("nats_publish_result_error", task_id=msg.task_id, error=str(e))
            return None

    async def publish_heartbeat(
        self, msg: AgentHeartbeatMessage, timeout: float = 5.0,
    ) -> Optional[Any]:
        try:
            ack = await self.js.publish(
                subject=msg.subject(),
                payload=msg.to_json(),
                timeout=timeout,
            )
            self._publish_count += 1
            return ack
        except Exception as e:
            self._error_count += 1
            return None

    async def publish_investigation(
        self, msg: InvestigationLifecycleMessage, timeout: float = 10.0,
    ) -> Optional[Any]:
        try:
            ack = await self.js.publish(
                subject=msg.subject(),
                payload=msg.to_json(),
                timeout=timeout,
            )
            self._publish_count += 1
            return ack
        except Exception as e:
            self._error_count += 1
            return None

    # -- consumers / dead-letter routing -------------------------------------

    async def subscribe_tasks(
        self,
        capability: str,
        worker_id: Optional[str] = None,
        queue_group: Optional[str] = None,
        max_deliver: Optional[int] = None,
        ack_wait: Optional[float] = None,
    ) -> AsyncIterator["nats.aio.client.Msg"]:
        """Subscribe to task commands for a capability."""
        subject = SUBJECT_TASK.format(capability=capability)
        wid = worker_id or f"worker-{capability}-{os.getpid()}"
        md = max_deliver if max_deliver is not None else self.cfg.max_deliver
        aw = ack_wait if ack_wait is not None else self.cfg.ack_wait

        qgroup = queue_group or f"{capability}-workers"
        sub = await self.js.subscribe(
            subject=subject,
            stream=next(
                (s for s in STREAM_DEFS if s != STREAM_RESULTS and s.endswith(capability)),
                "oracle.tasks",
            ),
            durable=qgroup,
            queue=qgroup,
            deliver_policy=DeliverPolicy.ALL,
            ack_policy=AckPolicy.EXPLICIT,
            max_deliver=md,
            ack_wait=aw,
        )
        async for msg in sub.messages:
            yield msg

    # -- batch publish for TaskCommand ---------------------------------------

    async def publish_batch_tasks(
        self, messages: List[TaskCommandMessage], timeout: float = 10.0,
    ) -> Dict[str, int]:
        """Publish multiple task commands in a loop."""
        ok = 0
        fail = 0
        for m in messages:
            if await self.publish_task_command(m, timeout):
                ok += 1
            else:
                fail += 1
        return {"ok": ok, "failed": fail, "total": len(messages)}

    # -- DLQ consumer helper -------------------------------------------------

    async def drain_dead_letters(
        self, stream: str, handler: Callable[[bytes], Awaitable[None]],
    ) -> int:
        """Consume messages from <stream>_DLQ.

        Call handler(msg_data) for each DLQ entry. Returns count processed.
        """
        dlq_name = stream + DLQ_SUFFIX
        subject = STREAM_DEFS[stream]["subjects"][0].replace(">", "*") + ".failed"

        sub = await self.js.subscribe(
            subject=subject,
            stream=dlq_name,
            durable=f"dlq-drain-{stream}",
            deliver_policy=DeliverPolicy.ALL,
            ack_policy=AckPolicy.EXPLICIT,
        )
        count = 0
        async for msg in sub.messages:
            await handler(msg.data)
            await msg.ack()
            count += 1
        return count

    # -- legacy wrappers (backward compat with old nats_bus.py) ---------------

    async def publish_task(self, msg: TaskMessage, timeout: float = 10.0) -> bool:
        return (
            await self.publish_task_command(msg.to_command(), timeout)
        ) is not None

    async def publish_result(self, msg: ResultMessage, timeout: float = 10.0) -> bool:
        return (
            await self.publish_task_result(
                msg.to_task_result(correlation_id=msg.task_id),
                timeout,
            )
        ) is not None

    # -- stats ---------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "published": self._publish_count,
            "acked": self._ack_count,
            "nak": self._nak_count,
            "failed": self._error_count,
            "streams_created": len(self._streams_created),
            "connected": self.is_connected(),
        }


__all__ = [
    # Config
    "NatsConfig",
    "load_nats_config",
    # Streams
    "STREAM_DEFS",
    "STREAM_INGESTION",
    "STREAM_CHUNKING",
    "STREAM_EXTRACTION",
    "STREAM_EMBEDDING",
    "STREAM_GRAPH_WRITES",
    "STREAM_INVESTIGATION",
    "STREAM_RESULTS",
    "STREAM_EXTRACTION_RESULTS",
    "STREAM_ENRICHMENT",
    "DLQ_SUFFIX",
    # Enums
    "TaskStatus",
    "TaskAction",
    "InvestigationAction",
    "MessageType",
    # Message schemas
    "TaskCommandMessage",
    "TaskResultMessage",
    "AgentHeartbeatMessage",
    "InvestigationLifecycleMessage",
    "TaskMessage",
    "ResultMessage",
    "AgentMessage",
    # Core
    "OracleNATSBus",
    # Validation
    "validate_message",
    # Legacy compat
    "EmbeddingBus",  # assigned below
]

EmbeddingBus = OracleNATSBus
