"""
NATS JetStream — Stream initialization for ORACLE Swarm.

Run once at infrastructure boot (or on every boot — idempotent).
Creates the three core streams using the NATS Python client.

Usage:
    python init-nats-streams.py --url nats://oracle-nats:4222 --auth your_token
"""

import argparse
import asyncio
import sys
import importlib
import subprocess

# Install nats-py if not available
try:
    import nats
except ImportError:
    print("Installing nats-py...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "nats-py"])
    nats = importlib.import_module("nats")

JsApi = importlib.import_module("nats.js.api")
StreamConfig = JsApi.StreamConfig
StorageType = JsApi.StorageType
RetentionPolicy = JsApi.RetentionPolicy


# Stream specs as raw dicts — converted to StreamConfig after imports
STREAM_DEFS = [
    {
        "name": "oracle-tasks",
        "subjects": ["oracle.tasks.>"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "max_age": 30 * 24 * 60 * 60,
        "storage": StorageType.FILE,
        "replicas": 1,
        "max_msgs": 50_000,
    },
    {
        "name": "oracle-results",
        "subjects": ["oracle.results.>"],
        "retention": RetentionPolicy.LIMITS,
        "max_msgs": 100_000,
        "storage": StorageType.FILE,
        "replicas": 1,
    },
    {
        "name": "oracle-agents",
        "subjects": ["oracle.agents.>"],
        "retention": RetentionPolicy.WORK_QUEUE,
        "max_age": 7 * 24 * 60 * 60,
        "storage": StorageType.FILE,
        "replicas": 1,
        "max_msgs": 25_000,
    },
]


async def init_streams(url: str = "nats://localhost:4222", auth: str | None = None) -> None:
    # Build connect kwargs
    connect_kwargs: dict = {"reconnect_time_wait": 1}
    if auth:
        connect_kwargs["token"] = auth

    conn = await nats.connect(url, **connect_kwargs)

    for defn in STREAM_DEFS:
        name = defn.pop("name")
        try:
            js = conn.jetstream()
            info = await js.stream_info(name)
            print(f"  Stream '{name}' already exists — {info.state.messages} messages")
        except Exception:
            try:
                js = conn.jetstream()
                await js.add_stream(
                    name=name,
                    subjects=defn["subjects"],
                    retention=defn["retention"],
                    max_age=defn.get("max_age", 0),
                    storage=defn["storage"],
                    max_msgs=defn.get("max_msgs", 0) or None,
                )
                print(f"  Stream '{name}' created ({', '.join(defn['subjects'])})")
            except Exception as e:
                if "already" in str(e).lower():
                    print(f"  Stream '{name}' already exists — skipping")
                else:
                    print(f"  ERROR creating '{name}': {e}", file=sys.stderr)

    await conn.close()


async def main():
    parser = argparse.ArgumentParser(description="Initialize NATS JetStream for ORACLE")
    parser.add_argument("--url", default="nats://localhost:4222", help="NATS server URL")
    parser.add_argument("--auth", default=None, help="NATS auth token")
    args = parser.parse_args()

    print("ORACLE NATS JetStream initialization")
    print(f"Connecting to {args.url}...")
    await init_streams(args.url, auth=args.auth)
    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())
