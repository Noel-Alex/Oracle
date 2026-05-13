"""
Example / test script for the expanded OracleNATSBus.

Run against a local NATS server:
    docker run --name nats -p 4222:4222 -p 8222:8222 nats -js
    python examples/nats_bus_example.py

Demonstrates:
  1. Config loading
  2. Bus connection and stream creation
  3. Publishing TaskMessage, ResultMessage, AgentMessage
  4. Subscribing with capability routing
  5. Worker loop with ACK/NAK and result publishing
  6. Backward-compat embedding batch publish
"""
import asyncio
import json
import logging
import signal
import sys

logging.basicConfig(level=logging.DEBUG, format="%(asctime)s %(message)s")
logger = logging.getLogger("nats_bus_example")

# Add the project root to the path
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))

from oracle.ingestion.nats_bus import (
    OracleNATSBus,
    TaskMessage,
    ResultMessage,
    AgentMessage,
    EmbeddingPoint,
    NatsConfig,
    load_nats_config,
)


async def example():
    # 1. Load config (falls back to env > YAML > defaults)
    cfg = load_nats_config()
    logger.info("Config loaded from: url=%s", cfg.url)

    # 2. Connect
    bus = OracleNATSBus(cfg)
    await bus.connect()
    logger.info("Bus connected, streams created: %s", bus._streams_created)

    # 3. Publish a TaskMessage
    from uuid import uuid4
    task = TaskMessage(
        task_id=str(uuid4()),
        task_type="extraction",
        investigation_id="inv-demo-001",
        payload={"url": "https://example.com/article", "mode": "entities"},
        priority=7,
    )
    ok = await bus.publish_task(task)
    logger.info("Published task: %s result=%s", task.task_id, ok)

    # 4. Publish a ResultMessage
    result = ResultMessage(
        task_id=task.task_id,
        investigation_id=task.investigation_id,
        status="success",
        result={"entities": [{"name": "NATS", "type": "Technology"}]},
        worker_id="example-worker",
    )
    ok = await bus.publish_result(result)
    logger.info("Published result: %s", ok)

    # 5. Publish an AgentMessage
    agent_msg = AgentMessage(
        agent_id="historian-1",
        investigation_id="inv-demo-001",
        message_type="finding",
        content="The NATS project was founded in 2011 by Derek Collison.",
        metadata={"confidence": 0.85},
    )
    ok = await bus.publish_agent_message(agent_msg)
    logger.info("Published agent message: %s", ok)

    # 6. Subscribe and consume the task we just published
    logger.info("Subscribing to oracle.tasks.extraction …")
    async for msg in bus.subscribe_tasks("extraction", worker_id="example-worker"):
        parsed = TaskMessage.from_json(msg.data)
        logger.info("Received task: %s type=%s priority=%d", parsed.task_id, parsed.task_type, parsed.priority)
        await msg.ack()
        # Break after we got our demo message
        break

    # 7. Backward-compat: embedding batch
    ids = [f"chunk-{i}" for i in range(3)]
    vectors = [[0.1 * (i + j) for j in range(8)] for i in range(3)]
    metadatas = [{"page": i} for i in range(3)]
    stats = await bus.publish_batch(vectors, ids, metadatas)
    logger.info("Embedding batch result: %s", stats)

    # 8. Final stats
    stats = bus.get_stats()
    logger.info("Final bus stats: %s", stats)

    await bus.close()
    logger.info("Bus closed.")


if __name__ == "__main__":
    try:
        asyncio.run(example())
    except RuntimeError as e:
        if "Connection refused" in str(e) or "nats://" in str(e):
            logger.error(
                "NATS server not running. Start with:\n"
                "  docker run --name nats -p 4222:4222 nats -js\n"
                "  %s", e
            )
            sys.exit(1)
        raise
