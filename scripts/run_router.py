#!/usr/bin/env python3
"""Standalone PipelineRouter — routes results through the pipeline stages.

The worker publishes results to oracle.results.<investigation_id>, but the
PipelineRouter is the component that reads those results and dispatches
next-stage tasks (chunk, embed, extract, graph). Without the router running,
the pipeline stalls after parsing.

Usage:
    python scripts/run_router.py [--investigation-id <id>]

If no investigation_id is given, the script connects to NATS and PostgreSQL
to drain any pending results currently in the stream.
"""

import asyncio
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from oracle.ingestion.dispatcher import PipelineRouter
from oracle.ingestion.ledger import IngestionLedger
from oracle.ingestion.nats_protocol import OracleNATSBus


async def main():
    nats_url = os.getenv("ORACLE_NATS_URL", "nats://localhost:4222")
    nats_token = os.getenv("NATS_AUTH_TOKEN", "nats_auth_oracle")

    pg_user = os.getenv("POSTGRES_USER", "oracle")
    pg_pass = os.getenv("POSTGRES_PASSWORD", "oracle_pass_2026")
    pg_host = os.getenv("POSTGRES_HOST", "localhost")
    pg_port = os.getenv("POSTGRES_PORT", "15432")
    pg_db = os.getenv("POSTGRES_DB", "oracle")
    dsn = os.getenv("POSTGRES_DSN", f"postgresql://{pg_user}:{pg_pass}@{pg_host}:{pg_port}/{pg_db}")

    # Use provided investigation_id or derive from current NATS state
    investigation_id = None
    for arg in sys.argv[1:]:
        if arg == "--investigation-id" or arg == "-i":
            idx = sys.argv.index(arg)
            investigation_id = sys.argv[idx + 1]
            break

    bus = OracleNATSBus(url=nats_url, token=nats_token)
    await bus.connect()
    print(f"Connected to NATS at {nats_url}")

    ledger = IngestionLedger(dsn=dsn)
    await ledger.initialize()
    print("Ledger initialized")

    if not investigation_id:
        # Auto-detect from NATS — read a message subject to extract investigation_id.
        # The results are published to oracle.results.<investigation_id>
        import json
        import nats

        nc = bus.nc
        js = nc.jetstream()

        # Use a unique durable name to avoid conflict with existing consumers
        import uuid
        durable_name = f"router-detect-{uuid.uuid4().hex[:8]}"

        # Subscribe ephemerally (no durable) to peek at one message
        try:
            sub = await js.subscribe(
                subject="oracle.results.*",
                stream="oracle_results",
                durable=durable_name,
                deliver_policy=nats.js.api.DeliverPolicy.ALL,
                manual_ack=True,
            )

            async with sub.auto_ack():
                async for msg in sub.messages:
                    data = json.loads(msg.data)
                    investigation_id = data.get("investigation_id")
                    print(f"Auto-detected investigation_id: {investigation_id}")
                    await msg.ack()
                    break

            # Clean up consumer
            try:
                await js.delete_consumer("oracle_results", durable_name)
            except Exception:
                pass
        except Exception as e:
            print(f"Auto-detect peek failed: {e}")
            # Fallback: try reading subjects from stream state
            pass

    if not investigation_id:
        print("ERROR: No investigation_id found. Pass --investigation-id <id>")
        await bus.close()
        await ledger.close()
        return

    router = PipelineRouter(
        bus=bus,
        ledger=ledger,
        investigation_id=investigation_id,
    )
    await router.start()
    print(f"PipelineRouter started for investigation_id={investigation_id}")

    # Monitor and drain
    check_interval = 5
    idle_checks = 0
    prev_processed = None
    start = time.monotonic()
    max_idle = 60  # 5 minutes idle = done

    try:
        while True:
            await asyncio.sleep(check_interval)
            stats = router.get_stats()
            processed = stats.get("processed", 0)
            errors = stats.get("errors", 0)
            stage_stats = stats.get("stages", {})

            elapsed = time.monotonic() - start
            stage_parts = []
            for sname in ("parse", "chunk", "embed", "extract", "graph"):
                ss = stage_stats.get(sname, {})
                c = ss.get("completed", 0)
                stage_parts.append(f"{sname}={c}")
            stage_line = " ".join(stage_parts)
            print(f"[{elapsed:.0f}s] completed={processed} errors={errors} stages=[{stage_line}]", flush=True)

            if prev_processed is not None and processed == prev_processed:
                idle_checks += 1
            else:
                idle_checks = 0
            prev_processed = processed

            if idle_checks >= max_idle // check_interval:
                print(f"Pipeline idle for {idle_checks * check_interval}s — draining complete")
                break
    except KeyboardInterrupt:
        print("\nInterrupted — shutting down router")
    finally:
        await router.stop()
        final = router.get_stats()
        print(f"Final stats: {final}")
        await bus.close()
        await ledger.close()


if __name__ == "__main__":
    asyncio.run(main())
