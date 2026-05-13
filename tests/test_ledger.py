"""Tests for the PostgreSQL-backed distributed ingestion ledger.

Covers:
1. Table creation is idempotent
2. Upserting new files creates entries
3. Upserting unchanged files (same path+hash) is idempotent
4. Upserting changed files (same path, different hash) creates new entry
5. Claiming prevents double-claim (FOR UPDATE SKIP LOCKED)
6. Failed files enter retry queue with exponential backoff
7. Retried files can be re-claimed
8. Expired claims are released back to queued
9. Heartbeat extends claim expiry
10. Stage tracking (set/get/all_stages)
11. Idempotency via content hash (should_skip)
12. Stats reporting
13. Delete files cascade correctly
14. Compute file hash utility
15. Release claim marks file complete
16. Max retries exhausted -- file stays failed
17. set_stage_status raises on unknown file

Run::

    pytest tests/test_ledger.py -v
"""
from __future__ import annotations

import os
import sys
import uuid

import pytest

# Import ledger module directly to avoid the heavy __init__.py chain
# which pulls in qdrant, langchain, nats, etc.
_ledger_path = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "oracle", "ingestion",
)
if _ledger_path not in sys.path:
    sys.path.insert(0, _ledger_path)

from ledger import (  # noqa: E402
    IngestionLedger,
    LedgerEntry,
    StageRecord,
    FailedEntry,
    StageStatus,
    FileStatus,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _dsn() -> str:
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "oracle_secret")
    dbname = os.environ.get("POSTGRES_DB", "oracle")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "15432")
    return f"postgresql://{user}:{password}@{host}:{port}/{dbname}"


@pytest.fixture
def dsn():
    return _dsn()


@pytest.fixture
async def ledger(dsn):
    """Create and initialize a ledger, then drop all tables after."""
    ldb = IngestionLedger(dsn=dsn, claim_timeout=300)
    await ldb.initialize()
    yield ldb

    # Cleanup: drop all tables
    async with ldb._pool.connection() as conn:
        await conn.execute(
            "DROP TABLE IF EXISTS ledger_retry_queue CASCADE"
        )
        await conn.execute(
            "DROP TABLE IF EXISTS ledger_locks CASCADE"
        )
        await conn.execute(
            "DROP TABLE IF EXISTS ledger_stage_status CASCADE"
        )
        await conn.execute(
            "DROP TABLE IF EXISTS ingestion_ledger CASCADE"
        )
        await conn.execute(
            "DROP FUNCTION IF EXISTS update_ledger_updated_at() CASCADE"
        )
    await ldb.close()


# ---------------------------------------------------------------------------
# Test 1: Setup is idempotent
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_setup_idempotent(dsn):
    """Calling initialize() multiple times must not raise."""
    ldb = IngestionLedger(dsn=dsn, claim_timeout=300)
    await ldb.initialize()
    await ldb.initialize()  # second call
    await ldb.initialize()  # third call

    # Cleanup
    async with ldb._pool.connection() as conn:
        await conn.execute("DROP TABLE IF EXISTS ledger_retry_queue CASCADE")
        await conn.execute("DROP TABLE IF EXISTS ledger_locks CASCADE")
        await conn.execute("DROP TABLE IF EXISTS ledger_stage_status CASCADE")
        await conn.execute("DROP TABLE IF EXISTS ingestion_ledger CASCADE")
        await conn.execute("DROP FUNCTION IF EXISTS update_ledger_updated_at() CASCADE")
    await ldb.close()


# ---------------------------------------------------------------------------
# Test 2: Upserting new files
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_upsert_new_file(ledger):
    """A new file + hash combination creates a ledger entry."""
    fhash = "abc123"
    entry = await ledger.upsert_file(
        file_path="/corpus/test.md",
        file_hash=fhash,
        file_size=1024,
        file_type="text",
    )
    assert entry.file_path == "/corpus/test.md"
    assert entry.file_hash == fhash
    assert entry.status == "new"
    assert entry.retries == 0
    assert entry.max_retries == 3

    # Verify it can be looked up
    entry2 = await ledger.get_entry("/corpus/test.md")
    assert entry2 is not None
    assert entry2.id == entry.id


# ---------------------------------------------------------------------------
# Test 3: Upserting unchanged file (same path + hash) is idempotent
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_upsert_unchanged_file_idempotent(ledger):
    """Upserting the same path+hash does not create a duplicate."""
    fhash = "hash-unchanged"

    entry1 = await ledger.upsert_file(
        file_path="/corpus/unchanged.md",
        file_hash=fhash,
        file_size=500,
    )
    entry2 = await ledger.upsert_file(
        file_path="/corpus/unchanged.md",
        file_hash=fhash,
        file_size=500,
    )
    # Same row returned (same UUID)
    assert entry1.id == entry2.id

    # Only one row exists
    stats = await ledger.stats()
    assert stats["total_files"] == 1


# ---------------------------------------------------------------------------
# Test 4: Changed file (same path, different hash) -- new row
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_upsert_changed_file_new_row(ledger):
    """Same path but different hash creates a separate entry."""
    await ledger.upsert_file(
        file_path="/corpus/changed.md",
        file_hash="hash-v1",
        file_size=100,
    )
    entry2 = await ledger.upsert_file(
        file_path="/corpus/changed.md",
        file_hash="hash-v2",
        file_size=200,
    )
    # Different hash means different entry (UNIQUE is on path+hash)
    total = (await ledger.stats())["total_files"]
    assert total == 2
    assert entry2.file_hash == "hash-v2"
    assert entry2.file_size == 200


# ---------------------------------------------------------------------------
# Test 5: Claiming prevents double-claim
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_claim_prevents_double_claim(ledger):
    """Two workers cannot claim the same file simultaneously."""
    # Add 3 files
    for i in range(3):
        await ledger.upsert_file(
            file_path=f"/corpus/file{i}.md",
            file_hash=f"hash-{i}",
        )

    # Worker 1 claims 2 files
    claimed1 = await ledger.claim_pending(limit=2, worker_id="worker-1")
    assert len(claimed1) == 2

    # Worker 2 also tries to claim
    claimed2 = await ledger.claim_pending(limit=5, worker_id="worker-2")
    # Should get only the 1 remaining file
    assert len(claimed2) == 1

    # The claimed files should have IDs that don't overlap
    ids1 = {e.id for e in claimed1}
    ids2 = {e.id for e in claimed2}
    assert ids1.isdisjoint(ids2)


# ---------------------------------------------------------------------------
# Test 6: Failed files enter retry queue
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_failed_file_enters_retry_queue(ledger):
    """Marking a file as failed queues it for retry if retries < max."""
    await ledger.upsert_file(
        file_path="/corpus/fail.md",
        file_hash="hash-fail",
    )
    await ledger.claim_pending(limit=1, worker_id="worker-1")

    result = await ledger.mark_failed(
        file_path="/corpus/fail.md",
        error="Connection refused",
        worker_id="worker-1",
    )

    assert result is not None
    assert result.file_path == "/corpus/fail.md"
    assert result.last_error == "Connection refused"
    assert result.can_retry is True
    assert result.retries == 1

    # Entry should be in retry_pending status
    entry = await ledger.get_entry("/corpus/fail.md")
    assert entry.status == "retry_pending"
    assert entry.retries == 1


# ---------------------------------------------------------------------------
# Test 7: Retried files can be re-claimed
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_retry_queue_files_can_be_reclaimed(ledger):
    """Files in the retry queue with expired backoff can be claimed again."""
    await ledger.upsert_file(
        file_path="/corpus/retry.md",
        file_hash="hash-retry",
    )
    await ledger.claim_pending(limit=1, worker_id="worker-1")
    await ledger.mark_failed(
        file_path="/corpus/retry.md",
        error="timeout",
        worker_id="worker-1",
    )

    # Manually set retry_after to the past so it's immediately eligible
    async with ledger._pool.connection() as conn:
        await conn.execute(
            "UPDATE ledger_retry_queue SET retry_after = NOW() - interval '1 hour'"
        )

    # claim_pending should pick up retry_pending entries first
    claimed = await ledger.claim_pending(limit=1, worker_id="worker-2")
    assert len(claimed) == 1
    assert claimed[0].file_path == "/corpus/retry.md"


# ---------------------------------------------------------------------------
# Test 8: Expired claims released
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_release_expired_claims(ledger):
    """Claims past their expiry are released back to 'queued'."""
    await ledger.upsert_file(
        file_path="/corpus/expired.md",
        file_hash="hash-expired",
    )
    await ledger.claim_pending(limit=1, worker_id="worker-1")

    # Force the lock to be expired
    async with ledger._pool.connection() as conn:
        await conn.execute(
            "UPDATE ledger_locks SET expires_at = NOW() - interval '1 hour'"
        )

    released = await ledger.release_expired_claims()
    assert released == 1

    # File should be back to queued
    entry = await ledger.get_entry("/corpus/expired.md")
    assert entry.status == "queued"
    assert entry.worker_id is None


# ---------------------------------------------------------------------------
# Test 9: Heartbeat extends expiry
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_heartbeat_extends_expiry(ledger):
    """Calling heartbeat refreshes the lock expiry."""
    await ledger.upsert_file(
        file_path="/corpus/hb.md",
        file_hash="hash-hb",
    )
    await ledger.claim_pending(limit=1, worker_id="worker-1")

    count = await ledger.heartbeat(worker_id="worker-1")
    assert count == 1


# ---------------------------------------------------------------------------
# Test 10: Stage tracking
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stage_tracking(ledger):
    """Setting and getting stage statuses works."""
    await ledger.upsert_file(
        file_path="/corpus/stage.md",
        file_hash="hash-stage",
    )

    # Get initial stage status (should be pending)
    parse = await ledger.get_stage_status("/corpus/stage.md", "parse")
    assert parse is not None
    assert parse.status == "pending"

    # Set to running
    running = await ledger.set_stage_status(
        "/corpus/stage.md", "parse", "running", worker_id="worker-1",
    )
    assert running.status == "running"
    assert running.started_at is not None
    assert running.completed_at is None

    # Set to complete
    complete = await ledger.set_stage_status(
        "/corpus/stage.md", "parse", "complete",
        worker_id="worker-1", chunks_count=42,
    )
    assert complete.status == "complete"
    assert complete.completed_at is not None
    assert complete.chunks_count == 42

    # All stages should NOT be complete yet
    assert not await ledger.are_all_stages_complete("/corpus/stage.md")

    # Get all stages
    all_stages = await ledger.get_all_stages("/corpus/stage.md")
    assert "parse" in all_stages
    assert len(all_stages) == len(ledger.STAGES)

    # Mark remaining stages complete
    for stage in ledger.STAGES[1:]:
        await ledger.set_stage_status(
            "/corpus/stage.md", stage, "complete", worker_id="worker-1",
        )
    assert await ledger.are_all_stages_complete("/corpus/stage.md")


# ---------------------------------------------------------------------------
# Test 11: Idempotency via content hash (should_skip)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_should_skip_idempotent_hash(ledger):
    """A file with a hash already seen as complete should be skipped."""
    fhash = "skip-hash-test"
    await ledger.upsert_file(
        file_path="/corpus/skip.md",
        file_hash=fhash,
    )
    # Not complete yet
    assert not await ledger.should_skip(fhash)

    # Claim and complete
    await ledger.claim_pending(limit=1, worker_id="worker-1")
    await ledger.release_claim("/corpus/skip.md", "worker-1")

    # Now it should be skipped
    assert await ledger.should_skip(fhash)


# ---------------------------------------------------------------------------
# Test 12: Stats reporting
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stats_reporting(ledger):
    """stats() returns accurate aggregate counts."""
    # Add some files
    for i in range(5):
        await ledger.upsert_file(
            file_path=f"/corpus/stats{i}.md",
            file_hash=f"stats-{i}",
        )
    # Claim 2
    await ledger.claim_pending(limit=2, worker_id="worker-1")
    # Fail 1
    await ledger.claim_pending(limit=1, worker_id="worker-2")
    await ledger.mark_failed(
        file_path="/corpus/stats2.md",
        error="fail",
        worker_id="worker-2",
    )

    stats = await ledger.stats()
    assert stats["total_files"] == 5
    assert stats["active_claims"] >= 1


# ---------------------------------------------------------------------------
# Test 13: Delete cascades
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_delete_cascades(ledger):
    """Deleting a file removes all associated stage/lock/retry rows."""
    file_path = "/corpus/delete-me.md"
    await ledger.upsert_file(file_path=file_path, file_hash="hash-del")
    await ledger.claim_pending(limit=1, worker_id="worker-1")

    # Delete
    result = await ledger.delete_file(file_path)
    assert result is True

    # Entry should be gone
    entry = await ledger.get_entry(file_path)
    assert entry is None

    # Deleting a non-existent file returns False
    result2 = await ledger.delete_file("/corpus/nonexistent.md")
    assert result2 is False


# ---------------------------------------------------------------------------
# Test 14: compute_file_hash utility
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_compute_file_hash(ledger, tmp_path):
    """SHA-256 hash of file content."""
    f = tmp_path / "test.txt"
    f.write_text("hello world")
    h1 = ledger.compute_file_hash(str(f))
    assert len(h1) == 64  # SHA-256 hex is 64 chars

    h2 = ledger.compute_file_hash(str(f))
    assert h1 == h2  # Deterministic


# ---------------------------------------------------------------------------
# Test 15: Release claim marks file complete
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_release_claim_marks_complete(ledger):
    """Releasing a claim advances the file status to complete."""
    await ledger.upsert_file(
        file_path="/corpus/complete.md",
        file_hash="hash-complete",
    )
    await ledger.claim_pending(limit=1, worker_id="worker-1")

    entry = await ledger.get_entry("/corpus/complete.md")
    assert entry.status == "in_progress"

    await ledger.release_claim("/corpus/complete.md", "worker-1")

    entry2 = await ledger.get_entry("/corpus/complete.md")
    assert entry2.status == "complete"


# ---------------------------------------------------------------------------
# Test 16: Max retries exhausted -- file stays failed
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_max_retries_exhausted(ledger):
    """After max_retries is reached, failed files are not queued for retry."""
    file_path = "/corpus/max-retries.md"
    await ledger.upsert_file(
        file_path=file_path,
        file_hash="hash-max",
    )

    # Fail 4 times (max_retries default is 3)
    for i in range(4):
        if i > 0:
            # Reset retry_after so the file can be re-claimed
            async with ledger._pool.connection() as conn:
                await conn.execute(
                    "UPDATE ledger_retry_queue SET retry_after = NOW() - interval '1 hour'"
                )
        await ledger.claim_pending(limit=1, worker_id=f"worker-{i}")
        result = await ledger.mark_failed(
            file_path=file_path,
            error=f"fail-{i}",
            worker_id=f"worker-{i}",
        )

    # After 4 failures, retries=4 which exceeds max_retries=3
    entry = await ledger.get_entry(file_path)
    assert entry.retries == 4
    assert entry.status == "failed"  # stays failed, not retry_pending


# ---------------------------------------------------------------------------
# Test 17: set_stage_status raises on unknown file
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stage_status_unknown_file(ledger):
    """Setting stage status for a file not in the ledger raises ValueError."""
    with pytest.raises(ValueError, match="No ledger entry"):
        await ledger.set_stage_status(
            "/corpus/does-not-exist.md", "parse", "running"
        )
