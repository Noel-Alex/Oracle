"""
Epstein investigation corpus schema extension.

Adds typed entity node labels, specialized indexes, and evidence chain
artifacts required by the Epstein document corpus investigation workflows.
Entity sub-labels (Person, Organization, Flight, Event, LegalCase,
FinancialRecord, Location, Date) receive dedicated indexes for high-
cardinality query fields.  Evidence chain nodes (Finding, Hypothesis,
Contradiction) are indexed on their investigation-scoped identifiers
and status fields.

This migration is designed for FalkorDB-compatible Cypher, with each DDL
operation wrapped in try/except to gracefully handle pre-existing indexes
or label/type metadata that differs between RedisGraph and Neo4j backends.
"""

from __future__ import annotations

import structlog
from typing import Any, Dict, List

log = structlog.get_logger(__name__)

# ── Module-level metadata for the migration runner ────────────────────────────
MIGRATION_ID = "003_epstein_schema"
DEPENDS_ON: list[str] = []          # 002_add_investigation_artifacts does not exist yet
DESCRIPTION = (
    "Add typed entity node labels, specialized indexes, and evidence chain "
    "artifacts for Epstein investigation corpus"
)

# ── Forward Cypher statements (migration runner format) ──────────────────────
FORWARD: list[str] = [
    # -- Typed entity indexes (multi-label sub-types of Entity) -----------------
    "CREATE INDEX entity_type_name_epstein IF NOT EXISTS FOR (e:Entity) ON (e.entity_type, e.name)",

    # Person
    "CREATE INDEX person_name IF NOT EXISTS FOR (e:Person) ON (e.name)",

    # Organization
    "CREATE INDEX organization_name IF NOT EXISTS FOR (e:Organization) ON (e.name)",

    # Flight
    "CREATE INDEX flight_departure_time IF NOT EXISTS FOR (e:Flight) ON (e.departure_time)",

    # Event
    "CREATE INDEX event_date IF NOT EXISTS FOR (e:Event) ON (e.date)",

    # LegalCase
    "CREATE INDEX legalcase_case_number IF NOT EXISTS FOR (e:LegalCase) ON (e.case_number)",

    # FinancialRecord
    "CREATE INDEX financial_record_date IF NOT EXISTS FOR (e:FinancialRecord) ON (e.date)",

    # Location
    "CREATE INDEX location_name IF NOT EXISTS FOR (e:Location) ON (e.name)",

    # Date
    "CREATE INDEX date_value IF NOT EXISTS FOR (e:Date) ON (e.date_value)",

    # -- Evidence chain indexes --------------------------------------------------
    "CREATE INDEX finding_investigation_id IF NOT EXISTS FOR (f:Finding) ON (f.investigation_id)",
    "CREATE INDEX hypothesis_investigation_id IF NOT EXISTS FOR (h:Hypothesis) ON (h.investigation_id)",
    "CREATE INDEX contradiction_status IF NOT EXISTS FOR (c:Contradiction) ON (c.status)",
]

# ── Rollback Cypher statements (migration runner format) ─────────────────────
ROLLBACK: list[str] = [
    "DROP INDEX entity_type_name_epstein IF EXISTS",
    "DROP INDEX person_name IF EXISTS",
    "DROP INDEX organization_name IF EXISTS",
    "DROP INDEX flight_departure_time IF EXISTS",
    "DROP INDEX event_date IF EXISTS",
    "DROP INDEX legalcase_case_number IF EXISTS",
    "DROP INDEX financial_record_date IF EXISTS",
    "DROP INDEX location_name IF EXISTS",
    "DROP INDEX date_value IF EXISTS",
    "DROP INDEX finding_investigation_id IF EXISTS",
    "DROP INDEX hypothesis_investigation_id IF EXISTS",
    "DROP INDEX contradiction_status IF EXISTS",
]


# ── EpsteinSchemaMigration class (programmatic driver-based API) ──────────────


class EpsteinSchemaMigration:
    """Programmatic schema migration for Epstein investigation corpus indexes.

    This class provides driver-based `up` / `down` / `verify_indexes` methods
    that wrap each DDL statement in try/except, making them safe against
    pre-existing indexes and backend-specific label support differences
    (e.g. FalkorDB vs Neo4j 5.x).

    Attributes:
        migration_id: Unique identifier for this migration.
        description: Human-readable summary of what the migration does.
        depends_on: List of migration IDs that must be applied first.
    """

    def __init__(self) -> None:
        self.migration_id: str = MIGRATION_ID
        self.description: str = DESCRIPTION
        self.depends_on: list[str] = list(DEPENDS_ON)

    # -- Index definitions (authoritative list used by up / down / verify) ------

    @property
    def _typed_entity_indexes(self) -> list[tuple[str, str, list[str]]]:
        """Return (index_name, label, properties) tuples for entity sub-types."""
        return [
            # (index_name, label, [properties])
            ("entity_type_name_epstein", "Entity",            ["entity_type", "name"]),
            ("person_name",              "Person",            ["name"]),
            ("organization_name",        "Organization",      ["name"]),
            ("flight_departure_time",    "Flight",            ["departure_time"]),
            ("event_date",               "Event",             ["date"]),
            ("legalcase_case_number",    "LegalCase",         ["case_number"]),
            ("financial_record_date",    "FinancialRecord",   ["date"]),
            ("location_name",            "Location",          ["name"]),
            ("date_value",               "Date",              ["date_value"]),
        ]

    @property
    def _evidence_chain_indexes(self) -> list[tuple[str, str, list[str]]]:
        """Return (index_name, label, properties) tuples for evidence chain nodes."""
        return [
            ("finding_investigation_id",     "Finding",       ["investigation_id"]),
            ("hypothesis_investigation_id",  "Hypothesis",    ["investigation_id"]),
            ("contradiction_status",         "Contradiction", ["status"]),
        ]

    @property
    def _all_indexes(self) -> list[tuple[str, str, list[str]]]:
        """Union of all index definitions."""
        return self._typed_entity_indexes + self._evidence_chain_indexes

    # -- public API ------------------------------------------------------------

    def up(self, driver: Any) -> Dict[str, bool]:
        """Apply the migration: create all typed entity and evidence chain indexes.

        Each ``CREATE INDEX`` is wrapped in try/except so that pre-existing
        indexes and backend-specific label limitations do not cause a hard
        failure.

        Args:
            driver: A FalkorDB / Neo4j driver instance with a ``session()``
                    context manager that yields a session whose ``run(cypher)``
                    method executes the Cypher statement.

        Returns:
            Dict mapping each index name to a boolean indicating whether
            creation succeeded (True) or was skipped due to error (False).
        """
        log.info(
            "applying_epstein_schema",
            migration_id=self.migration_id,
            total_indexes=len(self._all_indexes),
        )
        results: Dict[str, bool] = {}
        created_count = 0
        skipped_count = 0

        for index_name, label, props in self._all_indexes:
            props_str = ", ".join(f"e.{p}" for p in props)
            cypher = (
                f"CREATE INDEX {index_name} IF NOT EXISTS "
                f"FOR (e:{label}) ON ({props_str})"
            )
            try:
                with driver.session() as sess:
                    sess.run(cypher)
                results[index_name] = True
                created_count += 1
                log.debug("index_created", index_name=index_name, label=label)
            except Exception as exc:
                results[index_name] = False
                skipped_count += 1
                log.warning(
                    "index_creation_skipped",
                    index_name=index_name,
                    label=label,
                    error=str(exc),
                )

        log.info(
            "epstein_schema_applied",
            created=created_count,
            skipped=skipped_count,
        )
        return results

    def down(self, driver: Any) -> Dict[str, bool]:
        """Roll back the migration: drop all indexes created by ``up()``.

        Each ``DROP INDEX`` is wrapped in try/except so that already-dropped
        or backend-unsupported indexes do not cause a hard failure.

        Args:
            driver: A FalkorDB / Neo4j driver instance.

        Returns:
            Dict mapping each index name to a boolean indicating whether
            the drop succeeded (True) or was skipped (False).
        """
        log.info(
            "rolling_back_epstein_schema",
            migration_id=self.migration_id,
            total_indexes=len(self._all_indexes),
        )
        results: Dict[str, bool] = {}
        dropped_count = 0
        skipped_count = 0

        for index_name, label, props in self._all_indexes:
            props_str = ", ".join(props)
            cypher = f"DROP INDEX ON :{label}({props_str})"
            try:
                with driver.session() as sess:
                    sess.run(cypher)
                results[index_name] = True
                dropped_count += 1
                log.debug("index_dropped", index_name=index_name, label=label)
            except Exception as exc:
                results[index_name] = False
                skipped_count += 1
                log.warning(
                    "index_drop_skipped",
                    index_name=index_name,
                    label=label,
                    error=str(exc),
                )

        log.info(
            "epstein_schema_rolled_back",
            dropped=dropped_count,
            skipped=skipped_count,
        )
        return results

    def verify_indexes(self, driver: Any) -> Dict[str, bool]:
        """Verify that all expected indexes exist in the database.

        Queries the database's index catalog and checks each expected index
        name against the list of currently active indexes.

        Args:
            driver: A FalkorDB / Neo4j driver instance.

        Returns:
            Dict mapping each expected index name to a boolean indicating
            whether it currently exists in the database.
        """
        log.info("verifying_epstein_schema_indexes", count=len(self._all_indexes))

        try:
            with driver.session() as sess:
                # ``CALL db.indexes()`` returns columns: type, label, properties,
                # language, stopwords, entitytype, status, info (FalkorDB /
                # RedisGraph).  Neo4j 5.x uses ``SHOW INDEXES`` -- we try both.
                try:
                    result = sess.run("CALL db.indexes()")
                except Exception:
                    result = sess.run("SHOW INDEXES")

                rows = list(result)
        except Exception as exc:
            log.error("index_verification_query_failed", error=str(exc))
            return {name: False for name, _, _ in self._all_indexes}

        # Normalise: collect the set of labels+properties that have indexes.
        # The index catalog returned by CALL db.indexes() has columns that
        # vary by backend.  We extract label and property info heuristically.
        existing: set[str] = set()
        for row in rows:
            row_dict = _row_to_dict(row)
            label = row_dict.get("label", "")
            props = row_dict.get("properties", "")
            # Normalise properties: strip whitespace, sort for consistent matching
            if isinstance(props, list):
                norm_props = ", ".join(sorted(str(p) for p in props))
            elif isinstance(props, str):
                norm_props = ", ".join(sorted(p.strip() for p in props.split(",")))
            else:
                norm_props = str(props)
            existing.add(f"{label}:({norm_props})")

        results: Dict[str, bool] = {}
        for index_name, label, props in self._all_indexes:
            norm_props = ", ".join(sorted(props))
            key = f"{label}:({norm_props})"
            exists = key in existing
            results[index_name] = exists
            log.debug(
                "index_verified",
                index_name=index_name,
                exists=exists,
                lookup_key=key,
            )

        present = sum(1 for v in results.values() if v)
        log.info(
            "epstein_schema_verification_complete",
            expected=len(self._all_indexes),
            present=present,
            missing=len(self._all_indexes) - present,
        )
        return results


# ── Helpers ───────────────────────────────────────────────────────────────────


def _row_to_dict(row: Any) -> Dict[str, Any]:
    """Normalise a Cypher result row into a plain dict.

    Handles both Neo4j ``Record`` objects (which have ``.data()`` or
    ``.items()``) and FalkorDB / RedisGraph result rows (which may be
    dicts or lists).
    """
    if isinstance(row, dict):
        return row
    if hasattr(row, "data"):
        return dict(row.data())
    if hasattr(row, "items"):
        return dict(row.items())
    if hasattr(row, "_properties"):
        return dict(row._properties)
    # Last resort: treat as mapping of column name -> value via index
    try:
        return {row.keys()[i]: row.values()[i] for i in range(len(row.keys()))}  # type: ignore[attr-defined]
    except (AttributeError, TypeError):
        log.warning("unrecognised_row_type", type=str(type(row)))
        return {}


# ── Convenience helpers for migration runner compatibility ────────────────────


def forward_queries() -> list[str]:
    """Return the list of DDL statements for the forward migration."""
    return FORWARD


def rollback_queries() -> list[str]:
    """Return the list of DDL statements for the rollback."""
    return ROLLBACK


# ── Module-level migration registry ───────────────────────────────────────────
MIGRATIONS: list[EpsteinSchemaMigration] = [EpsteinSchemaMigration()]
