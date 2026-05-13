"""
oracle.migrations.migration_runner -- Neo4j schema migration runner.

Discovers migration modules in oracle/migrations/ (files matching
<version>_<name>.py with MIGRATION_ID, FORWARD, ROLLBACK attributes),
tracks applied migrations in a _MigrationHistory node type inside Neo4j,
and executes Cypher forward / rollback statements via the official driver.

Key design decisions:
- Idempotent: all statements use IF NOT EXISTS / IF EXISTS so re-running
  a completed migration is safe.
- Transaction-per-statement: each Cypher statement runs in its own implicit
  transaction so a single failure doesn't roll back earlier successful
  constraint/index creations (Neo4j allows this; DDL statements are
  auto-committed individually anyway).
- Migration history is stored in a hidden _MigrationHistory node so it
  survives ROLLBACK of all user-facing constraints/indexes.

Usage:
    from oracle.migrations.migration_runner import MigrationRunner
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASS))
    runner = MigrationRunner(driver)
    runner.run_all()           # apply all pending migrations
    runner.rollback_all()      # roll back every applied migration
    runner.rollback_latest()   # roll back the most recent one
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from neo4j import Driver, Session, Transaction

log = logging.getLogger(__name__)

# ── constants ───────────────────────────────────────────────────────────────
HISTORY_LABEL = "_MigrationHistory"
MIGRATIONS_DIR = Path(__file__).resolve().parent


# ── data classes ────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Migration:
    """A single migration module."""

    migration_id: str
    description: str = ""
    depends_on: list[str] = field(default_factory=list)
    forward_queries: list[str] = field(default_factory=list)
    rollback_queries: list[str] = field(default_factory=list)


@dataclass
class MigrationResult:
    """Outcome of a single migration execution."""

    migration_id: str
    ok: bool
    error: str | None = None
    queries_executed: int = 0


# ── MigrationRunner ─────────────────────────────────────────────────────────
class MigrationRunner:
    """Discover, track, and apply Neo4j schema migrations."""

    def __init__(self, driver: Driver, migrations_dir: Path | None = None):
        self.driver = driver
        self.migrations_dir = migrations_dir or MIGRATIONS_DIR
        self._migrations: list[Migration] = []
        self._ensure_history_label()

    # -- public API ----------------------------------------------------------

    def run_all(self) -> list[MigrationResult]:
        """Apply every pending migration in dependency order."""
        results: list[MigrationResult] = []
        for mig in self._sorted_migrations():
            if self._is_applied(mig.migration_id):
                log.info("Migration %s already applied – skipping", mig.migration_id)
                continue
            result = self._run_forward(mig)
            results.append(result)
            if not result.ok:
                log.error("Migration %s failed; stopping.", mig.migration_id)
                break
        return results

    def rollback_latest(self) -> MigrationResult | None:
        """Roll back the most recently applied migration."""
        applied = self._get_applied_ids()
        if not applied:
            log.info("No migrations applied – nothing to roll back.")
            return None
        # _get_applied_ids returns newest first
        latest_id = applied[0]
        mig = self._find_by_id(latest_id)
        if mig is None:
            return MigrationResult(
                migration_id=latest_id,
                ok=False,
                error=f"Migration module for {latest_id} not found on disk",
            )
        return self._run_rollback(mig)

    def rollback_all(self) -> list[MigrationResult]:
        """Roll back every applied migration in reverse order."""
        results: list[MigrationResult] = []
        while True:
            r = self.rollback_latest()
            if r is None:
                break
            results.append(r)
            if not r.ok:
                break
        return results

    def status(self) -> list[tuple[str, bool]]:
        """Return list of (migration_id, is_applied) sorted by id."""
        applied = set(self._get_applied_ids())
        return [
            (m.migration_id, m.migration_id in applied)
            for m in self._sorted_migrations()
        ]

    # -- internal: discovery -------------------------------------------------

    def _load_migrations_on_disk(self) -> list[Migration]:
        """Scan migrations dir for Python modules that define MIGRATION_ID."""
        migrations: list[Migration] = []
        for pyfile in sorted(self.migrations_dir.glob("*.py")):
            if pyfile.name.startswith("_"):
                continue
            mod = self._load_module(pyfile.stem, pyfile)
            mig_id = getattr(mod, "MIGRATION_ID", None)
            if mig_id is None:
                continue
            desc = getattr(mod, "DESCRIPTION", "")
            depends = getattr(mod, "DEPENDS_ON", [])

            fw = getattr(mod, "FORWARD", [])
            rb = getattr(mod, "ROLLBACK", [])

            migrations.append(
                Migration(
                    migration_id=mig_id,
                    description=desc,
                    depends_on=depends,
                    forward_queries=list(fw),
                    rollback_queries=list(rb),
                )
            )
        self._migrations = migrations
        return migrations

    def _sorted_migrations(self) -> list[Migration]:
        if not self._migrations:
            self._load_migrations_on_disk()

        # Simple topological sort (works for DAG without cycles)
        ordered: list[Migration] = []
        visited: set[str] = set()

        def _visit(mig: Migration) -> None:
            if mig.migration_id in visited:
                return
            for dep in mig.depends_on:
                dep_mig = self._find_by_id(dep)
                if dep_mig is None:
                    raise RuntimeError(
                        f"Migration {mig.migration_id} depends on unknown {dep}"
                    )
                _visit(dep_mig)
            visited.add(mig.migration_id)
            ordered.append(mig)

        for m in self._migrations:
            _visit(m)
        return ordered

    # -- internal: execution -------------------------------------------------

    def _run_forward(self, mig: Migration) -> MigrationResult:
        log.info("Applying migration %s (%d queries)", mig.migration_id, len(mig.forward_queries))
        with self.driver.session(database="neo4j") as sess:
            try:
                for idx, cypher in enumerate(mig.forward_queries, 1):
                    log.debug("  [%d/%d] %s", idx, len(mig.forward_queries), cypher[:120])
                    sess.run(cypher)
                self._mark_applied(sess, mig.migration_id, mig.description)
            except Exception as exc:
                return MigrationResult(
                    migration_id=mig.migration_id, ok=False, error=str(exc)
                )
        log.info("Migration %s applied successfully.", mig.migration_id)
        return MigrationResult(
            migration_id=mig.migration_id, ok=True, queries_executed=len(mig.forward_queries)
        )

    def _run_rollback(self, mig: Migration) -> MigrationResult:
        log.info("Rolling back migration %s (%d queries)", mig.migration_id, len(mig.rollback_queries))
        with self.driver.session(database="neo4j") as sess:
            try:
                for cypher in mig.rollback_queries:
                    sess.run(cypher)
                self._mark_rolled_back(sess, mig.migration_id)
            except Exception as exc:
                return MigrationResult(
                    migration_id=mig.migration_id, ok=False, error=str(exc)
                )
        log.info("Migration %s rolled back.", mig.migration_id)
        return MigrationResult(
            migration_id=mig.migration_id, ok=True, queries_executed=len(mig.rollback_queries)
        )

    # -- internal: history tracking ------------------------------------------

    def _ensure_history_label(self) -> None:
        """Create internal unique constraint on _MigrationHistory."""
        with self.driver.session(database="neo4j") as sess:
            sess.run(
                "CREATE CONSTRAINT migration_history_id IF NOT EXISTS "
                f"FOR (h:{HISTORY_LABEL}) REQUIRE h.migration_id IS UNIQUE"
            )

    def _is_applied(self, migration_id: str) -> bool:
        with self.driver.session(database="neo4j") as sess:
            record = sess.run(
                f"MATCH (h:{HISTORY_LABEL} {{migration_id: $id}}) RETURN count(h) as cnt",
                id=migration_id,
            ).single()
            return record is not None and record["cnt"] > 0

    def _get_applied_ids(self) -> list[str]:
        """Return applied migration IDs sorted by applied_at descending."""
        with self.driver.session(database="neo4j") as sess:
            result = sess.run(
                f"MATCH (h:{HISTORY_LABEL}) "
                "RETURN h.migration_id AS id, h.applied_at AS ts "
                "ORDER BY ts DESC"
            )
            return [row["id"] for row in result]

    def _mark_applied(self, sess: Session, migration_id: str, description: str) -> None:
        sess.run(
            f"MERGE (h:{HISTORY_LABEL} {{migration_id: $id}}) "
            "SET h.description = $desc, h.applied_at = timestamp(), "
            "    h.status = 'applied'",
            id=migration_id,
            desc=description,
        )

    def _mark_rolled_back(self, sess: Session, migration_id: str) -> None:
        sess.run(
            f"MATCH (h:{HISTORY_LABEL} {{migration_id: $id}}) DELETE h",
            id=migration_id,
        )

    # -- internal: helpers ---------------------------------------------------

    def _find_by_id(self, migration_id: str) -> Migration | None:
        if not self._migrations:
            self._load_migrations_on_disk()
        for m in self._migrations:
            if m.migration_id == migration_id:
                return m
        return None

    @staticmethod
    def _load_module(name: str, filepath: Path):
        spec = importlib.util.spec_from_file_location(name, filepath)
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not load module {name} from {filepath}")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
