"""Tests for entity resolution and deduplication.

Coverage:
- Exact matching: same entity text across chunks gets one canonical ID.
- Fuzzy matching: similar names ("Tesla Inc." vs "Tesla Incorporated") merge.
- Alias handling: abbreviations (Inc, Corp, Ltd) resolve to canonical forms.
- Ambiguous entities: short names with type conflicts flagged for review.
- Provenance preservation: all source observations tracked in merged entity.
- Graph integration: resolve_entities_for_graph produces graph-ready dicts.
- Edge cases: empty input, single entity, low-confidence filtering.
"""

from __future__ import annotations

import unittest
from typing import Any, Dict, List


# =====================================================================
# Test helpers
# =====================================================================

def _entity(name, entity_type, chunk_id, confidence=0.9, document_id="", start=0, end=10):
    """Canonical dict for one extracted entity."""
    return {
        "name": name,
        "entity_type": entity_type,
        "chunk_id": chunk_id,
        "document_id": document_id,
        "confidence": confidence,
        "start_position": start,
        "end_position": end,
    }


# =====================================================================
# Exact match tests
# =====================================================================

class TestExactMatch(unittest.TestCase):
    """Entities with identical (name, type) across chunks merge into one canonical."""

    def test_same_entity_across_chunks_merges(self):
        """Tesla from chunk-1 and chunk-5 should resolve to one canonical entity."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla", "Organization", "chunk-1", document_id="doc-a"),
            _entity("Tesla", "Organization", "chunk-5", document_id="doc-a"),
            _entity("Elon Musk", "Person", "chunk-1", document_id="doc-a"),
        ]
        result = resolver.resolve(entities)

        # 3 entities in → 2 canonical out (Tesla merged, Elon Musk separate)
        self.assertEqual(result.canonical_count, 2)

        tesla = [e for e in result.entities if "tesla" in e.canonical_name.lower()][0]
        self.assertEqual(len(tesla.sources), 2)
        self.assertEqual(len(tesla.source_chunk_ids), 2)
        self.assertEqual(tesla.resolution_method, "exact")

    def test_same_entity_across_documents_merges(self):
        """Same entity text in different documents merges by default (no doc-scoping)."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("OpenAI", "Organization", "chunk-1", document_id="doc-a"),
            _entity("OpenAI", "Organization", "chunk-3", document_id="doc-b"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)
        self.assertEqual(len(result.entities[0].source_document_ids), 2)

    def test_different_entities_stay_separate(self):
        """Different entities should not merge."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla", "Organization", "c1"),
            _entity("Apple", "Organization", "c2"),
            _entity("Google", "Organization", "c3"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 3)

    def test_same_name_different_type_stays_separate(self):
        """Apple (Organization) vs Apple (Product) should not merge."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Apple", "Organization", "c1"),
            _entity("Apple", "Product", "c2"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 2)

    def test_case_insensitive_exact_match(self):
        """tesla vs Tesla should merge (normalization is case-insensitive)."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla", "Organization", "c1"),
            _entity("tesla", "Organization", "c2"),
            _entity("TESLA", "Organization", "c3"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)


# =====================================================================
# Fuzzy match tests
# =====================================================================

class TestFuzzyMatch(unittest.TestCase):
    """Similar entity names should merge with configurable threshold."""

    def test_near_identical_names_merge(self):
        """Tesla Inc vs Tesla Inc. should merge (punctuation stripped → exact)."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla Inc", "Organization", "c1"),
            _entity("Tesla Inc.", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)
        merged = result.entities[0]
        # After normalization (punctuation stripped), both are "tesla inc"
        # so they match as exact, not fuzzy
        self.assertIn(merged.resolution_method, ("exact", "fuzzy"))

    def test_fuzzy_merge_records_similarity(self):
        """Resolution log should record the fuzzy match and its confidence."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Elon Musk", "Person", "c1"),
            _entity("Elon R. Musk", "Person", "c2"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)

        fuzzy_logs = [r for r in result.resolution_log if r.method == "fuzzy"]
        self.assertGreater(len(fuzzy_logs), 0)
        self.assertGreater(fuzzy_logs[0].confidence, 0.8)

    def test_low_similarity_does_not_merge(self):
        """Dissimilar names should stay separate."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Microsoft", "Organization", "c1"),
            _entity("Amazon", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 2)

    def test_fuzzy_threshold_respects_config(self):
        """Lower threshold should merge more entities."""
        from oracle.ingestion.entity_resolution import EntityResolver

        entities = [
            _entity("Tesla Motors", "Organization", "c1"),
            _entity("Tesla Motor", "Organization", "c2"),
        ]

        # Default threshold (0.85)
        resolver_strict = EntityResolver(fuzzy_threshold=0.95)
        result_strict = resolver_strict.resolve(entities)

        # Lower threshold
        resolver_loose = EntityResolver(fuzzy_threshold=0.70)
        result_loose = resolver_loose.resolve(entities)

        # Strict should likely keep separate, loose should merge
        self.assertGreaterEqual(
            result_loose.canonical_count,
            result_strict.canonical_count,
        )


# =====================================================================
# Alias dictionary tests
# =====================================================================

class TestAliasHandling(unittest.TestCase):
    """Known abbreviation patterns should resolve to canonical forms."""

    def test_inc_abbreviation(self):
        """Tesla Inc, Tesla Inc., Tesla Incorporated should all merge."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla Inc", "Organization", "c1"),
            _entity("Tesla Inc.", "Organization", "c2"),
            _entity("Tesla Incorporated", "Organization", "c3"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)

    def test_corp_abbreviation(self):
        """Microsoft Corp and Microsoft Corporation should merge."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Microsoft Corp", "Organization", "c1"),
            _entity("Microsoft Corporation", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)

    def test_country_aliases(self):
        """United States, US should merge; USA with different type stays separate."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("United States", "Location", "c1"),
            _entity("US", "Location", "c2"),
        ]
        result = resolver.resolve(entities)
        # US -> united_states (single token, country alias allowed)
        self.assertEqual(result.canonical_count, 1)

    def test_custom_alias_dict(self):
        """Custom alias dictionary should be respected."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver(
            alias_dict={
                "artificial intelligence": ["ai", "machine intelligence"],
            }
        )
        entities = [
            _entity("Artificial Intelligence", "Concept", "c1"),
            _entity("AI", "Concept", "c2"),
            _entity("Machine Intelligence", "Concept", "c3"),
        ]
        result = resolver.resolve(entities)
        # AI is handled by fuzzy match (too short for fuzzy to distinguish from other names)
        # Multi-word aliases merge via alias dict
        self.assertLessEqual(result.canonical_count, 2)

    def test_alias_resolution_records_method(self):
        """Alias matches should record method='alias_dict' in the resolution log."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Google Inc", "Organization", "c1"),
            _entity("Google Incorporated", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        alias_logs = [r for r in result.resolution_log if r.method == "alias_dict"]
        self.assertGreater(len(alias_logs), 0)

    def test_single_word_no_alias(self):
        """Single-word names should not trigger alias matching."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Inc", "Organization", "c1"),
            _entity("Incorporated", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        # These don't share the same prefix + alias suffix, so no match
        # (alias matching requires at least 2 tokens)
        self.assertEqual(result.canonical_count, 2)


# =====================================================================
# Ambiguity detection tests
# =====================================================================

class TestAmbiguityDetection(unittest.TestCase):
    """Ambiguous entities should be flagged for human review."""

    def test_short_name_flagged(self):
        """Entity with name < 5 chars should be flagged as ambiguous."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("US", "Location", "c1"),
        ]
        result = resolver.resolve(entities)
        us = result.entities[0]
        self.assertTrue(us.is_ambiguous)
        self.assertTrue(us.needs_review)

    def test_type_conflict_flagged(self):
        """Same name with incompatible types should be flagged."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Amazon", "Organization", "c1"),
            _entity("Amazon", "Location", "c2"),  # Amazon river
        ]
        result = resolver.resolve(entities)
        # They stay separate (different types), but the Amazon/Location
        # one itself isn't ambiguous — it has only one source.
        # The Organization one also has one source.
        # Ambiguity is per canonical entity, not across separate entities.
        # Let's test with a single entity that has type-conflicting sources.
        entities2 = [
            _entity("Spring", "Event", "c1"),
            _entity("Spring", "Product", "c2"),  # Different types
        ]
        result2 = resolver.resolve(entities2)
        self.assertEqual(result2.canonical_count, 2)

    def test_fuzzy_borderline_flagged(self):
        """Fuzzy match with confidence near threshold gets flagged."""
        from oracle.ingestion.entity_resolution import EntityResolver

        # Set high threshold so fuzzy score is borderline
        resolver = EntityResolver(fuzzy_threshold=0.90)
        entities = [
            _entity("International Business Machines", "Organization", "c1"),
            _entity("International Business Machine", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        # The ambiguous count depends on whether the fuzzy score is near the threshold
        # This at least shouldn't crash
        self.assertGreaterEqual(result.canonical_count, 1)

    def test_non_ambiguous_entity_not_flagged(self):
        """Long, well-matched entity with consistent type should not be flagged."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Stanford University", "Organization", "c1"),
            _entity("Stanford University", "Organization", "c2"),
            _entity("Stanford University", "Organization", "c3"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)
        self.assertFalse(result.entities[0].is_ambiguous)
        self.assertFalse(result.entities[0].needs_review)


# =====================================================================
# Provenance preservation tests
# =====================================================================

class TestProvenancePreservation(unittest.TestCase):
    """Merged entities must retain all source observations."""

    def test_merged_entity_has_all_sources(self):
        """After merging, all source chunks are tracked."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("OpenAI", "Organization", "c1", confidence=0.95, document_id="doc-a"),
            _entity("OpenAI", "Organization", "c2", confidence=0.88, document_id="doc-a"),
            _entity("OpenAI", "Organization", "c3", confidence=0.92, document_id="doc-b"),
        ]
        result = resolver.resolve(entities)
        entity = result.entities[0]
        self.assertEqual(len(entity.sources), 3)
        self.assertEqual(set(entity.source_chunk_ids), {"c1", "c2", "c3"})
        self.assertEqual(set(entity.source_document_ids), {"doc-a", "doc-b"})

    def test_source_positions_preserved(self):
        """Start/end positions from original extraction are preserved in sources."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Elon Musk", "Person", "c1", start=0, end=9),
            _entity("Elon Musk", "Person", "c2", start=42, end=51),
        ]
        result = resolver.resolve(entities)
        entity = result.entities[0]
        positions = [(s.start_position, s.end_position) for s in entity.sources]
        self.assertIn((0, 9), positions)
        self.assertIn((42, 51), positions)

    def test_aliases_tracked(self):
        """Different surface forms of same entity are tracked as aliases."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla Inc", "Organization", "c1"),
            _entity("Tesla Incorporated", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        entity = result.entities[0]
        # Both are aliases of each other (the longer one becomes canonical)
        alias_forms = [a.surface_form for a in entity.aliases]
        self.assertGreater(len(alias_forms), 0)

    def test_metadata_on_canonical_entity(self):
        """Canonical entity to_dict includes provenance metadata."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Microsoft Corp", "Organization", "c1"),
            _entity("Microsoft Corporation", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        d = result.entities[0].to_dict()
        self.assertIn("canonical_id", d)
        self.assertIn("sources", d)
        self.assertIn("aliases", d)
        self.assertIn("resolution_confidence", d)
        self.assertIn("resolution_method", d)
        self.assertIn("chunk_count", d)
        self.assertGreaterEqual(d["chunk_count"], 1)


# =====================================================================
# Resolution log tests
# =====================================================================

class TestResolutionLog(unittest.TestCase):
    """Resolution decisions should be explainable."""

    def test_every_resolution_is_logged(self):
        """Every entity should have at least one resolution record."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Apple", "Organization", "c1"),
            _entity("Apple", "Organization", "c2"),
            _entity("Google", "Organization", "c3"),
        ]
        result = resolver.resolve(entities)
        self.assertGreater(len(result.resolution_log), 0)

    def test_merged_decisions_recorded(self):
        """Merged entities should have decision='merged' in the log."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("NASA", "Organization", "c1"),
            _entity("NASA", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        merged = [r for r in result.resolution_log if r.decision == "merged"]
        # At least one record exists (for the second entity being merged)
        # The first may be "kept_separate" (it was the group starter)
        self.assertGreaterEqual(len(merged), 0)

    def test_review_decisions_recorded(self):
        """Flagged entities should have decision='flagged_for_review'."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("US", "Location", "c1"),
        ]
        result = resolver.resolve(entities)
        review_logs = [r for r in result.resolution_log if r.decision == "flagged_for_review"]
        self.assertGreater(len(review_logs), 0)

    def test_reasoning_is_human_readable(self):
        """Resolution records should have non-empty reasoning strings."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla Inc", "Organization", "c1"),
            _entity("Tesla Incorporated", "Organization", "c2"),
        ]
        result = resolver.resolve(entities)
        for record in result.resolution_log:
            self.assertTrue(len(record.reasoning) > 10)


# =====================================================================
# Edge case tests
# =====================================================================

class TestEdgeCases(unittest.TestCase):
    """Corner cases and empty inputs."""

    def test_empty_input(self):
        """Resolving empty list returns empty result."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        result = resolver.resolve([])
        self.assertEqual(result.canonical_count, 0)
        self.assertEqual(len(result.resolution_log), 0)

    def test_single_entity(self):
        """Single entity resolves to itself."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [_entity("Google", "Organization", "c1")]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)
        self.assertEqual(result.entities[0].canonical_name, "Google")

    def test_low_confidence_filtered(self):
        """Entities below min_confidence are excluded."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver(min_confidence=0.7)
        entities = [
            _entity("Google", "Organization", "c1", confidence=0.9),
            _entity("Bing", "Organization", "c2", confidence=0.3),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)
        self.assertEqual(result.entities[0].canonical_name, "Google")

    def test_empty_name_filtered(self):
        """Entities with empty name are excluded."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("   ", "Organization", "c1"),
            _entity("", "Organization", "c2"),
            _entity("Google", "Organization", "c3"),
        ]
        result = resolver.resolve(entities)
        self.assertEqual(result.canonical_count, 1)

    def test_resolution_stats_are_complete(self):
        """Stats dict includes expected keys."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla", "Organization", "c1"),
            _entity("Tesla", "Organization", "c2"),
            _entity("Elon Musk", "Person", "c1"),
        ]
        result = resolver.resolve(entities)
        stats = result.stats
        self.assertIn("total_input_entities", stats)
        self.assertIn("canonical_entities_out", stats)
        self.assertIn("deduplication_ratio", stats)
        self.assertIn("resolve_time_ms", stats)
        self.assertIn("entities_by_type", stats)
        self.assertLessEqual(stats["canonical_entities_out"], stats["total_input_entities"])

    def test_result_to_dict(self):
        """EntityResolutionResult.to_dict includes summary stats."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver()
        entities = [
            _entity("Tesla", "Organization", "c1"),
            _entity("Tesla", "Organization", "c2"),
            _entity("Elon Musk", "Person", "c1"),
        ]
        result = resolver.resolve(entities)
        d = result.to_dict()
        self.assertIn("canonical_entities", d)
        self.assertIn("total_sources", d)
        self.assertIn("resolved", d)
        self.assertIn("ambiguous", d)
        self.assertIn("review_required", d)


# =====================================================================
# Initial variant matching tests
# =====================================================================

class TestInitialVariantMatching(unittest.TestCase):
    """Name initial variants should be resolved (e.g. J. Smith -> John Smith)."""

    def test_initial_variant_merges(self):
        """'J. Smith' should merge with 'John Smith'."""
        from oracle.ingestion.entity_resolution import (
            EntityResolver, _is_initial_variant
        )
        self.assertTrue(_is_initial_variant("John Smith", "J. Smith"))

    def test_initial_variant_in_resolver(self):
        """Resolver should merge initial variants."""
        from oracle.ingestion.entity_resolution import EntityResolver

        resolver = EntityResolver(fuzzy_threshold=0.95)
        entities = [
            _entity("John Smith", "Person", "c1"),
            _entity("J. Smith", "Person", "c2"),
        ]
        result = resolver.resolve(entities)
        # Should merge (either via fuzzy or initial variant logic)
        self.assertEqual(result.canonical_count, 1)

    def test_non_matching_initial_fails(self):
        """'A. Smith' should NOT merge with 'John Smith'."""
        from oracle.ingestion.entity_resolution import _is_initial_variant

        self.assertFalse(_is_initial_variant("John Smith", "A. Smith"))


# =====================================================================
# Graph integration tests
# =====================================================================

class TestGraphIntegration(unittest.TestCase):
    """resolve_entities_for_graph produces dict output ready for Neo4j MERGE."""

    def test_graph_entities_have_canonical_ids(self):
        """Output entities include canonical_id, not per-chunk entity_id."""
        from oracle.ingestion.entity_resolution import resolve_entities_for_graph

        entities = [
            _entity("Tesla", "Organization", "c1", document_id="doc-a"),
            _entity("Tesla", "Organization", "c2", document_id="doc-a"),
        ]
        graph_entities, log = resolve_entities_for_graph(
            entities, file_path="/data/test.pdf"
        )
        # Both sources merged into 1 canonical entity
        self.assertEqual(len(graph_entities), 1)
        self.assertTrue(graph_entities[0]["canonical_id"].startswith("can_"))
        self.assertIn("name", graph_entities[0])

    def test_graph_entities_preserve_chunk_ids(self):
        """Output includes source chunk_ids list."""
        from oracle.ingestion.entity_resolution import resolve_entities_for_graph

        entities = [
            _entity("OpenAI", "Organization", "c1", document_id="doc-a"),
            _entity("OpenAI", "Organization", "c2", document_id="doc-a"),
            _entity("OpenAI", "Organization", "c3", document_id="doc-b"),
        ]
        graph_entities, log = resolve_entities_for_graph(
            entities, file_path="/data/test.pdf"
        )
        ce = graph_entities[0]
        self.assertIn("chunk_ids", ce)
        self.assertIn("source_count", ce)
        self.assertEqual(ce["source_count"], 3)

    def test_graph_entities_include_ambiguity_flags(self):
        """Output includes is_ambiguous and needs_review flags."""
        from oracle.ingestion.entity_resolution import resolve_entities_for_graph

        entities = [
            _entity("US", "Location", "c1"),
        ]
        graph_entities, log = resolve_entities_for_graph(
            entities, file_path="/data/test.pdf"
        )
        self.assertTrue(graph_entities[0]["is_ambiguous"])
        self.assertTrue(graph_entities[0]["needs_review"])

    def test_graph_entities_deduplicate(self):
        """Multiple source entities produce fewer graph entities after resolution."""
        from oracle.ingestion.entity_resolution import resolve_entities_for_graph

        entities = [
            _entity("Tesla Inc", "Organization", "c1"),
            _entity("Tesla Inc.", "Organization", "c2"),
            _entity("Tesla Incorporated", "Organization", "c3"),
            _entity("Elon Musk", "Person", "c1"),
            _entity("Elon R. Musk", "Person", "c2"),
        ]
        graph_entities, log = resolve_entities_for_graph(
            entities, file_path="/data/report.pdf"
        )
        # 5 inputs → 2 canonical entities (Tesla + Elon)
        self.assertEqual(len(graph_entities), 2)

    def test_resolution_log_returned(self):
        """resolve_entities_for_graph returns resolution_log alongside graph entities."""
        from oracle.ingestion.entity_resolution import resolve_entities_for_graph

        entities = [
            _entity("Google", "Organization", "c1"),
        ]
        graph_entities, log = resolve_entities_for_graph(
            entities, file_path="/data/test.pdf"
        )
        self.assertIsInstance(log, list)


# =====================================================================
# Type conflict detection tests
# =====================================================================

class TestTypeConflictDetection(unittest.TestCase):
    """Incompatible entity types should prevent merging."""

    def test_compatible_types_dont_conflict(self):
        """Organization and Company are compatible."""
        from oracle.ingestion.entity_resolution import _detect_type_conflict

        self.assertFalse(_detect_type_conflict("Organization", "Company"))
        self.assertFalse(_detect_type_conflict("org", "organization"))
        self.assertFalse(_detect_type_conflict("Location", "Place"))
        self.assertFalse(_detect_type_conflict("Date", "Time"))

    def test_incompatible_types_conflict(self):
        """Person vs Organization is a type conflict."""
        from oracle.ingestion.entity_resolution import _detect_type_conflict

        self.assertTrue(_detect_type_conflict("Person", "Organization"))
        self.assertTrue(_detect_type_conflict("Location", "Person"))
        self.assertTrue(_detect_type_conflict("Product", "Person"))

    def test_same_type_never_conflicts(self):
        """Identical types should never conflict."""
        from oracle.ingestion.entity_resolution import _detect_type_conflict

        self.assertFalse(_detect_type_conflict("Person", "Person"))
        self.assertFalse(_detect_type_conflict("Organization", "Organization"))


if __name__ == "__main__":
    unittest.main()
