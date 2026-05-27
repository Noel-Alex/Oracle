"""
ORACLE Entity Resolution and Deduplication

Merges duplicate entities across documents and chunks into canonical Entity records.
Handles exact matches, fuzzy matches, aliases, and ambiguous cases with provenance
preservation and explainable resolution decisions.

Module API
----------
EntityResolver -- resolve entities from a batch of extracted entities
- resolve(entities) -> EntityResolutionResult
- get_resolution_log() -> list[ResolutionRecord]
- get_canonical_map() -> dict[canonical_id, CanonicalEntity]

Data structures
---------------
CanonicalEntity -- merged entity with provenance, aliases, and resolution metadata
ResolutionRecord -- single resolution decision with explainable reasoning
EntityResolutionResult -- full resolution output with statistics
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# ── Defaults ────────────────────────────────────────────────────────────────

DEFAULT_EXACT_CONFIDENCE = 1.0
DEFAULT_FUZZY_THRESHOLD = 0.85
DEFAULT_FUZZY_CONFIDENCE = 0.7
DEFAULT_AMBIGUITY_THRESHOLD = 0.65
DEFAULT_ALIAS_THRESHOLD = 0.95
MIN_CONFIDENCE_FOR_MERGE = 0.5

# ── Data structures ─────────────────────────────────────────────────────────


@dataclass
class SourceReference:
    """Tracks where a canonical entity was observed."""
    chunk_id: str
    document_id: str
    original_text: str
    original_type: str
    confidence: float
    start_position: int
    end_position: int


@dataclass
class AliasRecord:
    """A known alias variation of a canonical entity."""
    surface_form: str
    entity_type: str
    source: str  # "fuzzy_match" | "alias_dict" | "human_review"
    confidence: float


@dataclass
class CanonicalEntity:
    """
    Merged canonical entity that may represent multiple surface forms
    observed across chunks/documents.

    Provenance is preserved: every source observation is tracked.
    """
    canonical_id: str
    canonical_name: str
    entity_type: str
    aliases: List[AliasRecord] = field(default_factory=list)
    sources: List[SourceReference] = field(default_factory=list)
    resolution_confidence: float = 1.0
    resolution_method: str = "exact"  # exact | fuzzy | alias | ambiguous | unresolved
    is_ambiguous: bool = False
    needs_review: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def surface_forms(self) -> List[str]:
        """All text variations that map to this canonical entity."""
        forms = [self.canonical_name]
        forms.extend(a.surface_form for a in self.aliases)
        return forms

    @property
    def source_chunk_ids(self) -> List[str]:
        """Unique chunk ids where this entity was observed."""
        seen = set()
        result = []
        for s in self.sources:
            if s.chunk_id not in seen:
                seen.add(s.chunk_id)
                result.append(s.chunk_id)
        return result

    @property
    def source_document_ids(self) -> List[str]:
        """Unique document ids where this entity was observed."""
        seen = set()
        result = []
        for s in self.sources:
            if s.document_id not in seen:
                seen.add(s.document_id)
                result.append(s.document_id)
        return result

    def add_source(self, source: SourceReference) -> None:
        """Add a provenance reference."""
        self.sources.append(source)

    def add_alias(self, alias: AliasRecord) -> None:
        """Add an alias variation."""
        self.aliases.append(alias)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize for graph writes or JSON output."""
        return {
            "canonical_id": self.canonical_id,
            "name": self.canonical_name,
            "entity_type": self.entity_type,
            "aliases": [
                {"surface_form": a.surface_form, "type": a.entity_type, "source": a.source, "confidence": a.confidence}
                for a in self.aliases
            ],
            "sources": [
                {
                    "chunk_id": s.chunk_id,
                    "document_id": s.document_id,
                    "original_text": s.original_text,
                    "confidence": s.confidence,
                }
                for s in self.sources
            ],
            "resolution_confidence": self.resolution_confidence,
            "resolution_method": self.resolution_method,
            "is_ambiguous": self.is_ambiguous,
            "needs_review": self.needs_review,
            "chunk_count": len(self.source_chunk_ids),
            "document_count": len(self.source_document_ids),
        }


@dataclass
class ResolutionRecord:
    """
    A single resolution decision with explainable reasoning.
    Each record answers: "why did we merge (or not merge) these entities?"
    """
    record_id: str
    source_entities: List[str]  # original entity texts
    canonical_entity_id: str
    canonical_name: str
    decision: str  # "merged" | "kept_separate" | "flagged_for_review"
    method: str  # "exact" | "fuzzy" | "alias_dict" | "ambiguous"
    confidence: float
    reasoning: str  # human-readable explanation


@dataclass
class EntityResolutionResult:
    """Full output of an entity resolution run."""
    entities: List[CanonicalEntity]
    resolution_log: List[ResolutionRecord]
    stats: Dict[str, Any]

    @property
    def canonical_count(self) -> int:
        return len(self.entities)

    @property
    def resolved_count(self) -> int:
        return sum(1 for r in self.resolution_log if r.decision == "merged")

    @property
    def ambiguous_count(self) -> int:
        return sum(1 for e in self.entities if e.is_ambiguous)

    @property
    def review_required_count(self) -> int:
        return sum(1 for e in self.entities if e.needs_review)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "canonical_entities": len(self.entities),
            "total_sources": sum(len(e.sources) for e in self.entities),
            "resolved": self.resolved_count,
            "ambiguous": self.ambiguous_count,
            "review_required": self.review_required_count,
            "stats": self.stats,
        }


# ── Helper functions ────────────────────────────────────────────────────────

# Common alias patterns that should be resolved to the same entity
# These are heuristic rules, not a complete dictionary.
_ALIAS_PATTERNS: Dict[str, List[str]] = {
    "inc": ["inc", "incorporated"],
    "corp": ["corp", "corporation"],
    "ltd": ["ltd", "limited"],
    "llc": ["llc"],
    "co": ["co", "company"],
    "dr": ["dr", "doctor"],
    "mr": ["mr", "mister"],
    "mrs": ["mrs", "missus"],
    "prof": ["prof", "professor"],
    "united_states": ["united states", "us", "usa", "united states of america"],
    "united_kingdom": ["united kingdom", "uk", "great britain"],
    "european_union": ["european union", "eu"],
    "artificial intelligence": ["ai", "machine intelligence"],
}

# Punctuated abbreviation shortcuts (pre-normalized).
# These map common punctuated forms directly to canonical aliases.
_PUNCT_ALIASES: Dict[str, str] = {
    "a.i.": "artificial intelligence",
    "u.s.": "united_states",
    "u.k.": "united_kingdom",
    "e.u.": "european_union",
    "inc.": "inc",
    "ltd.": "ltd",
    "corp.": "corp",
    "llc.": "l.l.c.",
    "co.": "co",
    "dr.": "dr",
    "mr.": "mr",
    "mrs.": "mrs",
    "prof.": "prof",
}


def _normalize_text(text: str) -> str:
    """Normalize text for comparison: lowercase, strip punctuation, collapse spaces."""
    text = text.lower().strip()
    text = re.sub(r'[^\w\s]', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


# Build the alias reverse lookup after normalize_text is defined.
_ALIAS_REVERSE: Dict[str, str] = {}
for canonical, variants in _ALIAS_PATTERNS.items():
    norm_canonical = _normalize_text(canonical)
    for variant in variants:
        norm_variant = _normalize_text(variant)
        _ALIAS_REVERSE[norm_variant] = norm_canonical
        # Also map the punctuated form directly
        if '.' in variant:
            _ALIAS_REVERSE[variant.lower()] = norm_canonical

# Add explicit punctuated abbreviation mappings
for punct_form, canonical in _PUNCT_ALIASES.items():
    _ALIAS_REVERSE[punct_form.lower()] = _normalize_text(canonical)


def _fuzzy_ratio(a: str, b: str) -> float:
    """SequenceMatcher similarity ratio between two strings."""
    return SequenceMatcher(None, a, b).ratio()


def _is_initial_variant(full_name: str, short_name: str) -> bool:
    """Check if short_name is an initial-based variant of full_name.

    E.g., 'John Smith' vs 'J. Smith', 'J Smith'
    """
    full_parts = full_name.split()
    short_parts = short_name.split()

    if len(full_parts) < 2 or len(short_parts) < 2:
        return False

    # Surnames should match
    if _normalize_text(full_parts[-1]) != _normalize_text(short_parts[-1]):
        return False

    # First name: full vs initial
    first = full_parts[0].lower().rstrip('.')
    short_first = short_parts[0].lower().rstrip('.')
    if len(short_first) == 1 and first.startswith(short_first):
        return True

    return False


def _canonical_id_for_entity(
    name: str,
    entity_type: str,
    document_id: Optional[str] = None,
) -> str:
    """Generate a canonical entity ID independent of chunk provenance.

    Uses (name, type) for the canonical ID, optionally scoped to document.
    This allows the same entity across chunks to share one ID.
    """
    raw = f"{name.lower().strip()}||{entity_type.lower().strip()}"
    if document_id:
        raw += f"||{document_id}"
    return "can_" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def _detect_type_conflict(type_a: str, type_b: str) -> bool:
    """Detect if two entity types are potentially conflicting.

    Some type differences are acceptable (ORG vs COMPANY are synonyms),
    others are red flags (PERSON vs ORGANIZATION).
    """
    compatible_groups = [
        {"organization", "org", "company", "corporation", "business", "enterprise"},
        {"person", "people", "human", "individual"},
        {"location", "loc", "place", "address"},
        {"gpe", "geopolitical entity", "country", "city", "state"},
        {"date", "time", "datetime", "temporal"},
        {"product", "artifact", "work_of_art"},
    ]

    type_a_lower = type_a.lower().strip()
    type_b_lower = type_b.lower().strip()

    if type_a_lower == type_b_lower:
        return False

    for group in compatible_groups:
        if type_a_lower in group and type_b_lower in group:
            return False

    return True


# ── Main resolver ───────────────────────────────────────────────────────────

class EntityResolver:
    """
    Resolve entities extracted from multiple chunks/documents into canonical entities.

    Resolution pipeline:
    1. Exact matching: identical (normalized_name, entity_type) across chunks.
    2. Alias dictionary matching: known abbreviation patterns (Inc., Corp., etc.).
    3. Fuzzy matching: Levenshtein-like similarity on normalized text.
    4. Ambiguity detection: short names with multiple type conflicts are flagged.
    5. Provenance aggregation: all source observations are preserved.

    The resolver is stateless between resolve() calls — it can be reused.
    """

    def __init__(
        self,
        fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
        alias_threshold: float = DEFAULT_ALIAS_THRESHOLD,
        ambiguity_threshold: float = DEFAULT_AMBIGUITY_THRESHOLD,
        min_confidence: float = MIN_CONFIDENCE_FOR_MERGE,
        alias_dict: Optional[Dict[str, List[str]]] = None,
    ):
        """
        Args:
            fuzzy_threshold: Minimum fuzzy score for auto-merge (0.0-1.0).
            alias_threshold: Minimum similarity for alias-based resolution.
            ambiguity_threshold: Below this, entity is flagged as ambiguous.
            min_confidence: Minimum extraction confidence to consider an entity.
            alias_dict: Custom alias dictionary {canonical: [variants, ...]}.
        """
        self.fuzzy_threshold = fuzzy_threshold
        self.alias_threshold = alias_threshold
        self.ambiguity_threshold = ambiguity_threshold
        self.min_confidence = min_confidence

        # Build lookup tables from alias dictionary
        self._alias_lookup: Dict[str, List[str]] = dict(_ALIAS_PATTERNS)
        self._alias_reverse: Dict[str, str] = dict(_ALIAS_REVERSE)
        if alias_dict:
            for canonical, variants in alias_dict.items():
                norm = _normalize_text(canonical)
                self._alias_lookup[norm] = [_normalize_text(v) for v in variants]
                for v in variants:
                    self._alias_reverse[_normalize_text(v)] = norm

        # Resolution state (reset each resolve() call)
        self._resolution_log: List[ResolutionRecord] = []
        self._record_counter = 0

    def _next_record_id(self) -> str:
        self._record_counter += 1
        return f"res_{self._record_counter:04d}"

    def resolve(
        self,
        entities: List[Dict[str, Any]],
    ) -> EntityResolutionResult:
        """
        Resolve a list of extracted entities into canonical entities.

        Args:
            entities: List of dicts from extraction, each with:
                - name/text: entity surface form
                - type/entity_type: entity type
                - chunk_id: source chunk
                - document_id: source document (optional, derived from file_path)
                - confidence: extraction confidence (default 0.5)
                - start_position, end_position: span in text (optional)

        Returns:
            EntityResolutionResult with canonical entities and resolution log.
        """
        start = time.monotonic()
        self._resolution_log = []
        self._record_counter = 0

        # Filter and normalize input
        valid_entities = []
        for e in entities:
            name = e.get("name", e.get("text", ""))
            entity_type = e.get("type", e.get("entity_type", "Unknown"))
            confidence = e.get("confidence", 0.5)
            chunk_id = e.get("chunk_id", "")

            if not name.strip() or confidence < self.min_confidence:
                continue

            valid_entities.append({
                "name": name,
                "entity_type": entity_type,
                "chunk_id": chunk_id,
                "document_id": e.get("document_id", ""),
                "confidence": confidence,
                "start_position": e.get("start_position", 0),
                "end_position": e.get("end_position", 0),
            })

        # Group entities by canonical resolution key
        # Phase 1: Build resolution groups
        groups: Dict[str, List[Dict[str, Any]]] = {}
        name_to_group: Dict[str, str] = {}

        for entity in valid_entities:
            norm_name = _normalize_text(entity["name"])
            entity_type = entity["entity_type"]
            matched_group = None

            # 1a. Exact match on (normalized_name, type)
            exact_key = f"{norm_name}||{entity_type.lower()}"
            if exact_key in name_to_group:
                matched_group = name_to_group[exact_key]
                groups[matched_group].append(entity)
                continue

            # 1b. Alias dictionary match
            alias_canonical = self._expand_alias_canonical(norm_name)
            if alias_canonical:
                # Build the alias group key using the normalized alias name
                alias_key = f"{alias_canonical}||{entity_type.lower()}"
                # Also check against the normalized form of the canonical (for names like
                # "united_states" vs "united states" which normalize differently)
                alias_norm = _normalize_text(alias_canonical.replace('_', ' '))
                alias_key_norm = f"{alias_norm}||{entity_type.lower()}"

                alias_matched = False
                for check_key in [alias_key, alias_key_norm]:
                    if check_key in name_to_group:
                        matched_group = name_to_group[check_key]
                        groups[matched_group].append(entity)
                        self._log_resolution(
                            source_entities=[entity["name"], alias_canonical],
                            canonical_id=matched_group,
                            canonical_name=groups[matched_group][0]["name"],
                            decision="merged",
                            method="alias_dict",
                            confidence=self.alias_threshold,
                            reasoning=f"'{entity['name']}' resolved to '{alias_canonical}' via alias dictionary",
                        )
                        alias_matched = True
                        break  # break out of check_key loop

                if alias_matched:
                    continue  # continue to next entity (skip fuzzy/new group)

                # No matching group found — create one under the alias key
                groups[alias_key] = [entity]
                name_to_group[alias_key] = alias_key

            # 1c. Fuzzy match against existing group names
            best_match = None
            best_score = 0.0
            for group_key, group_entities in groups.items():
                if not group_entities:
                    continue
                rep = group_entities[0]
                rep_norm = _normalize_text(rep["name"])
                score = _fuzzy_ratio(norm_name, rep_norm)

                # Also check initial variant
                if score < self.fuzzy_threshold:
                    if _is_initial_variant(rep["name"], entity["name"]) or \
                       _is_initial_variant(entity["name"], rep["name"]):
                        score = max(score, self.fuzzy_threshold)  # always merge initial variants

                if score >= self.fuzzy_threshold and score > best_score:
                    # Check type compatibility
                    if not _detect_type_conflict(entity_type, rep["entity_type"]):
                        best_match = group_key
                        best_score = score

            if best_match:
                matched_group = best_match
                groups[best_match].append(entity)
                name_to_group[exact_key] = best_match
                self._log_resolution(
                    source_entities=[entity["name"], groups[best_match][0]["name"]],
                    canonical_id=best_match,
                    canonical_name=groups[best_match][0]["name"],
                    decision="merged",
                    method="fuzzy",
                    confidence=best_score,
                    reasoning=f"'{entity['name']}' merged with '{groups[best_match][0]['name']}' (similarity={best_score:.2f})",
                )
                continue

            # 1d. No match: create new group
            groups[exact_key] = [entity]
            name_to_group[exact_key] = exact_key
            self._log_resolution(
                source_entities=[entity["name"]],
                canonical_id=exact_key,
                canonical_name=entity["name"],
                decision="kept_separate",
                method="exact",
                confidence=1.0,
                reasoning=f"'{entity['name']}' is unique — no matching entity found",
            )

        # Phase 2: Build CanonicalEntity objects from groups
        canonical_entities = []
        for group_key, group_entities in groups.items():
            canonical = self._build_canonical_entity(group_key, group_entities)
            canonical_entities.append(canonical)

        # Phase 3: Ambiguity detection and review flagging
        canonical_entities = self._detect_ambiguity(canonical_entities)

        elapsed = (time.monotonic() - start) * 1000

        # Phase 4: Compute statistics
        type_counts: Dict[str, int] = {}
        for e in canonical_entities:
            type_counts[e.entity_type] = type_counts.get(e.entity_type, 0) + 1

        stats = {
            "total_input_entities": len(valid_entities),
            "canonical_entities_out": len(canonical_entities),
            "deduplication_ratio": round(
                len(canonical_entities) / max(len(valid_entities), 1), 4
            ),
            "resolve_time_ms": round(elapsed, 2),
            "entities_by_type": type_counts,
            "ambiguous_count": sum(1 for e in canonical_entities if e.is_ambiguous),
            "review_required_count": sum(1 for e in canonical_entities if e.needs_review),
        }

        return EntityResolutionResult(
            entities=canonical_entities,
            resolution_log=list(self._resolution_log),
            stats=stats,
        )

    def _expand_alias_canonical(self, normalized_name: str) -> Optional[str]:
        """Expand a surface form to its canonical alias form.

        Resolution order:
        1. Exact multi-token lookup: the full normalized name maps to a canonical.
        2. Last-token suffix expansion: 'Tesla Inc' → 'Tesla inc'.
        3. Single-token direct lookup: 'us' → 'united_states'.
        4. Custom single-token aliases (from user-supplied alias_dict).

        Organization type suffixes (Inc, Corp, Ltd) are ONLY expanded when
        used as the last token of a multi-token name to avoid false positives.
        """
        parts = normalized_name.split()

        # Step 1: Exact multi-token lookup in reverse dictionary
        if len(parts) >= 2:
            if normalized_name in self._alias_reverse:
                return self._alias_reverse[normalized_name]
            # Step 2: Last-token suffix expansion
            last_token = parts[-1]
            if last_token in self._alias_reverse:
                canonical_suffix = self._alias_reverse[last_token]
                prefix = ' '.join(parts[:-1])
                return f"{prefix} {canonical_suffix}"

        # Step 3: Single-token lookup
        if len(parts) == 1:
            token = parts[0]
            if token in self._alias_reverse:
                canonical = self._alias_reverse[token]
                # Allow single-token expansion for:
                # a) Country/global abbreviations (built-in)
                # b) Custom aliases (from user-supplied alias_dict that aren't org suffixes)
                country_aliases = {
                    "united_states", "united_kingdom", "european_union",
                    "artificial intelligence",
                }
                if canonical in country_aliases:
                    return canonical
                # Also allow built-in org suffixes that are in _ALIAS_PATTERNS
                # (these will only trigger if the user explicitly sets up that alias)
                # But skip the default org suffixes to avoid false positives on
                # single-word names like 'Inc' or 'Corp'.
                # Custom aliases that the user added are in _alias_lookup but not
                # in the built-in _ALIAS_PATTERNS.
        return None

    def _build_canonical_entity(
        self,
        group_key: str,
        entities: List[Dict[str, Any]],
    ) -> CanonicalEntity:
        """Build a CanonicalEntity from a resolution group."""
        # Pick the longest name as canonical (most informative)
        sorted_by_length = sorted(entities, key=lambda e: len(e["name"]), reverse=True)
        canonical_name = sorted_by_length[0]["name"]
        entity_type = sorted_by_length[0]["entity_type"]

        # Build the canonical ID
        doc_ids = set(e.get("document_id", "") for e in entities)
        doc_id_for_hash = sorted(doc_ids)[0] if doc_ids and "" not in doc_ids else None
        canonical_id = _canonical_id_for_entity(canonical_name, entity_type, doc_id_for_hash)

        # Determine resolution method across the group
        if len(entities) == 1:
            resolution_method = "exact"
            resolution_confidence = 1.0
        else:
            # Check if any alias or fuzzy matching was used
            methods_used = [
                r.method
                for r in self._resolution_log
                if r.canonical_entity_id == canonical_id or canonical_id in r.canonical_entity_id
            ]
            if "alias_dict" in methods_used:
                resolution_method = "alias"
            elif "fuzzy" in methods_used:
                resolution_method = "fuzzy"
            else:
                resolution_method = "exact"

            # Average confidence of all sources
            source_confidences = [e["confidence"] for e in entities]
            resolution_confidence = sum(source_confidences) / len(source_confidences)

        # Build source references and aliases
        canonical = CanonicalEntity(
            canonical_id=canonical_id,
            canonical_name=canonical_name,
            entity_type=entity_type,
            resolution_confidence=resolution_confidence,
            resolution_method=resolution_method,
        )

        for entity in entities:
            source = SourceReference(
                chunk_id=entity["chunk_id"],
                document_id=entity.get("document_id", ""),
                original_text=entity["name"],
                original_type=entity["entity_type"],
                confidence=entity["confidence"],
                start_position=entity.get("start_position", 0),
                end_position=entity.get("end_position", 0),
            )
            canonical.add_source(source)

            # Track aliases (different from canonical name)
            norm_canonical = _normalize_text(canonical_name)
            norm_entity = _normalize_text(entity["name"])
            if norm_entity != norm_canonical and norm_entity not in {
                _normalize_text(a.surface_form) for a in canonical.aliases
            }:
                canonical.add_alias(AliasRecord(
                    surface_form=entity["name"],
                    entity_type=entity["entity_type"],
                    source="fuzzy_match" if resolution_method == "fuzzy" else "alias_dict",
                    confidence=resolution_confidence,
                ))

        return canonical

    def _detect_ambiguity(
        self,
        entities: List[CanonicalEntity],
    ) -> List[CanonicalEntity]:
        """Detect ambiguous entities and flag them for review.

        Ambiguity signals:
        1. Short name (< 5 chars) with type conflict from another entity.
        2. Entity that fuzzy-matched with low confidence near the threshold.
        3. Same name appearing with multiple incompatible types.
        """
        for entity in entities:
            reasons = []

            # Signal 1: Short name
            if len(_normalize_text(entity.canonical_name)) < 5:
                reasons.append(f"short name '{entity.canonical_name}' ({len(_normalize_text(entity.canonical_name))} chars)")

            # Signal 2: Multiple types across sources
            source_types = set(s.original_type.lower() for s in entity.sources)
            if len(source_types) > 1:
                # Check for genuine type conflicts
                type_list = sorted(source_types)
                for i in range(len(type_list)):
                    for j in range(i + 1, len(type_list)):
                        if _detect_type_conflict(type_list[i], type_list[j]):
                            reasons.append(f"type conflict: {type_list[i]} vs {type_list[j]}")
                            break

            # Signal 3: Resolution method is fuzzy with borderline confidence
            if entity.resolution_method == "fuzzy" and \
               entity.resolution_confidence < self.fuzzy_threshold + 0.05:
                reasons.append(f"fuzzy match with borderline confidence ({entity.resolution_confidence:.2f})")

            # Signal 4: Entity appears across multiple documents with different contexts
            if len(entity.source_document_ids) > 1:
                # Check if the entity appears with very different source confidences
                confidences = [s.confidence for s in entity.sources]
                if max(confidences) - min(confidences) > 0.4:
                    reasons.append(f"wide confidence spread ({min(confidences):.2f} - {max(confidences):.2f}) across sources")

            if reasons:
                entity.is_ambiguous = True
                entity.needs_review = True
                entity.metadata["ambiguity_reasons"] = reasons
                entity.resolution_method = "ambiguous"

                self._log_resolution(
                    source_entities=entity.surface_forms[:3],
                    canonical_id=entity.canonical_id,
                    canonical_name=entity.canonical_name,
                    decision="flagged_for_review",
                    method="ambiguous",
                    confidence=entity.resolution_confidence,
                    reasoning=f"Ambiguous: {'; '.join(reasons)}",
                )

        return entities

    def _log_resolution(self, **kwargs: Any) -> None:
        """Append a resolution record to the log."""
        record = ResolutionRecord(
            record_id=self._next_record_id(),
            source_entities=kwargs.get("source_entities", []),
            canonical_entity_id=kwargs["canonical_id"],
            canonical_name=kwargs["canonical_name"],
            decision=kwargs["decision"],
            method=kwargs["method"],
            confidence=kwargs["confidence"],
            reasoning=kwargs["reasoning"],
        )
        self._resolution_log.append(record)

    def get_canonical_map(self) -> Dict[str, CanonicalEntity]:
        """Return a map of canonical_id -> CanonicalEntity.

        Must be called after resolve().
        """
        return {e.canonical_id: e for e in getattr(self, "_last_result", [])}

    def get_resolution_log(self) -> List[ResolutionRecord]:
        """Return the full resolution log.

        Must be called after resolve().
        """
        return list(getattr(self, "_resolution_log", []))


# ── Postgres Entity Deduplicator ─────────────────────────────────────────

import json

class PostgresEntityDeduplicator:
    def __init__(self, pool, threshold: float = 0.85):
        self.pool = pool
        self.threshold = threshold

    async def stage_and_dedup(
        self,
        entities: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Perform cross-document deduplication against Postgres entity_staging."""
        if not entities:
            return []

        resolved_entities = []
        
        async with self.pool.connection() as conn:
            for e in entities:
                name = e["name"]
                entity_type = e["entity_type"]
                norm_name = _normalize_text(name)
                
                # Check for existing match in database
                import psycopg
                cur = conn.cursor(row_factory=psycopg.rows.dict_row)
                await cur.execute(
                    """
                    SELECT canonical_id, name, aliases, source_docs, source_chunks, confidence, metadata
                    FROM entity_staging
                    WHERE entity_type = %s AND (
                        name_normalized = %s OR
                        similarity(name_normalized, %s) >= %s
                    )
                    ORDER BY similarity(name_normalized, %s) DESC
                    LIMIT 1
                    """,
                    (entity_type, norm_name, norm_name, self.threshold, norm_name)
                )
                match = await cur.fetchone()
                
                new_aliases = set(e.get("aliases", []))
                new_aliases.add(name)
                
                new_docs = {e["document_id"]} if e.get("document_id") else set()
                new_chunks = set(e.get("chunk_ids", []))
                if e.get("chunk_id"):
                    new_chunks.add(e["chunk_id"])
                
                confidence = e.get("confidence", 0.5)

                if match:
                    m_id = match["canonical_id"]
                    m_name = match["name"]
                    m_aliases = set(match["aliases"] or [])
                    m_docs = set(match["source_docs"] or [])
                    m_chunks = set(match["source_chunks"] or [])
                    m_conf = match["confidence"] or 0.5

                    # Merge attributes
                    merged_aliases = list(m_aliases.union(new_aliases))
                    merged_docs = list(m_docs.union(new_docs))
                    merged_chunks = list(m_chunks.union(new_chunks))
                    merged_name = m_name if m_conf >= confidence else name
                    merged_conf = max(m_conf, confidence)

                    # Update database record
                    await cur.execute(
                        """
                        UPDATE entity_staging
                        SET name = %s,
                            aliases = %s::jsonb,
                            source_docs = %s::jsonb,
                            source_chunks = %s::jsonb,
                            confidence = %s,
                            updated_at = NOW()
                        WHERE canonical_id = %s
                        """,
                        (
                            merged_name,
                            json.dumps(merged_aliases),
                            json.dumps(merged_docs),
                            json.dumps(merged_chunks),
                            merged_conf,
                            m_id
                        )
                    )
                    
                    # Update local entity dict
                    resolved_e = dict(e)
                    resolved_e["canonical_id"] = m_id
                    resolved_e["name"] = merged_name
                    resolved_entities.append(resolved_e)
                else:
                    # No match - insert new record
                    canonical_id = e["canonical_id"]
                    if not canonical_id or not canonical_id.startswith("can_"):
                        canonical_id = f"can_{hashlib.sha256(norm_name.encode()).hexdigest()[:16]}"
                    
                    await cur.execute(
                        """
                        INSERT INTO entity_staging (
                            canonical_id, name, name_normalized, entity_type,
                            aliases, source_docs, source_chunks, confidence
                        ) VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s)
                        ON CONFLICT (canonical_id) DO UPDATE SET
                            source_docs = entity_staging.source_docs || EXCLUDED.source_docs,
                            source_chunks = entity_staging.source_chunks || EXCLUDED.source_chunks,
                            updated_at = NOW()
                        """,
                        (
                            canonical_id,
                            name,
                            norm_name,
                            entity_type,
                            json.dumps(list(new_aliases)),
                            json.dumps(list(new_docs)),
                            json.dumps(list(new_chunks)),
                            confidence
                        )
                    )
                    
                    resolved_e = dict(e)
                    resolved_e["canonical_id"] = canonical_id
                    resolved_entities.append(resolved_e)
                    
        return resolved_entities


# ── Integration helper for graph writes ─────────────────────────────────────────

def resolve_entities_for_graph(
    entities: List[Dict[str, Any]],
    file_path: Optional[str] = None,
    document_id: Optional[str] = None,
    resolver: Optional[EntityResolver] = None,
) -> Tuple[List[Dict[str, Any]], List[ResolutionRecord]]:
    """
    Resolve entities and return graph-ready dicts with canonical IDs.

    This is the bridge between extraction output and the graph writer.
    It replaces per-chunk entity IDs with canonical ones while preserving
    provenance via the entity's sources list.

    Args:
        entities: Raw extraction entities (from entity_extraction.py output).
        file_path: Source file path (for document_id derivation).
        document_id: Pre-computed document ID (overrides file_path).
        resolver: Optional custom EntityResolver instance.

    Returns:
        Tuple of (resolved_entities_for_graph, resolution_log).
        resolved_entities_for_graph is a list of dicts ready for MERGE into Neo4j:
            {canonical_id, name, entity_type, chunk_id, confidence, ...}
    """
    if resolver is None:
        resolver = EntityResolver()

    # Enrich entities with document_id if not present
    from oracle.knowledge_graph import _document_id

    if document_id is None and file_path is not None:
        document_id = _document_id(file_path)

    for e in entities:
        if not e.get("document_id") and document_id:
            e["document_id"] = document_id

    result = resolver.resolve(entities)

    # Convert canonical entities to graph-ready dicts
    # Each canonical entity produces ONE graph write; chunk provenance is tracked
    # via a consolidated chunk_ids list rather than per-chunk entity rows.
    graph_entities = []
    for ce in result.entities:
        # Use the highest-confidence source for the graph write confidence
        best_source = max(ce.sources, key=lambda s: s.confidence)

        graph_entities.append({
            "canonical_id": ce.canonical_id,
            "name": ce.canonical_name,
            "entity_type": ce.entity_type,
            "type": ce.entity_type,
            "chunk_id": best_source.chunk_id,
            "document_id": best_source.document_id,
            "confidence": ce.resolution_confidence,
            "source_count": len(ce.sources),
            "chunk_ids": ce.source_chunk_ids[:10],  # cap for serialization
            "aliases": [a.surface_form for a in ce.aliases],
            "is_ambiguous": ce.is_ambiguous,
            "needs_review": ce.needs_review,
        })

    return graph_entities, result.resolution_log
