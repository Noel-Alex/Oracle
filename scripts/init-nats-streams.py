"""
NATS JetStream — Stream initialization for ORACLE Swarm.

Run once at infrastructure boot (or on every boot — idempotent).
Creates all 6 streams + 6 dead-letter queues using canonical STREAM_DEFS
from oracle.ingestion.nats_protocol.

Usage:
    python init-nats-streams.py --url nats://oracle-nats:4222 --auth your_token
"""

import argparse
import asyncio
import sys
import importlib

# Install nats-py if not available
try:
    import nats
except ImportError:
    print("Installing nats-py...")
    subprocess = importlib.import_module("subprocess")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "nats-py"])
    nats = importlib.import_module("nats")

JsApi = importlib.import_module("nats.js.api")
StreamConfig = JsApi.StreamConfig
DiscardPolicy = JsApi.DiscardPolicy


def _get_stream_defs():
    """Import canonical STREAM_DEFS from nats_protocol module."""
    try:
        from oracle.ingestion.nats_protocol import STREAM_DEFS, _dlq_def, DLQ_SUFFIX
        all_defs = {}
        for name, cfg in STREAM_DEFS.items():
            all_defs[name] = cfg
            all_defs[name + DLQ_SUFFIX] = _dlq_def(name)
        return all_defs
    except ImportError:
        # Fallback: define inline for standalone usage
        from nats.js.api import RetentionPolicy, StorageType
        return {
            "oracle_ingestion": {
                "subjects": ["oracle_ingestion.*"],
                "retention": RetentionPolicy.WORK_QUEUE,
                "storage": StorageType.FILE,
                "max_age": 30 * 24 * 60 * 60,
                "max_msgs": 500_000,
                "max_msg_size": 5 * 1024 * 1024,
                "discard": DiscardPolicy.OLD,
                "num_replicas": 1,
            },
            "oracle_extraction": {
                "subjects": ["oracle_extraction.*"],
                "retention": RetentionPolicy.WORK_QUEUE,
                "storage": StorageType.FILE,
                "max_age": 14 * 24 * 60 * 60,
                "max_msgs": 200_000,
                "max_msg_size": 2 * 1024 * 1024,
                "discard": DiscardPolicy.OLD,
                "num_replicas": 1,
            },
            "oracle_embedding": {
                "subjects": ["oracle_embedding.*"],
                "retention": RetentionPolicy.WORK_QUEUE,
                "storage": StorageType.FILE,
                "max_age": 14 * 24 * 60 * 60,
                "max_msgs": 500_000,
                "max_msg_size": 2 * 1024 * 1024,
                "discard": DiscardPolicy.OLD,
                "num_replicas": 1,
            },
            "oracle_graph_writes": {
                "subjects": ["oracle_graph_writes.*"],
                "retention": RetentionPolicy.WORK_QUEUE,
                "storage": StorageType.FILE,
                "max_age": 14 * 24 * 60 * 60,
                "max_msgs": 200_000,
                "max_msg_size": 5 * 1024 * 1024,
                "discard": DiscardPolicy.OLD,
                "num_replicas": 1,
            },
            "oracle_investigation": {
                "subjects": ["oracle_investigation.*"],
                "retention": RetentionPolicy.WORK_QUEUE,
                "storage": StorageType.FILE,
                "max_age": 30 * 24 * 60 * 60,
                "max_msgs": 100_000,
                "max_msg_size": 2 * 1024 * 1024,
                "discard": DiscardPolicy.OLD,
                "num_replicas": 1,
            },
            "oracle_results": {
                "subjects": ["oracle.results.*"],
                "retention": RetentionPolicy.LIMITS,
                "storage": StorageType.FILE,
                "max_msgs": 1_000_000,
                "max_age": 90 * 24 * 60 * 60,
                "discard": DiscardPolicy.OLD,
                "num_replicas": 1,
            },
            "oracle_extraction_results": {
                "subjects": ["oracle.results.extraction.*"],
                "retention": RetentionPolicy.LIMITS,
                "storage": StorageType.FILE,
                "max_msgs": 1_000_000,
                "max_age": 90 * 24 * 60 * 60,
                "discard": DiscardPolicy.OLD,
                "num_replicas": 1,
            },
        }


async def init_streams(
    url: str = "nats://localhost:4222",
    auth: str | None = None,
) -> None:
    connect_kwargs: dict = {"reconnect_time_wait": 1}
    if auth:
        connect_kwargs["token"] = auth

    nc = await nats.connect(url, **connect_kwargs)
    js = nc.jetstream()
    stream_defs = _get_stream_defs()

    created = 0
    existing = 0
    errors = 0

    for name, cfg in stream_defs.items():
        try:
            info = await js.stream_info(name)
            print(f"  [existing] {name} — {info.state.messages} messages")
            existing += 1
        except Exception:
            try:
                stream_cfg = StreamConfig(
                    name=name,
                    subjects=cfg["subjects"],
                    retention=cfg.get("retention"),
                    storage=cfg.get("storage"),
                    max_age=cfg.get("max_age", 0),
                    max_msgs=cfg.get("max_msgs", 0),
                    max_msg_size=cfg.get("max_msg_size", 0),
                    discard=cfg.get("discard", DiscardPolicy.OLD),
                    num_replicas=cfg.get("num_replicas", 1),
                )
                await js.add_stream(config=stream_cfg)
                print(f"  [created]  {name} ({', '.join(cfg['subjects'])})")
                created += 1
            except Exception as e:
                if "already" in str(e).lower():
                    print(f"  [existing] {name} — already exists")
                    existing += 1
                else:
                    print(f"  [ERROR]    {name}: {e}", file=sys.stderr)
                    errors += 1

    await nc.close()
    print(f"\nSummary: {created} created, {existing} existing, {errors} errors")


async def main():
    parser = argparse.ArgumentParser(description="Initialize NATS JetStream for ORACLE")
    parser.add_argument("--url", default="nats://localhost:4222", help="NATS server URL")
    parser.add_argument("--auth", default=None, help="NATS auth token")
    args = parser.parse_args()

    print("ORACLE NATS JetStream initialization")
    print(f"  Connecting to {args.url}...")
    await init_streams(args.url, auth=args.auth)
    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())
