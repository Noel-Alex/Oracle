"""
NATS JetStream communication bus for ORACLE Swarm.

Expanded from the minimal embedding-only skeleton to a full swarm-first
communication backbone per D019 / ORACLE_SWARM_ARCHITECTURE.md section 3.

Streams:
  oracle.tasks    — Task dispatch (workqueue retention, 30 days)
  oracle.results  — Result collection (limits retention, 100k msgs)
  oracle.agents   — Agent-to-agent messages (workqueue, 7 days)

Subjects:
  oracle.tasks.<capability>     e.g. oracle.tasks.extraction
  oracle.results.<investigation_id>
  oracle.agents.<investigation_id>.<type>

Usage:
    from oracle.ingestion.nats_bus import OracleNATSBus, load_nats_config
    config = load_nats_config()
    bus = OracleNATSBus(**config)
    await bus.connect()
    await bus.publish_task(task_msg)
    async for msg in bus.subscribe_tasks("extraction"):
        task = bus.parse_task(msg)
        ...
        await msg.ack()
    await bus.close()
"""
from __future__ import annotations

import json
import time
import asyncio
import logging
import os
from dataclasses import dataclass, field, asdict
from typing import (
    Any, AsyncIterator, Awaitable, Callable, Dict, List, Optional,
)
from pathlib import Path
from datetime import datetime, timezone

import nats
from nats.js.api import (
    StreamConfig, ConsumerConfig,
    RetentionPolicy, StorageType, DiscardPolicy, DeliverPolicy, AckPolicy,
)

# ---------------------------------------------------------------------------
# Defaults (override via config YAML)
# ---------------------------------------------------------------------------
DEFAULT_NATS_URL = "nats://localhost:4222"

STREAM_CONFIGS = {
    "oracle_tasks": {
        "subjects": ["oracle.tasks.>"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 30 * 24 * 60 * 60,  # 30 days
        "discard": DiscardPolicy.OLD,
        "max_msgs": 500_000,
        "max_msg_size": 5 * 1024 * 1024,  # 5 MB per msg
        "replicas": 1,
    },
    "oracle_results": {
        "subjects": ["oracle.results.>"],
        "retention": RetentionPolicy.LIMITS,
        "storage": StorageType.FILE,
        "max_msgs": 100_000,
        "max_age": 90 * 24 * 60 * 60,  # 90 days
        "discard": DiscardPolicy.OLD,
        "max_msg_size": 10 * 1024 * 1024,  # 10 MB
        "replicas": 1,
    },
    "oracle_agents": {
        "subjects": ["oracle.agents.>"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "storage": StorageType.FILE,
        "max_age": 7 * 24 * 60 * 60,  # 7 days
        "discard": DiscardPolicy.OLD,
        "max_msgs": 200_000,
        "max_msg_size": 2 * 1024 * 1024,  # 2 MB
        "replicas": 1,
    },
}

# Backward-compat defaults from the old embedding pipeline (kept so existing
# code that imports these constants still works).
NATS_URL = DEFAULT_NATS_URL
NATS_STREAM_NAME = "oracle_embeddings"
NATS_SUBJECT_PREFIX = "oracle.embedding."
MAX_REDELIVER_COUNT = 5
PUBLISH_TIMEOUT = 10

import structlog
logger = structlog.get_logger()


# ======================================================================
# Configuration
# ======================================================================

@dataclass
class NatsConfig:
    """Configuration loaded from oracle/config/nats.yaml (or env)."""
    url: str = DEFAULT_NATS_URL
    connect_timeout: float = 5.0
    reconnect_time_wait: float = 2.0
    max_reconnect_attempts: int = 10
    token: Optional[str] = None
    credentials: Optional[str] = None  # path to .creds file

    # Default consumer settings
    max_deliver: int = 3
    ack_wait: float = 30.0  # seconds before a nak'd msg is redelivered

    # Backward compat: single-stream embedding config
    embedding_stream_name: str = "oracle_embeddings"
    embedding_subject_prefix: str = "oracle.embedding."


def load_nats_config(
    config_dir: Optional[str] = None,
    env_prefix: str = "ORACLE_NATS_",
) -> NatsConfig:
    """Load NATS configuration.

    Priority (highest wins):
      1. Environment variables (ORACLE_NATS_URL, ORACLE_NATS_TOKEN, …)
      2. YAML file at <config_dir>/nats.yaml  (default: oracle/config/)
      3. Hard-coded defaults
    """
    cfg_path = None
    if config_dir:
        cfg_path = Path(config_dir) / "nats.yaml"
    else:
        # Walk up from this file to find oracle/config/nats.yaml
        here = Path(__file__).resolve()
        # __file__ is …/oracle/ingestion/nats_bus.py
        cfg_path = here.parent.parent.parent / "config" / "nats.yaml"

    yaml_data: Dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            import yaml
            with open(cfg_path) as f:
                yaml_data = yaml.safe_load(f) or {}
            logger.info("nats_config_loaded_from", path=str(cfg_path))
        except ImportError:
            logger.warning("pyyaml_not_installed_config_skipped", path=str(cfg_path))

    def env(key: str) -> Optional[str]:
        return os.environ.get(f"{env_prefix}{key.upper()}")

    return NatsConfig(
        url=env("url") or yaml_data.get("url", DEFAULT_NATS_URL),
        connect_timeout=float(env("connect_timeout") or yaml_data.get("connect_timeout", 5.0)),
        reconnect_time_wait=float(env("reconnect_time_wait") or yaml_data.get("reconnect_time_wait", 2.0)),
        max_reconnect_attempts=int(env("max_reconnect_attempts") or yaml_data.get("max_reconnect_attempts", 10)),
        token=env("token") or yaml_data.get("token"),
        credentials=env("credentials") or yaml_data.get("credentials"),
        max_deliver=int(env("max_deliver") or yaml_data.get("max_deliver", 3)),
        ack_wait=float(env("ack_wait") or yaml_data.get("ack_wait", 30.0)),
    )


# ======================================================================
# Message Schemas
# ======================================================================

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class TaskMessage:
    """A unit of work dispatched to a swarm worker.

    Subject: oracle.tasks.<capability>
    e.g. oracle.tasks.extraction, oracle.tasks.embedding
    """
    task_id: str
    task_type: str          # "extraction", "embedding", "reasoning", …
    investigation_id: str
    payload: Dict[str, Any]
    priority: int = 5       # 0 (lowest) — 10 (highest)
    created_at: str = field(default_factory=_now_iso)
    timeout_seconds: int = 3600
    source: str = "oracle"  # originator (e.g. "hive_mind", "worker-7")

    @classmethod
    def from_json(cls, data: bytes | dict) -> "TaskMessage":
        if isinstance(data, bytes):
            data = json.loads(data)
        return cls(**data)

    def to_json(self) -> bytes:
        return json.dumps(asdict(self)).encode()

    def subject(self) -> str:
        return f"oracle.tasks.{self.task_type}"


@dataclass
class ResultMessage:
    """Result of a completed (or failed) task.

    Subject: oracle.results.<investigation_id>
    """
    task_id: str
    investigation_id: str
    status: str             # "success", "failure", "partial", "timeout"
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


@dataclass
class AgentMessage:
    """Inter-agent communication (findings, challenges, requests).

    Subject: oracle.agents.<investigation_id>.<message_type>
    """
    agent_id: str
    investigation_id: str
    message_type: str       # "finding", "challenge", "request", "status", …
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


# Backward-compat embedding message (kept so old code still works).
@dataclass
class EmbeddingPoint:
    """A single embedding result ready for storage. Legacy schema."""
    chunk_id: str
    vector: List[float]
    metadata: Dict[str, Any]
    source: str = "embedding"
    timestamp: float = field(default_factory=time.time)

    def to_json(self) -> bytes:
        return json.dumps({
            "chunk_id": self.chunk_id,
            "vector": self.vector,
            "metadata": self.metadata,
            "source": self.source,
            "timestamp": self.timestamp,
        }).encode()


# ======================================================================
# Core Bus
# ======================================================================

class OracleNATSBus:
    """Full NATS JetStream bus for ORACLE Swarm communication.

    Replaces the old EmbeddingBus while maintaining backward compatibility.

    Features:
    - Multi-stream management (tasks, results, agents)
    - Strongly-typed message schemas
    - Publisher helpers per message type
    - Subscriber helpers with capability-based routing
    - Durable consumers with explicit ACK
    - Retry with nak + configurable max_deliver
    - Config-driven (load_nats_config)
    - Async API throughout (nats-py)
    - aiostream-compatible async iterators
    """

    def __init__(self, cfg: Optional[NatsConfig] = None, **kwargs):
        """
        Args:
            cfg: NatsConfig instance, or None to auto-load.
            **kwargs: passed to NatsConfig if cfg is None.
        """
        self.cfg = cfg or NatsConfig(**kwargs)
        self.nc: Optional[nats.NATS] = None
        self.js = None

        # Metrics
        self._publish_count = 0
        self._ack_count = 0
        self._nak_count = 0
        self._error_count = 0
        self._streams_created: List[str] = []

        # Disconnection callback
        self._closed = asyncio.Event()

    # -- lifecycle -----------------------------------------------------------

    async def connect(self) -> "OracleNATSBus":
        """Connect to the NATS server and ensure all streams exist."""
        connect_kwargs: Dict[str, Any] = {
            "servers": [self.cfg.url],
            "connect_timeout": self.cfg.connect_timeout,
            "reconnect_time_wait": self.cfg.reconnect_time_wait,
            "max_reconnect_attempts": self.cfg.max_reconnect_attempts,
            "disconnected_cb": self._on_disconnect,
            "closed_cb": self._on_closed,
        }
        if self.cfg.token:
            connect_kwargs["token"] = self.cfg.token
        if self.cfg.credentials:
            connect_kwargs["credentials"] = self.cfg.credentials

        self.nc = await nats.connect(**connect_kwargs)
        self.js = self.nc.jetstream()

        await self._ensure_all_streams()
        logger.info("nats_bus_connected", url=self.cfg.url)
        return self

    async def _ensure_all_streams(self) -> None:
        """Idempotent creation of all three swarm streams."""
        for stream_name, params in STREAM_CONFIGS.items():
            try:
                await self.js.stream_info(stream_name)
            except Exception:
                kw = {
                    "name": stream_name,
                    "subjects": params["subjects"],
                    "retention": params["retention"],
                    "storage": params["storage"],
                    "max_age": params.get("max_age", 0),
                    "max_msgs": params.get("max_msgs", 0),
                    "max_msg_size": params.get("max_msg_size", 0),
                    "discard": params.get("discard", DiscardPolicy.OLD),
                    "num_replicas": params.get("replicas", 1),
                }
                await self.js.add_stream(config=StreamConfig(**kw))
                self._streams_created.append(stream_name)
                logger.info("nats_stream_created", stream=stream_name)

    async def close(self) -> None:
        if self.nc:
            try:
                await self.nc.drain()
            except Exception:
                await self.nc.close()
            logger.info("nats_bus_closed")
        self._closed.set()

    def is_connected(self) -> bool:
        return self.nc is not None and self.nc.is_connected

    # -- callbacks -----------------------------------------------------------

    async def _on_disconnect(self):
        logger.warning("nats_disconnected", url=self.cfg.url)

    async def _on_closed(self):
        logger.info("nats_connection_closed")

    # -- publishers ----------------------------------------------------------

    async def publish_task(
        self, msg: TaskMessage, timeout: float = 10.0
    ) -> bool:
        """Publish a TaskMessage to the tasks stream."""
        try:
            ack = await self.js.publish(
                subject=msg.subject(),
                payload=msg.to_json(),
                timeout=timeout,
            )
            self._publish_count += 1
            self._ack_count += 1
            logger.debug("nats_task_published", task_id=msg.task_id, stream_seq=ack.seq)
            return True
        except Exception as exc:
            self._error_count += 1
            logger.error("nats_publish_task_error", task_id=msg.task_id, error=str(exc))
            return False

    async def publish_result(
        self, msg: ResultMessage, timeout: float = 10.0
    ) -> bool:
        """Publish a ResultMessage to the results stream."""
        try:
            ack = await self.js.publish(
                subject=msg.subject(),
                payload=msg.to_json(),
                timeout=timeout,
            )
            self._publish_count += 1
            self._ack_count += 1
            logger.debug("nats_result_published", task_id=msg.task_id, stream_seq=ack.seq)
            return True
        except Exception as exc:
            self._error_count += 1
            logger.error("nats_publish_result_error", task_id=msg.task_id, error=str(exc))
            return False

    async def publish_agent_message(
        self, msg: AgentMessage, timeout: float = 10.0
    ) -> bool:
        """Publish an AgentMessage to the agents stream."""
        try:
            ack = await self.js.publish(
                subject=msg.subject(),
                payload=msg.to_json(),
                timeout=timeout,
            )
            self._publish_count += 1
            self._ack_count += 1
            logger.debug(
                "nats_agent_message_published",
                agent_id=msg.agent_id,
                stream_seq=ack.seq,
            )
            return True
        except Exception as exc:
            self._error_count += 1
            logger.error(
                "nats_publish_agent_error", agent_id=msg.agent_id, error=str(exc)
            )
            return False

    # -- subscribers ---------------------------------------------------------

    async def subscribe_tasks(
        self,
        capability: str,
        worker_id: Optional[str] = None,
        queue_group: Optional[str] = None,
        deliver_policy: DeliverPolicy = DeliverPolicy.ALL,
        max_deliver: Optional[int] = None,
        ack_wait: Optional[float] = None,
        manual_ack: bool = True,
    ) -> AsyncIterator["nats.aio.client.Msg"]:
        """Subscribe to tasks of a given capability.

        Returns an async iterator over NATS messages.  Call msg.ack()
        after successful processing or msg.nak() on failure.

        Args:
            capability:  e.g. "extraction", "embedding", "reasoning"
            worker_id:   unique identifier for this consumer (auto-generated
                         if None, recommended for durable consumers)
            queue_group: NATS queue group for load-balancing across workers
                         with the same capability.
            max_deliver: max delivery attempts before dead-letter (default
                         from config)
            ack_wait:    seconds before a message is redelivered (default
                         from config)
            manual_ack:  if True the caller must ACK/NACK.  If False the bus
                         ACKs automatically on yield.
        """
        subject = f"oracle.tasks.{capability}"
        worker_id = worker_id or f"worker-{capability}-{os.getpid()}"

        max_deliver = max_deliver if max_deliver is not None else self.cfg.max_deliver
        ack_wait = ack_wait if ack_wait is not None else self.cfg.ack_wait

        sub = await self.js.subscribe(
            subject=subject,
            stream="oracle_tasks",
            durable=f"{capability}-{worker_id}",
            queue=queue_group or f"{capability}-workers",
            deliver_policy=deliver_policy,
            ack_policy=AckPolicy.EXPLICIT,
            max_deliver=max_deliver,
            ack_wait=ack_wait,
        )
        logger.info(
            "nats_subscribed",
            subject=subject,
            durable=sub._consumer,
            max_deliver=max_deliver,
        )

        async for msg in sub.messages:
            yield msg

    async def subscribe_results(
        self,
        investigation_id: str,
        consumer_name: Optional[str] = None,
        deliver_policy: DeliverPolicy = DeliverPolicy.ALL,
    ) -> AsyncIterator["nats.aio.client.Msg"]:
        """Subscribe to results for a single investigation."""
        subject = f"oracle.results.{investigation_id}"
        consumer_name = consumer_name or f"result-watcher-{investigation_id}"

        sub = await self.js.subscribe(
            subject=subject,
            stream="oracle_results",
            durable=f"results-{investigation_id}",
            deliver_policy=deliver_policy,
            ack_policy=AckPolicy.EXPLICIT,
        )
        logger.info("nats_subscribed_results", subject=subject)
        async for msg in sub.messages:
            yield msg

    async def subscribe_agents(
        self,
        investigation_id: str,
        message_type: Optional[str] = None,
        consumer_name: Optional[str] = None,
        deliver_policy: DeliverPolicy = DeliverPolicy.ALL,
    ) -> AsyncIterator["nats.aio.client.Msg"]:
        """Subscribe to agent messages for an investigation.

        If message_type is None, subscribes to all message types
        for the investigation via wildcard.
        """
        subject = (
            f"oracle.agents.{investigation_id}.{message_type}"
            if message_type
            else f"oracle.agents.{investigation_id}.>"
        )
        consumer_name = consumer_name or f"agent-listener-{investigation_id}"

        sub = await self.js.subscribe(
            subject=subject,
            stream="oracle_agents",
            durable=f"agents-{investigation_id}",
            deliver_policy=deliver_policy,
            ack_policy=AckPolicy.EXPLICIT,
        )
        logger.info("nats_subscribed_agents", subject=subject)
        async for msg in sub.messages:
            yield msg

    # -- message helpers -----------------------------------------------------

    @staticmethod
    def parse_task(msg: "nats.aio.client.Msg") -> TaskMessage:
        return TaskMessage.from_json(msg.data)

    @staticmethod
    def parse_result(msg: "nats.aio.client.Msg") -> ResultMessage:
        return ResultMessage.from_json(msg.data)

    @staticmethod
    def parse_agent(msg: "nats.aio.client.Msg") -> AgentMessage:
        return AgentMessage.from_json(msg.data)

    # -- worker loop helper --------------------------------------------------

    async def run_worker(
        self,
        capability: str,
        handler: Callable[[TaskMessage], Awaitable[ResultMessage]],
        worker_id: Optional[str] = None,
        queue_group: Optional[str] = None,
        max_deliver: Optional[int] = None,
    ) -> None:
        """Convenience: run an endless worker loop for a capability.

        handler(task) -> ResultMessage  (async callable)

        The bus automatically:
        - ACKs on success and publishes the result
        - NAKs on failure and publishes a failure result
        """
        bus = self  # explicit capture

        async def _loop() -> None:
            async for msg in bus.subscribe_tasks(
                capability=capability,
                worker_id=worker_id,
                queue_group=queue_group,
                max_deliver=max_deliver,
            ):
                try:
                    task = TaskMessage.from_json(msg.data)
                    logger.debug(
                        "worker_task_start",
                        task_id=task.task_id,
                        task_type=task.task_type,
                    )
                    result = await handler(task)
                    result.worker_id = worker_id

                    # Publish result then ACK
                    await bus.publish_result(result)
                    await msg.ack()
                    bus._ack_count += 1
                    logger.debug(
                        "worker_task_done",
                        task_id=task.task_id,
                        status=result.status,
                    )

                except Exception as exc:
                    bus._nak_count += 1
                    bus._error_count += 1
                    logger.error(
                        "worker_task_error",
                        task_type=capability,
                        error=str(exc),
                        exc_info=True,
                    )
                    try:
                        task = TaskMessage.from_json(msg.data)
                    except Exception:
                        task = None
                    # Publish failure then NAK
                    if task:
                        await bus.publish_result(
                            ResultMessage(
                                task_id=task.task_id,
                                investigation_id=task.investigation_id,
                                status="failure",
                                error=str(exc),
                                worker_id=worker_id,
                            )
                        )
                    await msg.nak()

        await _loop()

    # -- batch helpers (backward compat) ------------------------------------

    async def publish_point(self, point: EmbeddingPoint) -> bool:
        """Publish a single embedding (backward compat)."""
        from nats.js.api import StreamConfig, RetentionPolicy, StorageType, DiscardPolicy
        try:
            sub_prefix = self.cfg.embedding_subject_prefix
            stream_name = self.cfg.embedding_stream_name
            ack = await self.js.publish(
                subject=f"{sub_prefix}{point.chunk_id}",
                payload=point.to_json(),
                timeout=10.0,
            )
            self._publish_count += 1
            self._ack_count += 1
            return True
        except Exception as e:
            self._error_count += 1
            logger.error("nats_publish_error", chunk_id=point.chunk_id, error=str(e))
            return False

    async def publish_batch(
        self,
        vectors: List[List[float]],
        ids: List[str],
        metadatas: List[Dict[str, Any]],
    ) -> Dict[str, int]:
        """Publish a batch of embeddings (backward compat)."""
        results = {"published": 0, "acked": 0, "failed": 0}
        for i in range(len(vectors)):
            point = EmbeddingPoint(
                chunk_id=ids[i],
                vector=vectors[i],
                metadata=metadatas[i] if i < len(metadatas) else {},
            )
            if await self.publish_point(point):
                results["published"] += 1
                results["acked"] += 1
            else:
                results["failed"] += 1
        return results

    # -- stats ---------------------------------------------------------------

    def get_stats(self) -> Dict[str, int]:
        """Return publish/ack/nak/error counters."""
        return {
            "published": self._publish_count,
            "acked": self._ack_count,
            "nak": self._nak_count,
            "failed": self._error_count,
            "streams_created": len(self._streams_created),
            "connected": self.is_connected(),
        }


# ======================================================================
# Backward-compat alias (old imports)
# ======================================================================

EmbeddingBus = OracleNATSBus  # alias for existing code

