#!/usr/bin/env python3
"""Kick off real PDF ingestion through the NATS pipeline and stay resident.

Usage:
    python scripts/dispatch_ingestion.py [corpus_path] [max_docs]

Default: tests/large_scale_corpus, 5 docs
"""
from __future__ import annotations

import asyncio, json, os, sys, time
from pathlib import Path

_project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_project_root))

from dotenv import load_dotenv
load_dotenv(_project_root / ".env")

import logging
for name in ["oracle", "httpx", "huggingface_hub", "qdrant_client"]:
    logging.getLogger(name).setLevel(logging.WARNING)


async def main():
    corpus_path = Path(sys.argv[1]) if len(sys.argv) > 1 else _project_root / "tests" / "large_scale_corpus"
    max_docs = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    print(f"Corpus: {corpus_path} (max {max_docs} docs)")

    from oracle.ingestion.dispatcher import FileDiscoveryDispatcher, PipelineRouter
    from oracle.ingestion.ledger import IngestionLedger
    from oracle.ingestion.nats_protocol import OracleNATSBus

    nats_url = os.getenv("ORACLE_NATS_URL", "nats://localhost:4222")
    nats_token = os.getenv("NATS_AUTH_TOKEN", "nats_auth_oracle")
    investigation_id = f"pdf-ingest-{int(time.time())}"

    print(f"NATS: {nats_url}, investigation: {investigation_id}")

    # Connect to NATS
    bus = OracleNATSBus(url=nats_url, token=nats_token)
    await bus.connect()

    # Connect to ledger (Postgres)
    pg_user = os.getenv("POSTGRES_USER", "oracle")
    pg_pass = os.getenv("POSTGRES_PASSWORD", "oracle_pass_2026")
    pg_host = os.getenv("POSTGRES_HOST", "localhost")
    pg_port = os.getenv("POSTGRES_PORT", "15432")
    pg_db = os.getenv("POSTGRES_DB", "oracle")
    dsn = os.getenv("POSTGRES_DSN", f"postgresql://{pg_user}:{pg_pass}@{pg_host}:{pg_port}/{pg_db}")
    ledger = IngestionLedger(dsn=dsn)
    await ledger.initialize()

    # --- Phase 1: File discovery + parse task publishing ---
    dispatcher = FileDiscoveryDispatcher(
        corpus_path=corpus_path,
        ledger=ledger,
        bus=bus,
        investigation_id=investigation_id,
        max_files=max_docs,
    )

    t0 = time.perf_counter()
    result = await dispatcher.dispatch()
    elapsed = time.perf_counter() - t0

    print(f"\nDispatched {result['published']} parse tasks in {elapsed:.1f}s")
    print(f"  Discovered: {result['discovered']}")
    print(f"  Skipped: {result['skipped']}")
    print(f"  Errors: {result['errors']}")
    print(f"  Investigation: {investigation_id}")

    if result['published'] == 0:
        print("No files to process. Exiting.")
        await bus.close()
        await ledger.close()
        return

    # --- Phase 2: Pipeline routing (stay resident) ---
    router = PipelineRouter(
        bus=bus,
        ledger=ledger,
        investigation_id=investigation_id,
    )

    print(f"\nPipeline is running. Monitor at http://localhost:5173/ingestion")
    print("Waiting for pipeline to complete... (Ctrl+C to stop)")

    await router.start()

    check_interval = 5
    idle_checks = 0
    max_idle = 24  # 2 minutes

    try:
        while True:
            await asyncio.sleep(check_interval)
            stats = router.get_stats()
            processed = stats.get("processed", 0)
            errors = stats.get("errors", 0)

            elapsed_total = time.perf_counter() - t0
            rate = processed / max(elapsed_total, 0.1)
            print(f"[{elapsed_total:.0f}s] completed={processed} errors={errors} "
                  f"rate={rate:.1f}/s")

            if processed == 0:
                idle_checks += 1
            else:
                idle_checks = 0

            if idle_checks >= max_idle:
                print("Pipeline idle — no progress in 2 minutes. Stopping.")
                break

    except KeyboardInterrupt:
        print("\nStopping pipeline...")

    await router.stop()

    final_stats = router.get_stats()
    elapsed_total = time.perf_counter() - t0
    print(f"\nFinal stats after {elapsed_total:.0f}s:")
    print(json.dumps(final_stats, indent=2))

    await bus.close()
    await ledger.close()


if __name__ == "__main__":
    asyncio.run(main())
