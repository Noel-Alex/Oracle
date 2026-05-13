"""
NATS JetStream — Stream initialization for ORACLE Swarm.

Run once at infrastructure boot (or on every boot — idempotent).
Creates the three core streams:
  oracle.tasks    — task dispatch (workqueue retention)
  oracle.results  — result collection (limits retention)
  oracle.agents   — agent communication (workqueue, short TTL)

Usage:
    python init_nats_streams.py [--url nats://localhost:4222]
"""

import argparse
import asyncio
from nats.aio.client import Client as NATS
from nats.js.errors import StreamNotFoundError


STREAMS = [
    {
        "name": "oracle-tasks",
        "subjects": ["oracle.tasks.>"],
        "retention": "workqueue",
        "max_age": 30 * 24 * 60 * 60,  # 30 days
        "storage": "file",
        "replicas": 1,
        "max_msgs": 50_000,
    },
    {
        "name": "oracle-results",
        "subjects": ["oracle.results.>"],
        "retention": "limits",
        "max_msgs": 100_000,
        "storage": "file",
        "replicas": 1,
    },
    {
        "name": "oracle-agents",
        "subjects": ["oracle.agents.>"],
        "retention": "workqueue",
        "max_age": 7 * 24 * 60 * 60,  # 7 days
        "storage": "file",
        "replicas": 1,
        "max_msgs": 25_000,
    },
]


async def init_streams(url: str = "nats://localhost:4222") -> None:
    nc = NATS()
    await nc.connect(url)
    js = nc.jetstream()

    for spec in STREAMS:
        try:
            info = await js.stream_info(spec["name"])
            print(
                f"  Stream '{spec['name']}' already exists — "
                f"{info.state.messages} messages, {info.state.bytes} bytes"
            )
        except StreamNotFoundError:
            print(f"  Creating stream '{spec['name']}'...")
            await js.add_stream(**spec)
            print(f"  Stream '{spec['name']}' created ({', '.join(spec['subjects'])})")

    await nc.close()


async def main():
    parser = argparse.ArgumentParser(description="Initialize NATS JetStream for ORACLE")
    parser.add_argument("--url", default="nats://localhost:4222", help="NATS server URL")
    args = parser.parse_args()

    print("ORACLE NATS JetStream initialization")
    print(f"Connecting to {args.url}...")
    await init_streams(args.url)
    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())
