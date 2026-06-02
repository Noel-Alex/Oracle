"""
ORACLE Relationship Inference Engine

Infers typed relationships between classified entities based on co-occurrence
patterns in chunk text. This module replaces/generates the generic :RELATES_TO
edges with semantically typed relationships inferred from keyword and phrase
patterns in the surrounding text.

The engine uses a pure pattern-based approach (no LLM) with configurable
confidence thresholds. Each relationship carries its evidence (signal words)
for downstream explainability.

Relationship types follow a consistent naming convention:
  - Person → Person:   KNOWS, ASSOCIATE_OF, EMPLOYED_BY, REPRESENTED_BY,
                        TRAVELED_WITH, CORRESPONDED_WITH
  - Person → Org:      WORKS_FOR, DIRECTED, REPRESENTED
  - Person → Location: RESIDES_AT, VISITED, OWNS
  - Person → Flight:   PASSENGER_ON, PILOTED
  - Person → Event:    ATTENDED, TESTIFIED_AT, ORGANIZED
  - Org → Org:         SUBSIDIARY_OF, FUNDED_BY
  - Org → Location:    BASED_IN, OWNS
  - Event → Location:  OCCURRED_AT
  - Event → Date:      OCCURRED_ON
  - FinancialRecord → Person/Org: FROM_ENTITY, TO_ENTITY

Module API
----------
RelationshipInferenceEngine
  - infer_relationships(entities, chunk_text, chunk_id) -> list[dict]
  - infer_all_from_chunk(entities, chunk_text, chunk_id) -> RelationshipInferenceResult

infer_relationships_for_graph(entities, chunk_text, chunk_id) -> dict
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

import structlog

logger = structlog.get_logger()

# ── Defaults ──────────────────────────────────────────────────────────────────

DEFAULT_CONFIDENCE_THRESHOLD = 0.5
DEFAULT_GENERIC_CONFIDENCE = 0.3
GENERIC_RELATIONSHIP_TYPE = ":RELATES_TO"

# ── Normalized label constants (lowercase, used for rule key lookups) ─────────

LABEL_PERSON = "person"
LABEL_ORGANIZATION = "organization"
LABEL_LOCATION = "location"
LABEL_FLIGHT = "flight"
LABEL_EVENT = "event"
LABEL_DATE = "date"
LABEL_FINANCIAL_RECORD = "financialrecord"
LABEL_MONEY = "money"

# ── Data structures ───────────────────────────────────────────────────────────


@dataclass
class RelationshipInferenceResult:
    """Full output of a relationship inference run for a single chunk.

    Attributes:
        typed_relationships: Relationships with a specific type inferred
            via pattern matching.
        generic_relationships: Fallback :RELATES_TO relationships for entity
            pairs where no pattern matched.
        stats: Counts of typed and generic relationships produced.
        chunk_id: The chunk these relationships were inferred from.
    """

    typed_relationships: List[Dict[str, Any]] = field(default_factory=list)
    generic_relationships: List[Dict[str, Any]] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)
    chunk_id: str = ""

    @property
    def total_relationships(self) -> int:
        return len(self.typed_relationships) + len(self.generic_relationships)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "typed_count": len(self.typed_relationships),
            "generic_count": len(self.generic_relationships),
            "total_count": self.total_relationships,
            "stats": self.stats,
            "typed_relationships": self.typed_relationships,
            "generic_relationships": self.generic_relationships,
        }


# ── Pattern rule type ─────────────────────────────────────────────────────────

@dataclass
class PatternRule:
    """A single pattern-based relationship inference rule.

    Attributes:
        source_label: Normalized label for the source entity category
            (e.g., "person", "organization").
        target_label: Normalized label for the target entity category.
        relationship_type: The inferred relationship type string
            (e.g., "KNOWS", "WORKS_FOR").
        patterns: List of keyword/phrase patterns that trigger this rule.
            Each pattern is a compiled regex for case-insensitive matching.
        confidence: Confidence score assigned to this rule match (0.0–1.0).
    """

    source_label: str
    target_label: str
    relationship_type: str
    patterns: List[re.Pattern]
    confidence: float

    def matches(self, text_lower: str) -> List[str]:
        """Check if any pattern matches the text and return matched phrases.

        Args:
            text_lower: Chunk text already lowercased for matching.

        Returns:
            List of matched substrings (empty if no match).
        """
        matches = []
        for pat in self.patterns:
            found = pat.findall(text_lower)
            matches.extend(found)
        return matches


# ── Relationship Inference Engine ─────────────────────────────────────────────


class RelationshipInferenceEngine:
    """Infers typed relationships between classified entities from chunk text.

    Uses a comprehensive set of pattern rules mapping
    (entity_a_label, entity_b_label, keyword_patterns) → relationship_type.
    Each rule is direction-sensitive; reversed pairs with the same pattern
    produce an inverse relationship (appended _OF or adjusted accordingly).

    Attributes:
        confidence_threshold: Minimum confidence required to emit a typed
            relationship. Relationships below this threshold are dropped.
        _rules: Internal list of PatternRule instances.
        _rules_by_key: Lookup index keyed by (source_label, target_label).
    """

    def __init__(self, confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD):
        self.confidence_threshold = confidence_threshold
        self._rules: List[PatternRule] = []
        self._rules_by_key: Dict[Tuple[str, str], List[PatternRule]] = {}
        self._build_rules()

    # ── Rule construction ─────────────────────────────────────────────────

    @staticmethod
    def _compile(phrases: List[str]) -> List[re.Pattern]:
        """Compile a list of keyword phrases into word-boundary regex patterns.

        Single-word phrases of 4+ characters are matched as left-anchored
        prefixes (``\\b{phrase}``) so morphological variants (plurals,
        -ing, -ed) are also matched.  Short words (3 chars or fewer) and
        multi-word phrases use full word boundaries to avoid false positives.
        """
        patterns = []
        for phrase in phrases:
            escaped = re.escape(phrase)
            if " " in phrase or len(phrase) <= 3:
                # Multi-word phrase or very short word: full boundaries.
                pat = re.compile(rf"\b{escaped}\b", re.IGNORECASE)
            else:
                # Single word, 4+ chars: left-anchored prefix.
                # e.g. "know" matches "knows", "knowing", "known"
                pat = re.compile(rf"\b{escaped}", re.IGNORECASE)
            patterns.append(pat)
        return patterns

    def _add_rule(
        self,
        source_label: str,
        target_label: str,
        relationship_type: str,
        phrases: List[str],
        confidence: float,
    ) -> None:
        """Register a pattern rule and index it.

        Rules are indexed bidirectionally when source and target labels differ,
        so that reversed entity pairs can also be matched (with appropriate
        relationship type adjustment).
        """
        rule = PatternRule(
            source_label=source_label,
            target_label=target_label,
            relationship_type=relationship_type,
            patterns=self._compile(phrases),
            confidence=confidence,
        )
        self._rules.append(rule)
        key = (source_label, target_label)
        self._rules_by_key.setdefault(key, []).append(rule)

        # For asymmetric labels, also index for the reverse lookup
        # so the engine can try both orderings.
        if source_label != target_label:
            rev_key = (target_label, source_label)
            self._rules_by_key.setdefault(rev_key, []).append(rule)

    def _build_rules(self) -> None:
        """Construct all pattern-based inference rules.

        Rules are grouped by (source_label, target_label) and ordered
        from highest confidence to lowest for earliest-match-wins semantics.
        """

        # ── Person → Person ────────────────────────────────────────────────

        self._add_rule(
            LABEL_PERSON, LABEL_PERSON, "REPRESENTED_BY",
            ["attorney", "lawyer", "represented", "counsel",
             "legal representation"],
            confidence=0.85,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_PERSON, "INVESTIGATOR_OF",
            ["investigated", "reviewed", "inspected", "audited",
             "examined", "probed", "looked into"],
            confidence=0.82,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_PERSON, "TRAVELED_WITH",
            ["traveled with", "flew with", "accompanied", "passenger"],
            confidence=0.80,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_PERSON, "CUSTODY_OF",
            ["custody of", "supervised", "guarded", "watched over",
             "monitored", "responsible for"],
            confidence=0.78,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_PERSON, "EMPLOYED_BY",
            ["worked for", "employed by", "staff", "household",
             "butler", "maid", "servant"],
            confidence=0.75,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_PERSON, "CORRESPONDED_WITH",
            ["email", "letter", "correspondence", "wrote to", "sent to",
             "contacted", "communicated with"],
            confidence=0.70,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_PERSON, "ASSOCIATE_OF",
            ["associate", "partner", "co-conspirator", "worked with",
             "co-defendant", "accomplice"],
            confidence=0.70,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_PERSON, "KNOWS",
            ["know", "acquainted", "friend", "colleague", "associate"],
            confidence=0.60,
        )

        # ── Person → Organization ──────────────────────────────────────────

        self._add_rule(
            LABEL_PERSON, LABEL_ORGANIZATION, "UNDER_CUSTODY_OF",
            ["custody of", "supervision of", "care of",
             "inmate of", "prisoner of", "detainee of",
             "incarcerated by", "held by", "confined by"],
            confidence=0.88,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_ORGANIZATION, "INVESTIGATED_BY",
            ["investigated by", "reviewed by", "audited by",
             "inspected by", "examined by"],
            confidence=0.82,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_ORGANIZATION, "DIRECTED",
            ["director", "board member", "founder", "CEO",
             "president of", "chairman"],
            confidence=0.85,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_ORGANIZATION, "WORKS_FOR",
            ["works for", "employee", "employed by", "staff at",
             "partner at", "served as", "acting"],
            confidence=0.80,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_ORGANIZATION, "REPRESENTED",
            ["represented", "counsel for", "attorney for"],
            confidence=0.80,
        )

        # ── Person → Location ──────────────────────────────────────────────

        self._add_rule(
            LABEL_PERSON, LABEL_LOCATION, "INCARCERATED_AT",
            ["incarcerated at", "housed at", "detained at", "held at",
             "confined at", "imprisoned at", "jailed at", "inmate at",
             "prisoner at", "cell at", "custody at", "placed in"],
            confidence=0.88,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_LOCATION, "RESIDES_AT",
            ["resides", "lives at", "home at", "residence", "address"],
            confidence=0.75,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_LOCATION, "OWNS",
            ["owns", "property", "purchased", "acquired", "estate"],
            confidence=0.70,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_LOCATION, "VISITED",
            ["visited", "traveled to", "stayed at", "went to",
             "arrived at"],
            confidence=0.65,
        )

        # ── Person → Flight ────────────────────────────────────────────────

        self._add_rule(
            LABEL_PERSON, LABEL_FLIGHT, "PASSENGER_ON",
            ["passenger", "passenger manifest", "boarded", "flight log"],
            confidence=0.90,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_FLIGHT, "PILOTED",
            ["pilot", "captain", "flew"],
            confidence=0.85,
        )

        # ── Person → Event ─────────────────────────────────────────────────

        self._add_rule(
            LABEL_PERSON, LABEL_EVENT, "VICTIM_OF",
            ["victim of", "died of", "suicide of", "death of",
             "found dead", "found unresponsive", "hanged",
             "attempted suicide", "attempted to", "killed in"],
            confidence=0.88,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_EVENT, "TESTIFIED_AT",
            ["testified", "testimony", "deposition", "sworn", "oath"],
            confidence=0.85,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_EVENT, "SUBJECT_OF",
            ["subject of", "target of", "focus of", "investigation into"],
            confidence=0.80,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_EVENT, "ORGANIZED",
            ["organized", "arranged", "hosted", "planned", "scheduled"],
            confidence=0.75,
        )
        self._add_rule(
            LABEL_PERSON, LABEL_EVENT, "ATTENDED",
            ["attended", "present at", "participated", "was at"],
            confidence=0.70,
        )

        # ── Organization → Organization ────────────────────────────────────

        self._add_rule(
            LABEL_ORGANIZATION, LABEL_ORGANIZATION, "SUBSIDIARY_OF",
            ["subsidiary", "owned by", "parent company", "holding"],
            confidence=0.80,
        )
        self._add_rule(
            LABEL_ORGANIZATION, LABEL_ORGANIZATION, "FUNDED_BY",
            ["funded", "donation", "grant", "financed by", "paid by"],
            confidence=0.75,
        )

        # ── Organization → Location ────────────────────────────────────────

        self._add_rule(
            LABEL_ORGANIZATION, LABEL_LOCATION, "FACILITY_AT",
            ["facility at", "center in", "institution in",
             "prison in", "jail in", "located in",
             "office in", "headquarters in"],
            confidence=0.82,
        )
        self._add_rule(
            LABEL_ORGANIZATION, LABEL_LOCATION, "BASED_IN",
            ["headquarters", "based in", "located in", "office in",
             "registered in"],
            confidence=0.80,
        )
        self._add_rule(
            LABEL_ORGANIZATION, LABEL_LOCATION, "OWNS",
            ["owns", "property", "acquired", "real estate"],
            confidence=0.70,
        )

        # ── Event → Location ───────────────────────────────────────────────

        self._add_rule(
            LABEL_EVENT, LABEL_LOCATION, "OCCURRED_AT",
            ["held at", "took place at", "occurred at", "venue",
             "location", "found in", "found at", "discovered at",
             "discovered in", "happened at", "happened in"],
            confidence=0.75,
        )

        # ── Event → Date ───────────────────────────────────────────────────

        self._add_rule(
            LABEL_EVENT, LABEL_DATE, "OCCURRED_ON",
            ["occurred on", "happened on", "took place on",
             "found on", "discovered on", "dated", "reported on"],
            confidence=0.80,
        )

        # ── FinancialRecord → Person / Organization ────────────────────────

        self._add_rule(
            LABEL_FINANCIAL_RECORD, LABEL_PERSON, "FROM_ENTITY",
            ["from", "paid by", "transfer from", "sent by"],
            confidence=0.70,
        )
        self._add_rule(
            LABEL_FINANCIAL_RECORD, LABEL_ORGANIZATION, "FROM_ENTITY",
            ["from", "paid by", "transfer from", "sent by"],
            confidence=0.70,
        )
        self._add_rule(
            LABEL_FINANCIAL_RECORD, LABEL_PERSON, "TO_ENTITY",
            ["to", "paid to", "transfer to", "sent to"],
            confidence=0.70,
        )
        self._add_rule(
            LABEL_FINANCIAL_RECORD, LABEL_ORGANIZATION, "TO_ENTITY",
            ["to", "paid to", "transfer to", "sent to"],
            confidence=0.70,
        )

    # ── Label resolution helpers ──────────────────────────────────────────

    @staticmethod
    def _resolve_label(entity: Dict[str, Any]) -> str:
        """Extract a normalized entity label from an entity dict.

        Precedence: graph_label > entity_type > type.

        Args:
            entity: Entity dict with optional graph_label, entity_type,
                or type keys.

        Returns:
            Lowercase normalized label, or empty string if unresolvable.
        """
        for key in ("graph_label", "entity_type", "type"):
            val = entity.get(key, "")
            if val:
                return val.strip().lower()
        return ""

    @staticmethod
    def _resolve_name(entity: Dict[str, Any]) -> str:
        """Extract the canonical name from an entity dict.

        Precedence: name > canonical_name > text.
        Collapses whitespace (including embedded newlines from PDF extraction).

        Args:
            entity: Entity dict.

        Returns:
            Entity name string, or empty string if unresolvable.
        """
        for key in ("name", "canonical_name", "text"):
            val = entity.get(key, "")
            if val:
                return re.sub(r"\s+", " ", str(val)).strip()
        return ""

    # ── Core inference logic ──────────────────────────────────────────────

    def _match_rules(
        self,
        source_label: str,
        target_label: str,
        text_lower: str,
    ) -> Tuple[Optional[str], float, List[str]]:
        """Find the best-matching rule for a given label pair and text.

        Rules are evaluated in definition order (highest confidence first).
        The first matching rule wins, and its signal words are returned.

        Args:
            source_label: Normalized label of the source entity.
            target_label: Normalized label of the target entity.
            text_lower: Lowercased chunk text.

        Returns:
            Tuple of (relationship_type or None, confidence, signal_words).
        """
        rules = self._rules_by_key.get((source_label, target_label), [])
        best_type: Optional[str] = None
        best_conf: float = 0.0
        best_signals: List[str] = []

        for rule in rules:
            signals = rule.matches(text_lower)
            if signals:
                # First match wins (rules are ordered by confidence descending
                # within each group).  But we still take the highest confidence
                # among all matching rules in the group.
                if rule.confidence > best_conf:
                    best_conf = rule.confidence
                    best_type = rule.relationship_type
                    best_signals = list(dict.fromkeys(signals))  # dedup, keep order

                    # If we already hit a 1.0 confidence rule, stop.
                    if best_conf >= 1.0:
                        break

        return best_type, best_conf, best_signals

    def _extract_signal_words(
        self, patterns: List[re.Pattern], text_lower: str
    ) -> List[str]:
        """Extract the actual matched substrings from the text.

        Args:
            patterns: Compiled regex patterns that matched.
            text_lower: Lowercased chunk text.

        Returns:
            Deduplicated list of matched signal strings.
        """
        signals: List[str] = []
        seen: Set[str] = set()
        for pat in patterns:
            for match in pat.finditer(text_lower):
                word = match.group(0).strip().lower()
                if word and word not in seen:
                    seen.add(word)
                    signals.append(word)
        return signals

    def infer_relationships(
        self,
        entities: List[Dict[str, Any]],
        chunk_text: str,
        chunk_id: str,
    ) -> List[Dict[str, Any]]:
        """Infer typed relationships for a set of co-occurring entities.

        Processes all unique unordered pairs of entities within the provided
        list, applying pattern rules to each pair.  Only relationships with
        confidence >= the engine's confidence_threshold are returned.

        Args:
            entities: List of classified entity dicts.  Each entity must have
                at least a name (or text) and a graph_label / entity_type / type
                to participate in inference.
            chunk_text: The raw text of the chunk where these entities co-occur.
            chunk_id: Identifier of the chunk (used as evidence_chunk_id).

        Returns:
            List of relationship dicts, each containing:
                - source_entity_name: str
                - target_entity_name: str
                - source_graph_label: str
                - target_graph_label: str
                - relationship_type: str
                - confidence: float
                - method: str ("pattern_based")
                - evidence_chunk_id: str
                - signal_words: List[str]
        """
        if len(entities) < 2:
            return []

        relationships: List[Dict[str, Any]] = []
        text_lower = chunk_text.lower()
        n = len(entities)

        for i in range(n):
            ent_a = entities[i]
            label_a = self._resolve_label(ent_a)
            name_a = self._resolve_name(ent_a)
            if not label_a or not name_a:
                continue

            for j in range(i + 1, n):
                ent_b = entities[j]
                label_b = self._resolve_label(ent_b)
                name_b = self._resolve_name(ent_b)
                if not label_b or not name_b:
                    continue

                # Try (a→b) direction first
                rel_type, confidence, signals = self._match_rules(
                    label_a, label_b, text_lower,
                )

                if rel_type is not None and confidence >= self.confidence_threshold:
                    relationships.append({
                        "source_entity_name": name_a,
                        "target_entity_name": name_b,
                        "source_graph_label": label_a,
                        "target_graph_label": label_b,
                        "relationship_type": rel_type,
                        "confidence": confidence,
                        "method": "pattern_based",
                        "evidence_chunk_id": chunk_id,
                        "signal_words": signals,
                    })
                    continue

                # Try reversed (b→a) direction
                rel_type, confidence, signals = self._match_rules(
                    label_b, label_a, text_lower,
                )
                if rel_type is not None and confidence >= self.confidence_threshold:
                    relationships.append({
                        "source_entity_name": name_b,
                        "target_entity_name": name_a,
                        "source_graph_label": label_b,
                        "target_graph_label": label_a,
                        "relationship_type": rel_type,
                        "confidence": confidence,
                        "method": "pattern_based",
                        "evidence_chunk_id": chunk_id,
                        "signal_words": signals,
                    })

        logger.debug(
            "relationship_inference_complete",
            chunk_id=chunk_id,
            entity_count=len(entities),
            typed_count=len(relationships),
        )

        return relationships

    def infer_all_from_chunk(
        self,
        entities: List[Dict[str, Any]],
        chunk_text: str,
        chunk_id: str,
    ) -> RelationshipInferenceResult:
        """Process ALL entity pairs in a chunk and return a full result.

        Entity pairs that match a pattern rule produce typed relationships.
        All remaining pairs with no pattern match generate generic
        :RELATES_TO fallback edges with confidence 0.3.

        Args:
            entities: List of classified entity dicts co-occurring in the chunk.
            chunk_text: The raw text of the chunk.
            chunk_id: Identifier of the chunk.

        Returns:
            RelationshipInferenceResult with typed_relationships,
            generic_relationships, and stats.
        """
        typed = self.infer_relationships(entities, chunk_text, chunk_id)

        # Track which pairs already have a typed relationship
        typed_pairs: Set[Tuple[str, str]] = set()
        for rel in typed:
            pair = (rel["source_entity_name"], rel["target_entity_name"])
            typed_pairs.add(pair)
            # Also track the reverse, since generic is undirected
            typed_pairs.add((rel["target_entity_name"], rel["source_entity_name"]))

        # Generate generic :RELATES_TO for all remaining pairs
        generic: List[Dict[str, Any]] = []
        n = len(entities)
        for i in range(n):
            name_a = self._resolve_name(entities[i])
            label_a = self._resolve_label(entities[i])
            if not name_a or not label_a:
                continue
            for j in range(i + 1, n):
                name_b = self._resolve_name(entities[j])
                label_b = self._resolve_label(entities[j])
                if not name_b or not label_b:
                    continue
                if (name_a, name_b) in typed_pairs:
                    continue
                generic.append({
                    "source_entity_name": name_a,
                    "target_entity_name": name_b,
                    "source_graph_label": label_a,
                    "target_graph_label": label_b,
                    "relationship_type": GENERIC_RELATIONSHIP_TYPE,
                    "confidence": DEFAULT_GENERIC_CONFIDENCE,
                    "method": "pattern_based",
                    "classified": False,
                    "evidence_chunk_id": chunk_id,
                    "signal_words": [],
                })

        result = RelationshipInferenceResult(
            typed_relationships=typed,
            generic_relationships=generic,
            stats={
                "typed_count": len(typed),
                "generic_count": len(generic),
                "total_entities": len(entities),
                "total_pairs_evaluated": len(typed) + len(generic),
            },
            chunk_id=chunk_id,
        )

        logger.info(
            "infer_all_from_chunk_complete",
            chunk_id=chunk_id,
            entities=len(entities),
            typed=len(typed),
            generic=len(generic),
        )

        return result


# ── Convenience function ──────────────────────────────────────────────────────


def infer_relationships_for_graph(
    entities: List[Dict[str, Any]],
    chunk_text: str,
    chunk_id: str,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> Dict[str, Any]:
    """Infer relationships and return a graph-ready dict.

    This is the primary convenience entry point for integration with the
    graph write pipeline.  It returns a dict with ``typed`` and ``generic``
    relationship lists, ready for consumption by GraphWorker or downstream
    graph writing logic.

    Args:
        entities: List of classified entity dicts co-occurring in the chunk.
        chunk_text: The raw text of the chunk.
        chunk_id: Identifier of the chunk.
        confidence_threshold: Minimum confidence for typed relationships
            (default 0.5).

    Returns:
        Dict with keys:
            - typed: List of typed relationship dicts.
            - generic: List of generic :RELATES_TO relationship dicts.
    """
    engine = RelationshipInferenceEngine(
        confidence_threshold=confidence_threshold,
    )
    result = engine.infer_all_from_chunk(entities, chunk_text, chunk_id)

    return {
        "typed": result.typed_relationships,
        "generic": result.generic_relationships,
    }
