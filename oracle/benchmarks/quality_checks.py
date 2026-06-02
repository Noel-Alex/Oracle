"""
Quality verification tests for ORACLE knowledge graph and ingestion pipeline.

Checks cover:
- Entity classification accuracy (GLiNER label → graph node type)
- Entity resolution deduplication (merge duplicates, keep distincts separate)
- Relationship inference precision (pattern-based false-positive detection)
- Graph write idempotency (MERGE replay produces same state)
- Provenance chain integrity (Claim → Evidence → Chunk → Document)
- Typed entity completeness (every entity has graph_label)
- Profile consistency (profiles produce consistent entity types)

All tests are offline — no database, LLM, or network calls required.

Module API
----------
QualityChecker -- test harness for pipeline quality verification
  - test_entity_classification_accuracy(entities)       -> QualityReport
  - test_entity_resolution_dedup(entities)              -> QualityReport
  - test_relationship_inference_precision(chunk)        -> QualityReport
  - test_graph_write_idempotency()                      -> QualityReport
  - test_provenance_chain_integrity()                   -> QualityReport
  - test_typed_entity_completeness(entities)            -> QualityReport
  - test_profile_consistency()                          -> QualityReport
  - run_all()                                           -> List[QualityReport]
  - report_json()                                       -> str

QualityReport -- dataclass with test_name, passed, warnings, errors, metrics
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------


@dataclass
class QualityReport:
    """Result of a single quality check.

    Attributes:
        test_name: Human-readable name of the test.
        passed: Whether the test passed or failed.
        warnings: Non-fatal issues discovered during the test.
        errors: Fatal issues that caused test failure.
        metrics: Arbitrary key-value measurements collected during the test.
    """

    test_name: str
    passed: bool
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    metrics: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for JSON output."""
        return {
            "test_name": self.test_name,
            "passed": self.passed,
            "warnings": self.warnings,
            "errors": self.errors,
            "metrics": self.metrics,
        }

    def add_warning(self, msg: str) -> None:
        self.warnings.append(msg)

    def add_error(self, msg: str) -> None:
        self.errors.append(msg)
        self.passed = False

    def set_metric(self, key: str, value: Any) -> None:
        self.metrics[key] = value

    def __str__(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        lines = [f"[{status}] {self.test_name}"]
        for w in self.warnings:
            lines.append(f"  WARNING: {w}")
        for e in self.errors:
            lines.append(f"  ERROR: {e}")
        if self.metrics:
            lines.append(f"  metrics: {json.dumps(self.metrics, default=str)}")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Sample test data — entity classification
# ---------------------------------------------------------------------------

# Predefined test set mapping raw GLiNER entities to expected graph labels.
# Each entry: (entity_dict, chunk_text, expected_graph_label, expected_subtype)
CLASSIFICATION_TEST_SET: List[Tuple[Dict[str, Any], str, str, Optional[str]]] = [
    # ── Person ────────────────────────────────────────────────────────────
    (
        {"name": "Jeffrey Epstein", "entity_type": "person", "confidence": 0.92},
        "Jeffrey Epstein was a financier.",
        "Person",
        None,  # role defaults to "other" (sentinel, not an explicit subtype)
    ),
    (
        {"name": "Ghislaine Maxwell", "entity_type": "person", "confidence": 0.88},
        "Ghislaine Maxwell accompanied him on the flight.",
        "Person",
        None,
    ),
    # ── Organization ──────────────────────────────────────────────────────
    (
        {"name": "Deutsche Bank", "entity_type": "organization", "confidence": 0.90},
        "Deutsche Bank transferred funds to the account.",
        "Organization",
        "bank",
    ),
    (
        {"name": "U.S. Department of Justice", "entity_type": "organization", "confidence": 0.87},
        "The Department of Justice filed a motion.",
        "Organization",
        "government_agency",
    ),
    (
        {"name": "Acme Consulting LLP", "entity_type": "organization", "confidence": 0.80},
        "Acme Consulting LLP provided legal counsel.",
        "Organization",
        "law_firm",
    ),
    (
        {"name": "Epstein Foundation", "entity_type": "organization", "confidence": 0.78},
        "The Epstein Foundation donated to the charity.",
        "Organization",
        "charity",
    ),
    (
        {"name": "Zorro Holdings Inc.", "entity_type": "organization", "confidence": 0.75},
        "Zorro Holdings Inc. was incorporated in Delaware.",
        "Organization",
        "shell_company",
    ),
    (
        {"name": "Generic Co", "entity_type": "organization", "confidence": 0.72},
        "Generic Co provided services.",
        "Organization",
        None,  # could be shell_company or other — pass either
    ),
    # ── Location ──────────────────────────────────────────────────────────
    (
        {"name": "Little St. James Island", "entity_type": "location", "confidence": 0.93},
        "The party was held on Little St. James Island.",
        "Location",
        "island",
    ),
    (
        {"name": "Teterboro Airport", "entity_type": "location", "confidence": 0.91},
        "The flight departed from Teterboro Airport.",
        "Location",
        "facility",
    ),
    (
        {"name": "Paris", "entity_type": "location", "confidence": 0.89},
        "They flew to Paris.",
        "Location",
        None,  # loc_type defaults to "generic" (sentinel, not an explicit subtype)
    ),
    (
        {"name": "Manhattan Federal Courthouse", "entity_type": "facility", "confidence": 0.85},
        "The hearing was at the Manhattan Federal Courthouse.",
        "Location",
        "facility",
    ),
    # ── Event ─────────────────────────────────────────────────────────────
    (
        {"name": "Deposition of John Doe", "entity_type": "event", "confidence": 0.84},
        "The deposition of John Doe lasted three hours.",
        "Event",
        "deposition",
    ),
    (
        {"name": "Settlement Agreement", "entity_type": "event", "confidence": 0.82},
        "The settlement agreement was signed in 2008.",
        "Event",
        "settlement",
    ),
    (
        {"name": "Board Meeting", "entity_type": "event", "confidence": 0.78},
        "The board meeting was scheduled for Tuesday.",
        "Event",
        "meeting",
    ),
    # ── Money ─────────────────────────────────────────────────────────────
    (
        {"name": "$500,000", "entity_type": "money", "confidence": 0.95},
        "A payment of $500,000 was made.",
        "FinancialRecord",
        None,
    ),
    (
        {"name": "10,000 USD", "entity_type": "money", "confidence": 0.92},
        "He transferred 10,000 USD to the account.",
        "FinancialRecord",
        None,
    ),
    # ── Date ──────────────────────────────────────────────────────────────
    (
        {"name": "2008-03-15", "entity_type": "date", "confidence": 0.94},
        "The document was dated 2008-03-15.",
        "Date",
        None,
    ),
    (
        {"name": "March 15, 2008", "entity_type": "date", "confidence": 0.90},
        "March 15, 2008 was the filing date.",
        "Date",
        None,
    ),
    # ── Law → LegalCase ───────────────────────────────────────────────────
    (
        {"name": "08-1234-CV", "entity_type": "law", "confidence": 0.88},
        "Case 08-1234-CV was filed in the Southern District.",
        "LegalCase",
        None,
    ),
    (
        {"name": "2:09-cv-00023", "entity_type": "law", "confidence": 0.86},
        "Case 2:09-cv-00023 concerns the conspiracy charge.",
        "LegalCase",
        None,
    ),
    # ── Edge cases ────────────────────────────────────────────────────────
    (
        {"name": "Some Unclassifiable Thing", "entity_type": "unknown_type", "confidence": 0.3},
        "Some unclassifiable thing was mentioned.",
        "Entity",
        None,
    ),
    (
        {"name": "", "entity_type": "person", "confidence": 0.5},
        "",
        "Entity",  # empty name → fallback
        None,
    ),
    (
        {"name": "AI Research", "entity_type": "product", "confidence": 0.6},
        "AI Research was discussed at the conference.",
        "Entity",
        None,
    ),
]


# ---------------------------------------------------------------------------
# QualityChecker
# ---------------------------------------------------------------------------


class QualityChecker:
    """Quality verification harness for ORACLE ingestion pipeline.

    Runs offline checks against entity classification, entity resolution,
    relationship inference, graph write idempotency, provenance chain
    integrity, typed entity completeness, and profile consistency.

    Usage::

        checker = QualityChecker()
        reports = checker.run_all()
        print(checker.report_json(indent=2))

    Individual tests can be run with their specific methods::

        report = checker.test_entity_classification_accuracy([])
        report = checker.test_provenance_chain_integrity()
    """

    def __init__(self):
        self._reports: List[QualityReport] = []

    # ── Test 1: Entity classification accuracy ───────────────────────────

    def test_entity_classification_accuracy(
        self,
        entities: Optional[List[Dict[str, Any]]] = None,
    ) -> QualityReport:
        """Verify entity_classifier maps GLiNER labels to correct graph labels.

        Uses a predefined test set of (entity, chunk_text, expected_label,
        expected_subtype) tuples.  When ``entities`` is provided, those
        additional entities are also checked against the classifier.

        Args:
            entities: Optional list of additional entity dicts to classify
                and validate.  Each should have keys that classify_entity
                understands (name/text, entity_type/type, confidence).

        Returns:
            QualityReport with per-entry classification accuracy metrics.
        """
        from oracle.ingestion.entity_classifier import classify_entity, classify_entities_batch

        report = QualityReport(
            test_name="test_entity_classification_accuracy",
            passed=True,
        )
        start = time.monotonic()

        total = 0
        correct_label = 0
        correct_subtype = 0
        skipped = 0
        per_entry: List[Dict[str, Any]] = []

        # Test predefined set
        for entry, chunk_text, expected_label, expected_subtype in CLASSIFICATION_TEST_SET:
            total += 1
            try:
                result = classify_entity(dict(entry), chunk_text=chunk_text)
                actual_label = result.get("graph_label", "")
                actual_subtype = self._extract_subtype(result)

                label_ok = actual_label == expected_label
                subtype_ok = (
                    expected_subtype is None
                    or actual_subtype == expected_subtype
                    or (expected_subtype == "facility" and actual_label == "Location")
                )

                if label_ok:
                    correct_label += 1
                if subtype_ok:
                    correct_subtype += 1

                per_entry.append({
                    "entity_name": entry.get("name", entry.get("text", "")),
                    "entity_type": entry.get("entity_type", entry.get("type", "")),
                    "expected_label": expected_label,
                    "actual_label": actual_label,
                    "label_match": label_ok,
                    "expected_subtype": expected_subtype,
                    "actual_subtype": actual_subtype,
                    "subtype_match": subtype_ok,
                })

                if not label_ok:
                    report.add_error(
                        f"Label mismatch for '{entry.get('name', '')}': "
                        f"expected={expected_label}, actual={actual_label}"
                    )
                elif not subtype_ok:
                    report.add_warning(
                        f"Subtype mismatch for '{entry.get('name', '')}': "
                        f"expected={expected_subtype}, actual={actual_subtype}"
                    )
            except Exception as exc:
                skipped += 1
                report.add_error(f"Classification failed for {entry.get('name', '')}: {exc}")

        # Test additional entities if provided
        if entities:
            try:
                chunk_texts = {
                    e.get("chunk_id", ""): e.get("chunk_text", "")
                    for e in entities
                }
                batch = classify_entities_batch(entities, chunk_texts=chunk_texts)
                for ent in batch:
                    gl = ent.get("graph_label")
                    if gl is None or gl == "":
                        report.add_warning(
                            f"Entity '{ent.get('name', '')}' has empty graph_label"
                        )
            except Exception as exc:
                report.add_error(f"Batch classification failed: {exc}")

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("total_test_entries", total)
        report.set_metric("correct_label_count", correct_label)
        report.set_metric("correct_subtype_count", correct_subtype)
        report.set_metric("skipped_due_to_error", skipped)
        report.set_metric("label_accuracy_pct", round(correct_label / max(total, 1) * 100, 1))
        report.set_metric("subtype_accuracy_pct", round(correct_subtype / max(total, 1) * 100, 1))
        report.set_metric("elapsed_ms", round(elapsed, 2))
        report.set_metric("per_entry", per_entry)
        report.set_metric("test_set_size", len(CLASSIFICATION_TEST_SET))

        if skipped > total * 0.1:
            report.add_error(f"Too many classification failures: {skipped}/{total} skipped")
        if correct_label / max(total, 1) < 0.90:
            report.add_error(
                f"Label accuracy below 90%: {correct_label}/{total}"
            )

        logger.info(
            "classification_accuracy_test_complete",
            total=total,
            correct_label=correct_label,
            correct_subtype=correct_subtype,
            label_accuracy_pct=report.metrics.get("label_accuracy_pct"),
        )

        return report

    # ── Test 2: Entity resolution dedup ──────────────────────────────────

    def test_entity_resolution_dedup(
        self,
        entities: Optional[List[Dict[str, Any]]] = None,
    ) -> QualityReport:
        """Verify EntityResolver merges duplicates and keeps distinct entities separate.

        Creates a controlled set of entities including known duplicates
        (same name, different chunk) and known distincts (different names).
        Validates that the resolver correctly merges duplicates and does
        NOT merge truly distinct entities.

        Args:
            entities: Optional additional entities to include in the
                resolution test.  Merged with the predefined test set.

        Returns:
            QualityReport with dedup precision/recall metrics.
        """
        from oracle.ingestion.entity_resolution import EntityResolver

        report = QualityReport(
            test_name="test_entity_resolution_dedup",
            passed=True,
        )
        start = time.monotonic()

        # Build controlled test set
        test_entities = [
            # Duplicate pair: same person, different chunks
            {"name": "Jeffrey Epstein", "entity_type": "Person", "chunk_id": "c1",
             "document_id": "doc_a", "confidence": 0.95, "start_position": 0, "end_position": 16},
            {"name": "Jeffrey Epstein", "entity_type": "Person", "chunk_id": "c2",
             "document_id": "doc_a", "confidence": 0.90, "start_position": 100, "end_position": 116},
            # Distinct person
            {"name": "Ghislaine Maxwell", "entity_type": "Person", "chunk_id": "c3",
             "document_id": "doc_a", "confidence": 0.92, "start_position": 200, "end_position": 218},
            # Duplicate triple: same organization
            {"name": "Acme Corp", "entity_type": "Organization", "chunk_id": "c1",
             "document_id": "doc_a", "confidence": 0.85, "start_position": 50, "end_position": 59},
            {"name": "Acme Corp", "entity_type": "Organization", "chunk_id": "c4",
             "document_id": "doc_b", "confidence": 0.82, "start_position": 10, "end_position": 19},
            {"name": "Acme Corp", "entity_type": "Organization", "chunk_id": "c5",
             "document_id": "doc_b", "confidence": 0.80, "start_position": 300, "end_position": 309},
            # Distinct organization
            {"name": "Deutsche Bank", "entity_type": "Organization", "chunk_id": "c6",
             "document_id": "doc_a", "confidence": 0.88, "start_position": 400, "end_position": 414},
        ]

        if entities:
            test_entities.extend(entities)

        try:
            resolver = EntityResolver()
            result = resolver.resolve(test_entities)
            canonical_entities = result.entities

            # Expected: 4 canonical entities (Epstein, Maxwell, Acme, Deutsche)
            input_count = len(test_entities)
            canonical_count = result.canonical_count
            dedup_ratio = result.stats.get("deduplication_ratio", 0)

            # Verify Jeffrey Epstein was deduplicated
            epstein_entities = [
                e for e in canonical_entities
                if "epstein" in e.canonical_name.lower()
            ]
            maxwell_entities = [
                e for e in canonical_entities
                if "maxwell" in e.canonical_name.lower()
            ]

            epstein_ok = len(epstein_entities) == 1
            maxwell_ok = len(maxwell_entities) == 1
            distinct_ok = (
                epstein_entities
                and maxwell_entities
                and epstein_entities[0].canonical_id != maxwell_entities[0].canonical_id
            )

            # Source count for Epstein should be 2 (merged)
            epstein_sources = len(epstein_entities[0].sources) if epstein_entities else 0

            report.set_metric("input_entities", input_count)
            report.set_metric("canonical_entities", canonical_count)
            report.set_metric("expected_canonical_count", 4)
            report.set_metric("deduplication_ratio", dedup_ratio)
            report.set_metric("epstein_sources", epstein_sources)
            report.set_metric("epstein_sources_expected", 2)
            report.set_metric("resolution_log_entries", len(result.resolution_log))

            if not epstein_ok:
                report.add_error(
                    f"Jeffrey Epstein not correctly deduped: "
                    f"found {len(epstein_entities)} canonical entities, expected 1"
                )
            if epstein_sources != 2:
                report.add_error(
                    f"Epstein source count wrong: {epstein_sources}, expected 2"
                )
            if not distinct_ok:
                report.add_error(
                    "Epstein and Maxwell should be distinct canonical entities"
                )
            if canonical_count != 4:
                report.add_warning(
                    f"Canonical count {canonical_count} != expected 4"
                )

            # Check for false merges: Maxwell should NOT be merged with Epstein
            for ce in canonical_entities:
                names_in_group = {s.original_text.lower() for s in ce.sources}
                if "jeffrey epstein" in names_in_group and "ghislaine maxwell" in names_in_group:
                    report.add_error(
                        f"FALSE MERGE: Epstein and Maxwell merged into '{ce.canonical_name}'"
                    )

        except Exception as exc:
            report.add_error(f"Entity resolution failed: {exc}")

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("elapsed_ms", round(elapsed, 2))

        logger.info(
            "entity_resolution_dedup_test_complete",
            passed=report.passed,
            canonical_count=report.metrics.get("canonical_entities"),
        )

        return report

    # ── Test 3: Relationship inference precision ─────────────────────────

    def test_relationship_inference_precision(
        self,
        chunk: Optional[Dict[str, Any]] = None,
    ) -> QualityReport:
        """Verify relationship_inference does not create false positives.

        Tests the pattern-based engine against carefully constructed chunks:
        - Chunks where two entities co-occur but have NO semantic relationship
        - Chunks with clear typed relationships (should fire)
        - Chunks with ambiguous co-occurrence (should fall back to generic)

        Args:
            chunk: Optional dict with 'entities', 'text', 'chunk_id' keys
                for testing a specific chunk.

        Returns:
            QualityReport with precision metrics.
        """
        from oracle.ingestion.relationship_inference import (
            RelationshipInferenceEngine,
            RelationshipInferenceResult,
        )

        report = QualityReport(
            test_name="test_relationship_inference_precision",
            passed=True,
        )
        start = time.monotonic()
        engine = RelationshipInferenceEngine()

        false_positives = 0
        correct_typed = 0
        correct_generic = 0
        total_tests = 0

        # ── Negative test: unrelated co-occurrence ─────────────────
        total_tests += 1
        # Two people mentioned in the same chunk but with no semantic connection
        neg_entities = [
            {"name": "Alice", "type": "person", "graph_label": "Person", "chunk_id": "neg1"},
            {"name": "Bob", "type": "person", "graph_label": "Person", "chunk_id": "neg1"},
        ]
        neg_text = "Alice reviewed the quarterly report. Bob updated the inventory spreadsheet."
        result = engine.infer_all_from_chunk(neg_entities, neg_text, "neg1")
        typed_types = [r.get("relationship_type", "") for r in result.typed_relationships]

        # With neutral text, no strong pattern should fire — generic fallback is acceptable
        if len(result.typed_relationships) > 0:
            report.add_warning(
                f"Negative test: typed relationships fired on unrelated entities: {typed_types}"
            )
            false_positives += len(result.typed_relationships)
        else:
            correct_generic += 1

        # ── Negative test: empty text ──────────────────────────────
        total_tests += 1
        result = engine.infer_all_from_chunk(neg_entities, "", "neg2")
        if len(result.typed_relationships) > 0:
            report.add_warning("Negative test: typed relationships on empty text")
            false_positives += len(result.typed_relationships)
        else:
            correct_generic += 1

        # ── Negative test: single entity ───────────────────────────
        total_tests += 1
        single = [
            {"name": "Alice", "type": "person", "graph_label": "Person", "chunk_id": "neg3"},
        ]
        rels = engine.infer_relationships(single, "Alice went to the store.", "neg3")
        if len(rels) > 0:
            report.add_warning("Negative test: relationships on single entity")
            false_positives += len(rels)
        else:
            correct_generic += 1

        # ── Positive test: VISITED pattern ─────────────────────────
        total_tests += 1
        pos_entities = [
            {"name": "Jane Doe", "type": "person", "graph_label": "Person", "chunk_id": "pos1"},
            {"name": "New York", "type": "location", "graph_label": "Location", "chunk_id": "pos1"},
        ]
        pos_text = "Jane Doe visited New York for a business meeting."
        result = engine.infer_all_from_chunk(pos_entities, pos_text, "pos1")
        rel_types = [r["relationship_type"] for r in result.typed_relationships]
        if "VISITED" in rel_types:
            correct_typed += 1
        else:
            report.add_error(
                f"Positive test: expected VISITED in typed relationships, got {rel_types}"
            )

        # ── Positive test: TESTIFIED_AT pattern ────────────────────
        total_tests += 1
        pos2_entities = [
            {"name": "Witness A", "type": "person", "graph_label": "Person", "chunk_id": "pos2"},
            {"name": "Grand Jury", "type": "event", "graph_label": "Event", "chunk_id": "pos2"},
        ]
        pos2_text = "Witness A testified before the Grand Jury on Tuesday."
        result = engine.infer_all_from_chunk(pos2_entities, pos2_text, "pos2")
        rel_types = [r["relationship_type"] for r in result.typed_relationships]
        if "TESTIFIED_AT" in rel_types:
            correct_typed += 1
        else:
            report.add_error(
                f"Positive test: expected TESTIFIED_AT, got {rel_types}"
            )

        # ── Positive test: TRAVELED_WITH pattern ───────────────────
        total_tests += 1
        pos3_entities = [
            {"name": "Jeffrey Epstein", "type": "person", "graph_label": "Person", "chunk_id": "pos3"},
            {"name": "Ghislaine Maxwell", "type": "person", "graph_label": "Person", "chunk_id": "pos3"},
        ]
        pos3_text = "Jeffrey Epstein traveled with Ghislaine Maxwell to Paris."
        result = engine.infer_all_from_chunk(pos3_entities, pos3_text, "pos3")
        rel_types = [r["relationship_type"] for r in result.typed_relationships]
        if "TRAVELED_WITH" in rel_types or "PASSENGER" in rel_types or "KNOWS" in rel_types:
            correct_typed += 1
        else:
            report.add_error(
                f"Positive test: expected TRAVELED_WITH/KNOWS, got {rel_types}"
            )

        # ── User-provided chunk ────────────────────────────────────
        if chunk:
            total_tests += 1
            try:
                result = engine.infer_all_from_chunk(
                    chunk.get("entities", []),
                    chunk.get("text", chunk.get("chunk_text", "")),
                    chunk.get("chunk_id", "user_chunk"),
                )
                report.set_metric("user_chunk_typed_count", len(result.typed_relationships))
                report.set_metric("user_chunk_generic_count", len(result.generic_relationships))
            except Exception as exc:
                report.add_error(f"User chunk inference failed: {exc}")

        # ── Compute precision ──────────────────────────────────────
        total_negatives = 3
        precision = total_negatives / max(total_negatives + false_positives, 1)

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("total_tests", total_tests)
        report.set_metric("false_positives", false_positives)
        report.set_metric("correct_typed", correct_typed)
        report.set_metric("correct_generic", correct_generic)
        report.set_metric("precision", round(precision, 3))
        report.set_metric("elapsed_ms", round(elapsed, 2))

        if false_positives > 0:
            report.add_warning(f"Detected {false_positives} false positive relationships")

        logger.info(
            "relationship_inference_precision_test_complete",
            passed=report.passed,
            false_positives=false_positives,
            precision=precision,
        )

        return report

    # ── Test 4: Graph write idempotency ──────────────────────────────────

    def test_graph_write_idempotency(self) -> QualityReport:
        """Write same data twice, verify no duplicate nodes.

        Tests deterministic ID generation and MERGE-equivalent idempotency
        at the application level.  Does NOT require a running graph
        database — it validates that the same input ALWAYS produces the
        same identifiers and that repeated writes are idempotent in terms
        of generated IDs.
        """
        from oracle.knowledge_graph import _entity_id, _document_id, _chunk_graph_id

        report = QualityReport(
            test_name="test_graph_write_idempotency",
            passed=True,
        )
        start = time.monotonic()

        # ── Entity ID determinism ─────────────────────────────────────
        test_cases = [
            ("Jeffrey Epstein", "Person", "chunk_001"),
            ("Deutsche Bank", "Organization", "chunk_001"),
            ("Paris", "Location", "chunk_002"),
            ("Jeffrey Epstein", "Person", "chunk_002"),  # different chunk → different ID
        ]

        ids_pass = 0
        ids_fail = 0
        for name, etype, chunk_id in test_cases:
            id1 = _entity_id(name, etype, chunk_id)
            id2 = _entity_id(name, etype, chunk_id)
            if id1 == id2:
                ids_pass += 1
            else:
                ids_fail += 1
                report.add_error(
                    f"Non-deterministic entity_id for ({name}, {etype}, {chunk_id}): "
                    f"{id1} vs {id2}"
                )

        # Verify different inputs produce different IDs
        id_a = _entity_id("Jeffrey Epstein", "Person", "chunk_001")
        id_b = _entity_id("Jeffrey Epstein", "Person", "chunk_002")
        if id_a == id_b:
            report.add_error(
                "Same entity_id for different chunks: both got {id_a}"
            )

        # ── Document ID determinism ────────────────────────────────────
        doc_path = "/data/corpus/epstein/doc_001.pdf"
        doc1 = _document_id(doc_path)
        doc2 = _document_id(doc_path)
        doc3 = _document_id("/data/corpus/epstein/doc_002.pdf")

        if doc1 != doc2:
            report.add_error(f"Non-deterministic document_id: {doc1} vs {doc2}")
        else:
            ids_pass += 1

        if doc1 == doc3:
            report.add_error(f"Different file paths produced same document_id: {doc1}")

        # ── Chunk graph ID determinism ─────────────────────────────────
        cid1 = _chunk_graph_id("chunk_abc_123")
        cid2 = _chunk_graph_id("chunk_abc_123")
        cid3 = _chunk_graph_id("chunk_def_456")

        if cid1 != cid2:
            report.add_error(f"Non-deterministic chunk_graph_id: {cid1} vs {cid2}")
        else:
            ids_pass += 1

        if cid1 == cid3:
            report.add_error(f"Different chunk IDs produced same chunk_graph_id: {cid1}")

        # ── Simulate repeated writes ───────────────────────────────────
        # Simulate the ID generation for a full document ingestion
        # and verify that two identical runs produce identical IDs.
        sim_entities = [
            ("Jeffrey Epstein", "Person", "chunk_001"),
            ("Ghislaine Maxwell", "Person", "chunk_001"),
            ("Deutsche Bank", "Organization", "chunk_002"),
        ]

        run1_ids = [
            _entity_id(name, etype, cid)
            for name, etype, cid in sim_entities
        ]
        run2_ids = [
            _entity_id(name, etype, cid)
            for name, etype, cid in sim_entities
        ]

        identical_runs = run1_ids == run2_ids
        if not identical_runs:
            report.add_error("Repeat write simulation produced different entity IDs")
        else:
            ids_pass += 1

        # Verify entity count after repeats: should be exactly 3 unique IDs
        unique_ids = set(run1_ids)
        unique_count = len(unique_ids)
        if unique_count != 3:
            report.add_error(
                f"Expected 3 unique entity IDs, got {unique_count}"
            )

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("id_tests_passed", ids_pass)
        report.set_metric("id_tests_failed", ids_fail)
        report.set_metric("unique_entity_ids_in_simulation", unique_count)
        report.set_metric("repeat_runs_identical", identical_runs)
        report.set_metric("elapsed_ms", round(elapsed, 2))

        logger.info(
            "graph_write_idempotency_test_complete",
            passed=report.passed,
            ids_passed=ids_pass,
            ids_failed=ids_fail,
        )

        return report

    # ── Test 5: Provenance chain integrity ──────────────────────────────

    def test_provenance_chain_integrity(self) -> QualityReport:
        """Verify every Claim -> Evidence -> Chunk -> Document chain is complete.

        Constructs a simulated ingestion output with known provenance links
        and validates that every node in the chain can trace back to its
        source document.  Tests both happy path (complete chains) and
        edge cases (missing links, orphaned nodes).

        Does NOT require a database — it validates logical chain
        completeness on in-memory data structures.
        """
        report = QualityReport(
            test_name="test_provenance_chain_integrity",
            passed=True,
        )
        start = time.monotonic()

        # ── Build a simulated provenance graph ─────────────────────────
        documents = [
            {"document_id": "doc_f01", "file_path": "/data/epstein/doc_001.pdf"},
            {"document_id": "doc_f02", "file_path": "/data/epstein/doc_002.pdf"},
        ]
        doc_index = {d["document_id"]: d for d in documents}

        chunks = [
            {"chunk_id": "chk_f01_c01", "document_id": "doc_f01",
             "text": "Epstein traveled with Maxwell."},
            {"chunk_id": "chk_f01_c02", "document_id": "doc_f01",
             "text": "Deutsche Bank transferred $500k."},
            {"chunk_id": "chk_f02_c01", "document_id": "doc_f02",
             "text": "The deposition was held in New York."},
            # Orphan chunk — no document (should be detected)
            {"chunk_id": "chk_orphan", "document_id": "",
             "text": "Orphaned chunk with no parent document."},
        ]
        chunk_index = {c["chunk_id"]: c for c in chunks}

        evidence = [
            {"evidence_id": "evd_001", "chunk_id": "chk_f01_c01",
             "content": "Epstein traveled with Maxwell to Paris."},
            {"evidence_id": "evd_002", "chunk_id": "chk_f01_c02",
             "content": "Deutsche Bank transferred $500,000."},
            {"evidence_id": "evd_003", "chunk_id": "chk_f02_c01",
             "content": "The deposition was held in New York."},
            # Orphan evidence — chunk doesn't exist
            {"evidence_id": "evd_004", "chunk_id": "chk_missing",
             "content": "This evidence points to a missing chunk."},
        ]

        claims = [
            {"claim_id": "clm_001", "statement": "Epstein traveled with Maxwell.",
             "evidence_ids": ["evd_001"]},
            {"claim_id": "clm_002", "statement": "Deutsche Bank transferred $500k.",
             "evidence_ids": ["evd_002"]},
            {"claim_id": "clm_003", "statement": "The deposition was in New York.",
             "evidence_ids": ["evd_003"]},
            # Claim with orphan evidence
            {"claim_id": "clm_004", "statement": "Something with missing evidence.",
             "evidence_ids": ["evd_004"]},
            # Claim with no evidence (weak claim)
            {"claim_id": "clm_005", "statement": "A claim without any evidence.",
             "evidence_ids": []},
        ]

        # ── Validate chains ────────────────────────────────────────────
        complete_chains = 0
        broken_chains = 0
        orphaned_nodes = 0
        warnings_collected: List[str] = []

        for claim in claims:
            chain_segments = [f"Claim({claim['claim_id']})"]
            chain_valid = True

            # Check claim → evidence links
            for ev_id in claim.get("evidence_ids", []):
                ev = next((e for e in evidence if e["evidence_id"] == ev_id), None)
                if ev is None:
                    chain_valid = False
                    broken_chains += 1
                    report.add_warning(
                        f"Broken chain: Claim({claim['claim_id']}) → "
                        f"Evidence({ev_id}) — evidence not found"
                    )
                    continue

                chain_segments.append(f"→Evidence({ev_id})")

                # Check evidence → chunk link
                chunk_id = ev["chunk_id"]
                chk = chunk_index.get(chunk_id)
                if chk is None:
                    chain_valid = False
                    broken_chains += 1
                    report.add_warning(
                        f"Broken chain: Evidence({ev_id}) → "
                        f"Chunk({chunk_id}) — chunk not found"
                    )
                    continue

                chain_segments.append(f"→Chunk({chunk_id})")

                # Check chunk → document link
                doc_id = chk["document_id"]
                if not doc_id:
                    chain_valid = False
                    broken_chains += 1
                    orphaned_nodes += 1
                    report.add_warning(
                        f"Broken chain: Chunk({chunk_id}) → "
                        f"Document — no document_id set (orphaned chunk)"
                    )
                    continue

                doc = doc_index.get(doc_id)
                if doc is None:
                    chain_valid = False
                    broken_chains += 1
                    report.add_warning(
                        f"Broken chain: Chunk({chunk_id}) → "
                        f"Document({doc_id}) — document not found"
                    )
                    continue

                chain_segments.append(f"→Document({doc_id})")

            if chain_valid:
                complete_chains += 1

            if not claim.get("evidence_ids"):
                warnings_collected.append(
                    f"Claim({claim['claim_id']}) has no evidence — "
                    f"weak claim with no supporting provenance"
                )

        # ── Detect orphaned evidence ────────────────────────────────────
        for ev in evidence:
            if ev["chunk_id"] not in chunk_index:
                orphaned_nodes += 1
                report.add_warning(
                    f"Orphaned Evidence({ev['evidence_id']}): "
                    f"references missing Chunk({ev['chunk_id']})"
                )

        # ── Detect orphaned chunks ──────────────────────────────────────
        for chk in chunks:
            if chk["document_id"] and chk["document_id"] not in doc_index:
                orphaned_nodes += 1
                report.add_warning(
                    f"Orphaned Chunk({chk['chunk_id']}): "
                    f"references missing Document({chk['document_id']})"
                )
            elif not chk["document_id"]:
                orphaned_nodes += 1

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("total_claims", len(claims))
        report.set_metric("total_evidence", len(evidence))
        report.set_metric("total_chunks", len(chunks))
        report.set_metric("total_documents", len(documents))
        report.set_metric("complete_chains", complete_chains)
        report.set_metric("broken_chains", broken_chains)
        report.set_metric("orphaned_nodes", orphaned_nodes)
        report.set_metric("chain_completeness_pct",
                          round(complete_chains / max(len(claims), 1) * 100, 1))
        report.set_metric("elapsed_ms", round(elapsed, 2))

        # ── Assertions on detection accuracy ────────────────────────────
        # The test data intentionally includes broken chains and orphaned
        # nodes to verify the detection mechanism works correctly.
        # Expected: 1 broken chain (clm_004 → evd_004 → chk_missing)
        # Expected: 2 orphaned nodes (chk_orphan + evd_004)
        expected_broken = 1
        expected_orphaned = 2

        if broken_chains != expected_broken:
            report.add_error(
                f"Expected {expected_broken} broken chain(s), detected {broken_chains}"
            )
        else:
            report.set_metric("broken_chain_detection_correct", True)

        if orphaned_nodes != expected_orphaned:
            report.add_error(
                f"Expected {expected_orphaned} orphaned node(s), detected {orphaned_nodes}"
            )
        else:
            report.set_metric("orphaned_node_detection_correct", True)

        if warnings_collected:
            for w in warnings_collected:
                report.add_warning(w)

        logger.info(
            "provenance_chain_integrity_test_complete",
            passed=report.passed,
            complete_chains=complete_chains,
            broken_chains=broken_chains,
            orphaned_nodes=orphaned_nodes,
        )

        return report

    # ── Test 6: Typed entity completeness ───────────────────────────────

    def test_typed_entity_completeness(
        self,
        entities: Optional[List[Dict[str, Any]]] = None,
    ) -> QualityReport:
        """Verify all entities have graph_label set after classification.

        Checks that every entity that passes through the classification
        pipeline emerges with a non-empty graph_label.  Entities with
        empty names or types should still receive a fallback label.

        Args:
            entities: Optional list of entity dicts to validate.
                If omitted, uses the predefined classification test set.

        Returns:
            QualityReport with graph_label coverage metrics.
        """
        from oracle.ingestion.entity_classifier import classify_entities_batch, classify_entity

        report = QualityReport(
            test_name="test_typed_entity_completeness",
            passed=True,
        )
        start = time.monotonic()

        # Use predefined test set entities
        if entities is None:
            entities = [entry for entry, _, _, _ in CLASSIFICATION_TEST_SET]

        # Also include some boundary cases
        boundary_cases = [
            {"name": "Weird Thing", "entity_type": "unknown_xyz", "confidence": 0.4},
            {"name": "Short", "entity_type": "p", "confidence": 0.3},
            {"name": "normal name", "entity_type": "", "confidence": 0.5},
        ]

        all_entities = list(entities) + boundary_cases

        # Classify all entities
        try:
            classified = classify_entities_batch(all_entities)
        except Exception as exc:
            report.add_error(f"Batch classification failed: {exc}")
            report.set_metric("elapsed_ms", round((time.monotonic() - start) * 1000, 2))
            return report

        # Check completeness
        total = len(classified)
        has_label = 0
        missing_label = 0
        label_counts: Dict[str, int] = {}

        for ent in classified:
            gl = ent.get("graph_label")
            if gl and gl.strip():
                has_label += 1
                label_counts[gl] = label_counts.get(gl, 0) + 1
            else:
                missing_label += 1
                report.add_error(
                    f"Entity '{ent.get('name', ent.get('text', 'unknown'))}' "
                    f"has no graph_label after classification"
                )

        coverage = has_label / max(total, 1) * 100

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("total_entities", total)
        report.set_metric("entities_with_label", has_label)
        report.set_metric("entities_missing_label", missing_label)
        report.set_metric("graph_label_coverage_pct", round(coverage, 1))
        report.set_metric("label_distribution", label_counts)
        report.set_metric("elapsed_ms", round(elapsed, 2))

        if missing_label > 0:
            report.add_error(
                f"{missing_label}/{total} entities missing graph_label "
                f"({round(100 - coverage, 1)}% uncovered)"
            )
        if coverage < 100:
            report.add_warning(
                f"Graph label coverage {round(coverage, 1)}% < 100%"
            )

        logger.info(
            "typed_entity_completeness_test_complete",
            passed=report.passed,
            total=total,
            has_label=has_label,
            missing_label=missing_label,
        )

        return report

    # ── Test 7a: Relationship merge dedup ─────────────────────────────

    def test_relationship_merge(self) -> QualityReport:
        """Validate _merge_relationships() deduplication and merge logic.

        Tests: pattern-wins at high confidence, Relex-wins at low pattern
        confidence, both kept for different relation types on same pair,
        empty inputs handled.
        """
        from oracle.ingestion.dispatcher import _merge_relationships

        report = QualityReport(
            test_name="test_relationship_merge",
            passed=True,
        )
        start = time.monotonic()

        # ── Test 1: Empty inputs ─────────────────────────────────────
        assert _merge_relationships([], []) == []
        report.set_metric("empty_input", "pass")

        # ── Test 2: Pattern only, no Relex ───────────────────────────
        pattern = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "KNOWS", "confidence": 0.9, "method": "pattern"},
        ]
        merged = _merge_relationships(pattern, [])
        assert len(merged) == 1
        assert merged[0]["relationship_type"] == "KNOWS"
        report.set_metric("pattern_only", "pass")

        # ── Test 3: Relex only, no pattern ────────────────────────────
        relex = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "WORKS_FOR", "confidence": 0.85, "method": "gliner_relex"},
        ]
        merged = _merge_relationships([], relex)
        assert len(merged) == 1
        assert merged[0]["relationship_type"] == "WORKS_FOR"
        report.set_metric("relex_only", "pass")

        # ── Test 4: Pattern wins at high confidence (≥0.7) ────────────
        pattern2 = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "KNOWS", "confidence": 0.85, "method": "pattern"},
        ]
        relex2 = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "KNOWS", "confidence": 0.6, "method": "gliner_relex"},
        ]
        merged = _merge_relationships(pattern2, relex2)
        assert len(merged) == 1
        assert merged[0]["confidence"] == 0.85
        assert merged[0]["method"] == "pattern"
        report.set_metric("pattern_wins_high_conf", "pass")

        # ── Test 5: Relex wins at low pattern confidence (<0.5) ───────
        pattern3 = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "RELATED_TO", "confidence": 0.3, "method": "pattern"},
        ]
        relex3 = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "WORKS_FOR", "confidence": 0.75, "method": "gliner_relex"},
        ]
        merged = _merge_relationships(pattern3, relex3)
        assert len(merged) == 1
        assert merged[0]["relationship_type"] == "WORKS_FOR"
        assert merged[0]["method"] == "gliner_relex"
        report.set_metric("relex_wins_low_pattern_conf", "pass")

        # ── Test 6: Different relation types → both kept ──────────────
        pattern4 = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "KNOWS", "confidence": 0.8, "method": "pattern"},
        ]
        relex4 = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "WORKS_FOR", "confidence": 0.7, "method": "gliner_relex"},
        ]
        merged = _merge_relationships(pattern4, relex4)
        types = {r["relationship_type"] for r in merged}
        assert "KNOWS" in types
        assert "WORKS_FOR" in types
        assert len(merged) == 2
        report.set_metric("different_types_both_kept", "pass")

        # ── Test 7: Multiple pairs, mixed scenarios ───────────────────
        mixed_pattern = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "KNOWS", "confidence": 0.9},
            {"source_entity_id": "c", "target_entity_id": "d",
             "relationship_type": "RELATED_TO", "confidence": 0.3},
        ]
        mixed_relex = [
            {"source_entity_id": "a", "target_entity_id": "b",
             "relationship_type": "KNOWS", "confidence": 0.5},
            {"source_entity_id": "c", "target_entity_id": "d",
             "relationship_type": "LOCATED_IN", "confidence": 0.8},
            {"source_entity_id": "e", "target_entity_id": "f",
             "relationship_type": "FOUNDED", "confidence": 0.6},
        ]
        merged = _merge_relationships(mixed_pattern, mixed_relex)
        # (a,b) → pattern KNOWS wins (0.9 > 0.5)
        # (c,d) → relex LOCATED_IN replaces pattern RELATED_TO (0.3 < 0.8)
        # (e,f) → new from Relex
        assert len(merged) >= 3
        merged_keys = {(r["source_entity_id"], r["target_entity_id"], r["relationship_type"]) for r in merged}
        assert ("a", "b", "KNOWS") in merged_keys
        assert ("c", "d", "LOCATED_IN") in merged_keys
        assert ("e", "f", "FOUNDED") in merged_keys
        # The low-conf RELATED_TO for (c,d) should be gone
        assert ("c", "d", "RELATED_TO") not in merged_keys
        report.set_metric("mixed_scenario", "pass")

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("elapsed_ms", round(elapsed, 2))

        logger.info("relationship_merge_test_complete", passed=report.passed)
        return report

    # ── Test 7b: Relex accuracy (offline) ────────────────────────────

    def test_relex_accuracy_offline(self) -> QualityReport:
        """Validate Relex inline module's label mapping and edge type logic.

        Does NOT require the Relex service — tests the label mapping,
        name normalization, and edge type fallback in relex_inline.py.
        """
        from oracle.ingestion.relex_inline import (
            _normalize, _map_edge_type, RELATION_LABEL_MAP, FALLBACK_EDGE_TYPE,
        )

        report = QualityReport(
            test_name="test_relex_accuracy_offline",
            passed=True,
        )
        start = time.monotonic()

        # ── Name normalization ────────────────────────────────────────
        assert _normalize("  Jeffrey Epstein.  ") == "jeffrey epstein"
        assert _normalize("Deutsche Bank") == "deutsche bank"
        assert _normalize("") == ""
        report.set_metric("normalization", "pass")

        # ── Edge type mapping ────────────────────────────────────────
        assert _map_edge_type("works for") == "WORKS_FOR"
        assert _map_edge_type("founded") == "FOUNDED"
        assert _map_edge_type("located in") == "LOCATED_IN"
        assert _map_edge_type("competitor of") == "COMPETITOR"
        assert _map_edge_type("nonexistent_relation") == FALLBACK_EDGE_TYPE
        report.set_metric("edge_type_mapping", "pass")
        report.set_metric("total_labels", len(RELATION_LABEL_MAP))
        report.set_metric("unique_edge_types", len(set(RELATION_LABEL_MAP.values())))

        # ── No duplicate edge types from different labels ─────────────
        # (Different labels can map to same edge type — that's intentional)
        # Verify the map covers all expected edge types
        expected_edge_types = {
            "WORKS_FOR", "CEO_OF", "PRESIDENT_OF", "DIRECTOR_OF",
            "FOUNDED_BY", "FOUNDED", "LOCATED_IN", "ACQUIRED_BY",
            "ACQUIRED", "PART_OF", "MERGED_WITH", "INVESTED_IN",
            "COLLABORATES_WITH", "PRODUCES", "DEVELOPS", "OWNS",
            "REGULATED_BY", "FINED_BY", "SUED_BY", "ANNOUNCED",
            "LAUNCHED", "RELEASED", "COMPETITOR",
        }
        actual_edge_types = set(RELATION_LABEL_MAP.values())
        missing = expected_edge_types - actual_edge_types
        if missing:
            report.add_warning(f"Expected edge types not in map: {missing}")
        report.set_metric("edge_types_covered", len(actual_edge_types))

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("elapsed_ms", round(elapsed, 2))

        logger.info("relex_accuracy_offline_test_complete", passed=report.passed)
        return report

    # ── Test 7: Profile consistency ─────────────────────────────────────

    def test_profile_consistency(self) -> QualityReport:
        """Verify profiles produce consistent entity types.

        Checks that:
        - Built-in profiles define non-empty entity_types lists.
        - Entity type names across profiles are consistent (lowercase, no
          duplicates within a profile).
        - Default profile exists and is valid.
        - Entity classification overrides map to valid graph labels.
        - Creating a profile from a dict round-trips correctly.
        """
        from oracle.profiles import ProfileRegistry, CorpusProfile, _build_builtins

        report = QualityReport(
            test_name="test_profile_consistency",
            passed=True,
        )
        start = time.monotonic()

        # ── Build profiles and registry ─────────────────────────────────
        try:
            builtins = _build_builtins()
        except Exception as exc:
            report.add_error(f"Failed to build built-in profiles: {exc}")
            report.set_metric("elapsed_ms", round((time.monotonic() - start) * 1000, 2))
            return report

        registry = ProfileRegistry()
        for profile in builtins:
            registry.register(profile)

        profile_names = registry.list_profiles()
        profile_count = len(profile_names)

        # ── Check 1: Default profile exists ─────────────────────────────
        if "default" not in profile_names:
            report.add_error("Default profile not found in registry")
        else:
            try:
                default_profile = registry.get("default")
            except Exception as exc:
                report.add_error(f"Cannot retrieve default profile: {exc}")

        # ── Check 2: Each profile has entity types ──────────────────────
        for profile in builtins:
            profile_name = profile.name

            if not profile.entity_types:
                report.add_error(
                    f"Profile '{profile_name}' has empty entity_types"
                )
                continue

            # Check for duplicates
            seen = set()
            duplicates = []
            for et in profile.entity_types:
                et_lower = et.lower().strip()
                if et_lower in seen:
                    duplicates.append(et)
                seen.add(et_lower)

            if duplicates:
                report.add_warning(
                    f"Profile '{profile_name}' has duplicate entity types: {duplicates}"
                )

            # Check types are lowercase (convention)
            non_lower = [et for et in profile.entity_types if et != et.lower()]
            if non_lower:
                report.add_warning(
                    f"Profile '{profile_name}' has non-lowercase "
                    f"entity types: {non_lower}"
                )

            # ── Check 3: Classification overrides are valid ────────────
            from oracle.ingestion.entity_classifier import ENTITY_LABELS, LABEL_MAP

            for gliNER_label, graph_label in profile.entity_classification_overrides.items():
                if graph_label not in ENTITY_LABELS and graph_label != "Entity":
                    report.add_warning(
                        f"Profile '{profile_name}': override "
                        f"'{gliNER_label}' → '{graph_label}' — "
                        f"'{graph_label}' not in known ENTITY_LABELS"
                    )

        # ── Check 4: Profile round-trip serialization ────────────────────
        for profile in builtins[:3]:  # Test first 3 to keep it fast
            try:
                as_dict = profile.to_dict()
                reconstructed = CorpusProfile.from_dict(as_dict)
                if reconstructed.name != profile.name:
                    report.add_error(
                        f"Profile round-trip failed: name mismatch "
                        f"'{profile.name}' vs '{reconstructed.name}'"
                    )
                if reconstructed.entity_types != profile.entity_types:
                    report.add_error(
                        f"Profile round-trip failed: entity_types mismatch "
                        f"for '{profile.name}'"
                    )
            except Exception as exc:
                report.add_error(
                    f"Profile round-trip failed for '{profile.name}': {exc}"
                )

        # ── Check 5: Profile entity types intersect with known types ────
        from oracle.ingestion.entity_classifier import LABEL_MAP

        known_gliner_labels = set(LABEL_MAP.keys())
        for profile in builtins:
            profile_types = set(profile.entity_types)
            intersection = profile_types & known_gliner_labels
            unknown = profile_types - known_gliner_labels
            if unknown:
                report.add_warning(
                    f"Profile '{profile.name}' has entity types not in "
                    f"LABEL_MAP: {sorted(unknown)}"
                )

        elapsed = (time.monotonic() - start) * 1000
        report.set_metric("profile_count", profile_count)
        report.set_metric("profile_names", profile_names)
        report.set_metric("elapsed_ms", round(elapsed, 2))

        logger.info(
            "profile_consistency_test_complete",
            passed=report.passed,
            profile_count=profile_count,
        )

        return report

    # ── Suite runner ────────────────────────────────────────────────────

    def run_all(self) -> List[QualityReport]:
        """Run all quality checks and return a list of reports.

        Returns:
            List of QualityReport, one per test.
        """
        self._reports = []

        logger.info("quality_checks_starting")

        # Test 1
        try:
            r = self.test_entity_classification_accuracy()
        except Exception as exc:
            r = QualityReport(
                test_name="test_entity_classification_accuracy",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("classification_accuracy_crashed")
        self._reports.append(r)

        # Test 2
        try:
            r = self.test_entity_resolution_dedup()
        except Exception as exc:
            r = QualityReport(
                test_name="test_entity_resolution_dedup",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("entity_resolution_dedup_crashed")
        self._reports.append(r)

        # Test 3
        try:
            r = self.test_relationship_inference_precision()
        except Exception as exc:
            r = QualityReport(
                test_name="test_relationship_inference_precision",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("relationship_inference_precision_crashed")
        self._reports.append(r)

        # Test 4
        try:
            r = self.test_graph_write_idempotency()
        except Exception as exc:
            r = QualityReport(
                test_name="test_graph_write_idempotency",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("graph_write_idempotency_crashed")
        self._reports.append(r)

        # Test 5
        try:
            r = self.test_provenance_chain_integrity()
        except Exception as exc:
            r = QualityReport(
                test_name="test_provenance_chain_integrity",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("provenance_chain_integrity_crashed")
        self._reports.append(r)

        # Test 6
        try:
            r = self.test_typed_entity_completeness()
        except Exception as exc:
            r = QualityReport(
                test_name="test_typed_entity_completeness",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("typed_entity_completeness_crashed")
        self._reports.append(r)

        # Test 7a — relationship merge dedup
        try:
            r = self.test_relationship_merge()
        except Exception as exc:
            r = QualityReport(
                test_name="test_relationship_merge",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("relationship_merge_crashed")
        self._reports.append(r)

        # Test 7b — Relex accuracy (offline)
        try:
            r = self.test_relex_accuracy_offline()
        except Exception as exc:
            r = QualityReport(
                test_name="test_relex_accuracy_offline",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("relex_accuracy_offline_crashed")
        self._reports.append(r)

        # Test 7
        try:
            r = self.test_profile_consistency()
        except Exception as exc:
            r = QualityReport(
                test_name="test_profile_consistency",
                passed=False,
                errors=[f"Unexpected error: {exc}"],
            )
            logger.exception("profile_consistency_crashed")
        self._reports.append(r)

        passed = sum(1 for r in self._reports if r.passed)
        total = len(self._reports)
        logger.info(
            "quality_checks_complete",
            passed=passed,
            total=total,
            all_passed=(passed == total),
        )

        return self._reports

    # ── JSON report output ──────────────────────────────────────────────

    def report_json(self, indent: int = 2) -> str:
        """Return the full quality report as a JSON string.

        Args:
            indent: JSON indentation level (default 2, 0 for compact).

        Returns:
            JSON-encoded string with suite-level summary and per-test details.
        """
        if not self._reports:
            self.run_all()

        passed = sum(1 for r in self._reports if r.passed)
        total = len(self._reports)
        all_passed = passed == total

        output = {
            "suite": "ORACLE Quality Checks",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "summary": {
                "passed": passed,
                "failed": total - passed,
                "total": total,
                "all_passed": all_passed,
            },
            "tests": [r.to_dict() for r in self._reports],
        }

        return json.dumps(output, indent=indent, default=str)

    def summary(self) -> str:
        """Return a human-readable summary string."""
        if not self._reports:
            self.run_all()

        lines = [
            "ORACLE Quality Checks",
            "=" * 60,
        ]
        for r in self._reports:
            lines.append(str(r))
            lines.append("")

        passed = sum(1 for r in self._reports if r.passed)
        total = len(self._reports)
        lines.append(f"  {passed}/{total} tests passed, {total - passed} failed")
        return "\n".join(lines)

    # ── Internal helpers ────────────────────────────────────────────────

    @staticmethod
    def _extract_subtype(entity: Dict[str, Any]) -> Optional[str]:
        """Extract subtype classification from an enriched entity.

        Handles org_type, loc_type, event_type, and other subtype keys.
        """
        for key in ("org_type", "loc_type", "event_type", "case_type",
                     "date_precision"):
            val = entity.get(key, entity.get("properties", {}).get(key))
            if val and val not in ("other", "generic", ""):
                return val
        return None


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


if __name__ == "__main__":
    import sys

    checker = QualityChecker()
    checker.run_all()

    # Output JSON report
    print(checker.report_json(indent=2))

    # Also print human-readable summary to stderr for terminal visibility
    print("\n" + "=" * 60, file=sys.stderr)
    print(checker.summary(), file=sys.stderr)

    # Exit with non-zero status on any failure
    passed = sum(1 for r in checker._reports if r.passed)
    total = len(checker._reports)
    raise SystemExit(0 if passed == total else 1)
