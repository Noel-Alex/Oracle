"""
ORACLE Entity Classifier — GLiNER Label to FalkorDB Node Type Mapping

Maps raw GLiNER entity labels to concrete FalkorDB node types for the Epstein
documents knowledge graph, implementing multi-label nodes of the form
:Entity:<SpecificType> (e.g. :Entity:Person, :Entity:Organization).

Sub-classification applies heuristics to GLiNER's coarse labels:
- "organization"     → org_type (law_firm, bank, shell_company, charity, government_agency)
- "location" / "gpe" → loc_type (island, city, country, property, facility)
- "event"            → event_type (deposition, meeting, arrest, settlement, filing)
- "law"              → LegalCase if case-number pattern detected, else Organization
- "money"            → FinancialRecord with parsed amount
- "norp"/"language"  → Organization
- Unclassified       → Entity (generic fallback)

Module API
----------
classify_entity(entity, chunk_text)          -> dict  (single entity enrichment)
classify_entities_batch(entities, chunk_texts) -> list (bulk enrichment)
get_entity_properties(entity)                 -> dict  (type-specific property defaults)
enrich_entities_for_graph(entities, chunk_texts) -> list (main pipeline integration)
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# GLiNER label → FalkorDB graph label mapping
LABEL_MAP: Dict[str, str] = {
    "person": "Person",
    "organization": "Organization",
    "location": "Location",
    "gpe": "Location",
    "date": "Date",
    "event": "Event",
    "money": "FinancialRecord",
    "law": "Organization",       # default; re-classified to LegalCase when pattern matches
    "facility": "Location",      # treated as Location with loc_type="facility"
    "norp": "Organization",
    "language": "Organization",
    "product": "Entity",
    "work_of_art": "Entity",
}

# Graph labels that represent specific subtypes
# Used for multi-label nodes: :Entity:<SpecificType>
ENTITY_LABELS: set = {
    "Person", "Organization", "Location", "Flight", "Event",
    "FinancialRecord", "LegalCase", "ContactInfo", "Date",
}

# Case number regex: matches docket-style patterns.
# Examples: 08-1234-CV, 2:09-cv-00023, 10 CR 12345, 08-12345-CV
# Matches: digits, separator, case-type, optional separator + trailing digits.
_CASE_NUMBER_RE = re.compile(
    r'\b\d+[-: ]*(cv|cr|misc)(?:[-: ]*\d+)?\b',
    re.IGNORECASE,
)
# Secondary pattern: case type at end (e.g. 08-1234-CV, 1:23-MISC)
_CASE_NUMBER_SUFFIX_RE = re.compile(
    r'\b\d+[-: ]\d+[-: ](cv|cr|misc)\b',
    re.IGNORECASE,
)

# Amount / currency extraction: $1,234.56, 5000 USD, EUR 10000
_AMOUNT_RE = re.compile(
    r'(?:\$\s*)?([\d,]+(?:\.\d{1,2})?)\s*(?:USD|EUR|GBP|CHF|JPY|AUD|CAD)?',
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(
    r'\b(USD|EUR|GBP|CHF|JPY|AUD|CAD)\b',
    re.IGNORECASE,
)

# Organization sub-classification patterns.
# Dict ordering determines priority when multiple subtypes match.
# law_firm > government_agency > charity > shell_company > bank
_ORG_PATTERNS: Dict[str, List[str]] = {
    "law_firm": [
        r'\bllp\b', r'\blaw\b', r'\blegal\b', r'\battorney\b',
        r'\bcounsel\b', r'\bfirm\b', r'\blitigation\b',
    ],
    "government_agency": [
        r'\bdepartment\b', r'\bagency\b', r'\bbureau\b',
        r'\bfbi\b', r'\bdoj\b', r'\bsec\b', r'\bcourt\b',
        r'\bcommission\b', r'\bgovernment\b', r'\bfederal\b',
        r'\bstate\b', r'\busao\b', r'\bfdic\b',
        r'\burgent\b', r'\bresponse\b', r'\btask force\b',
    ],
    "charity": [
        r'\bfoundation\b', r'\bcharity\b', r'\bfund\b',
        r'\bnonprofit\b', r'\bnon-profit\b', r'\bcharitable\b',
    ],
    "shell_company": [
        r'\binc\b', r'\bllc\b', r'\bl\.l\.c\.?\b', r'\bltd\b',
        r'\bcorp\b', r'\bcorporation\b', r'\blimited\b',
        r'\bco\.?\b', r'\bholdings?\b', r'\bgroup\b',
    ],
    "bank": [
        r'\bbank\b(?!ruptcy)', r'\btrust\b', r'\bfinancial\b',
        r'\bcapital\b', r'\binvestment\b', r'\bbanking\b',
        r'\bcredit\b',
    ],
}

# Location sub-classification patterns
_LOC_PATTERNS: Dict[str, List[str]] = {
    "island": [
        r'\bisland\b', r'\bisle\b', r'\bcay\b', r'\bkey\b',
        r'\barchipelago\b', r'\batoll\b',
    ],
    "city": [
        r'\bcity\b', r'\btown\b', r'\bmetro\b', r'\bmetropolitan\b',
        r'\bdowntown\b',
    ],
    "country": [
        r'\bcountry\b', r'\bnation\b', r'\bkingdom\b',
        r'\brepublic\b', r'\bstate of\b', r'\bemirates?\b',
    ],
    "property": [
        r'\bproperty\b', r'\bestate\b', r'\branch\b', r'\bvilla\b',
        r'\bcompound\b', r'\bresidence\b', r'\bmansion\b',
        r'\bapartment\b', r'\bcondo\b', r'\bpenthouse\b',
        r'\btownhouse\b', r'\bhouse\b', r'\bhome\b',
    ],
    "facility": [
        r'\bprison\b', r'\bjail\b', r'\bfacility\b', r'\bcourthouse\b',
        r'\bcorrectional\b', r'\bdetention\b', r'\bpenitentiary\b',
        r'\bairport\b', r'\bair base\b', r'\bairfield\b',
    ],
}

# Event sub-classification patterns
_EVENT_PATTERNS: Dict[str, List[str]] = {
    "deposition": [
        r'\bdeposition\b', r'\bdepose\b', r'\bhearing\b',
        r'\btestimony\b', r'\btestified\b', r'\btestifying\b',
        r'\bdeponent\b', r'\bsworn\b', r'\boath\b',
    ],
    "meeting": [
        r'\bmeeting\b', r'\bsummit\b', r'\bconference\b',
        r'\bgathering\b', r'\breception\b', r'\bdinner\b',
        r'\bnegotiation\b', r'\bgala\b',
    ],
    "arrest": [
        r'\barrest\b', r'\braid\b', r'\bdetention\b',
        r'\bbusted\b', r'\bapprehended\b', r'\bseized\b',
        r'\bwarrant\b',
    ],
    "settlement": [
        r'\bsettlement\b', r'\bplea\b', r'\bagreement\b',
        r'\bplea deal\b', r'\bconsent\b', r'\bdecree\b',
        r'\bnon-prosecution\b', r'\bnon prosecution\b',
    ],
    "filing": [
        r'\bfiling\b', r'\blawsuit\b', r'\bcomplaint\b',
        r'\bindictment\b', r'\bcharged\b', r'\bprosecution\b',
        r'\bappeal\b', r'\bmotion\b', r'\bpetition\b',
    ],
}

# ── Default property schemas by graph label ────────────────────────────────

_DEFAULT_PROPERTIES: Dict[str, Dict[str, Any]] = {
    "Person": {
        "aliases": [],
        "role": "other",
        "dob": "",
        "nationality": "",
    },
    "Organization": {
        "aliases": [],
        "org_type": "other",
        "jurisdiction": "",
    },
    "Location": {
        "aliases": [],
        "loc_type": "generic",
    },
    "Flight": {
        "flight_number": "",
        "tail_number": "",
        "aircraft_type": "",
        "departure_location": "",
        "arrival_location": "",
        "departure_time": "",
        "arrival_time": "",
        "passenger_count": 0,
    },
    "Event": {
        "event_type": "other",
        "date": "",
        "location": "",
        "participants": [],
        "description": "",
    },
    "FinancialRecord": {
        "amount": 0.0,
        "currency": "USD",
        "date": "",
        "record_type": "other",
        "from_entity": "",
        "to_entity": "",
    },
    "LegalCase": {
        "case_number": "",
        "court": "",
        "jurisdiction": "",
        "filing_date": "",
        "status": "",
        "case_type": "other",
        "parties": [],
        "judge": "",
    },
    "ContactInfo": {
        "contact_type": "other",
        "value": "",
    },
    "Date": {
        "date_value": "",
        "date_precision": "exact",
        "description": "",
    },
    "Entity": {},
}

# ISO date normalization: try common formats
_DATE_PATTERNS = [
    # ISO 8601
    (re.compile(r'^(\d{4})-(\d{2})-(\d{2})$'), None),  # handled as groups
    # US slash: MM/DD/YYYY or M/D/YYYY
    (re.compile(r'^(\d{1,2})/(\d{1,2})/(\d{4})$'), None),  # handled as groups
    # Long form: Month DD, YYYY
    (re.compile(
        r'^(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s*(\d{4})$',
        re.IGNORECASE,
    ), None),  # handled specially
    # DD Month YYYY
    (re.compile(
        r'^(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})$',
        re.IGNORECASE,
    ), None),  # handled specially
]

_MONTH_MAP: Dict[str, int] = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _normalize_entity_dict(entity: dict) -> dict:
    """Normalize an entity dict, handling both 'name' and 'text' keys."""
    normalized = dict(entity)
    if "name" not in normalized and "text" in normalized:
        normalized["name"] = normalized["text"]
    elif "text" not in normalized and "name" in normalized:
        normalized["text"] = normalized["name"]
    return normalized


def _get_entity_text(entity: dict) -> str:
    """Extract the entity text/name from an entity dict."""
    return entity.get("name", entity.get("text", ""))


def _get_entity_type(entity: dict) -> str:
    """Extract the GLiNER entity_type label (lowercased)."""
    raw = entity.get("entity_type", entity.get("type", ""))
    return raw.lower().strip() if raw else ""


def _matches_any_patterns(text: str, patterns: List[str]) -> bool:
    """Check if text matches any of the given regex patterns."""
    lower = text.lower()
    for pattern in patterns:
        if re.search(pattern, lower):
            return True
    return False


def _find_best_subtype(
    text: str,
    patterns: Dict[str, List[str]],
) -> Optional[str]:
    """Return the first matching subtype key from patterns, or None."""
    lower = text.lower()
    for subtype, patterns_list in patterns.items():
        if _matches_any_patterns(lower, patterns_list):
            return subtype
    return None


def _parse_amount_from_text(text: str) -> tuple:
    """Extract numeric amount and currency from money entity text.

    Returns:
        Tuple of (amount: float, currency: str).
        Defaults to (0.0, "USD") when parsing fails.
    """
    # Try currency indicator
    currency = "USD"
    cur_match = _CURRENCY_RE.search(text)
    if cur_match:
        currency = cur_match.group(1).upper()

    # Check for dollar sign
    if "$" in text:
        currency = "USD"

    # Extract numeric value
    amount_match = _AMOUNT_RE.search(text)
    if amount_match:
        raw = amount_match.group(1).replace(",", "")
        try:
            return float(raw), currency
        except ValueError:
            pass

    # Try bare number
    bare = re.search(r'([\d,]+(?:\.\d{1,2})?)', text)
    if bare:
        raw = bare.group(1).replace(",", "")
        try:
            return float(raw), currency
        except ValueError:
            pass

    return 0.0, currency


def _normalize_date(text: str) -> str:
    """Attempt to normalize a date string to ISO 8601 (YYYY-MM-DD).

    Returns the original text if normalization fails.
    """
    token = text.strip()
    for pattern, _replacement in _DATE_PATTERNS:
        match = pattern.match(token)
        if not match:
            continue

        groups = match.groups()
        if len(groups) != 3:
            continue

        a, b, c = groups

        # Case: ISO 8601 — YYYY-MM-DD (all digits, first is 4 chars)
        if a.isdigit() and len(a) == 4:
            return f"{int(a):04d}-{int(b):02d}-{int(c):02d}"

        # Case: US slash — MM/DD/YYYY (all digits, first is 1-2 chars)
        if a.isdigit() and b.isdigit() and c.isdigit():
            return f"{int(c):04d}-{int(a):02d}-{int(b):02d}"

        # Case: Month DD, YYYY (first is month name)
        if not a.isdigit() and b.isdigit():
            month = _MONTH_MAP.get(a.lower(), 1)
            return f"{int(c):04d}-{month:02d}-{int(b):02d}"

        # Case: DD Month YYYY (first is digit, second is month name)
        if a.isdigit() and not b.isdigit():
            month = _MONTH_MAP.get(b.lower(), 1)
            return f"{int(c):04d}-{month:02d}-{int(a):02d}"

    return text


def _is_case_number(text: str) -> bool:
    """Check if text matches a legal case number pattern."""
    return bool(
        _CASE_NUMBER_RE.search(text)
        or _CASE_NUMBER_SUFFIX_RE.search(text)
    )


# ---------------------------------------------------------------------------
# Single entity classification
# ---------------------------------------------------------------------------

def classify_entity(entity: dict, chunk_text: str = "") -> dict:
    """Classify a single GLiNER entity and assign a FalkorDB graph label.

    Args:
        entity: A GLiNER entity dict with keys:
            - text (or name): Entity surface form
            - entity_type: GLiNER label (person, organization, location, ...)
            - chunk_id: Source chunk identifier
            - confidence: Extraction confidence (0.0–1.0)
            - start_position: Character offset in chunk text
            - end_position: Character offset in chunk text
        chunk_text: Optional chunk text for context-aware classification.

    Returns:
        The entity dict with added key:
            - graph_label: FalkorDB node type (e.g. "Person", "Organization", ...)
    """
    entity = _normalize_entity_dict(entity)
    name = _get_entity_text(entity)
    entity_type = _get_entity_type(entity)
    chunk_id = entity.get("chunk_id", "")

    if not name.strip():
        logger.warning("classify_entity_empty_name skipped, chunk_id=%s", chunk_id)
        entity["graph_label"] = "Entity"
        return entity

    # Direct lookup in label map
    graph_label = LABEL_MAP.get(entity_type, "Entity")

    # ── Sub-classification: organization ──────────────────────────────
    if entity_type in ("organization",) and graph_label == "Organization":
        org_type = _find_best_subtype(name, _ORG_PATTERNS)

        # Charity must be clearly a charity name — additional guard:
        # only assign charity if the name contains foundation/charity-like words
        # AND does NOT match bank/shell_company patterns.  When rejected,
        # re-run classification without charity patterns.
        if org_type == "charity":
            if _matches_any_patterns(name, _ORG_PATTERNS["bank"]) or \
               _matches_any_patterns(name, _ORG_PATTERNS["shell_company"]):
                # Re-run without charity to pick the correct fallback subtype
                non_charity_patterns = {
                    k: v for k, v in _ORG_PATTERNS.items() if k != "charity"
                }
                org_type = _find_best_subtype(name, non_charity_patterns)

        if org_type:
            entity["org_type"] = org_type
        else:
            entity["org_type"] = "other"

    # ── Sub-classification: location / gpe ────────────────────────────
    elif entity_type in ("location", "gpe") and graph_label == "Location":
        loc_type = _find_best_subtype(name, _LOC_PATTERNS)
        entity["loc_type"] = loc_type if loc_type else "generic"

    # ── Sub-classification: facility ──────────────────────────────────
    elif entity_type == "facility":
        graph_label = "Location"
        entity["loc_type"] = "facility"

    # ── Sub-classification: law ───────────────────────────────────────
    elif entity_type == "law":
        if _is_case_number(name):
            graph_label = "LegalCase"
            entity["case_number"] = name.strip()
            entity["case_type"] = "other"
        else:
            # Default to Organization (law firm)
            graph_label = "Organization"
            # Try to determine if it's a law firm
            if _matches_any_patterns(name, _ORG_PATTERNS["law_firm"]):
                entity["org_type"] = "law_firm"
            else:
                entity["org_type"] = "other"

    # ── Sub-classification: event ─────────────────────────────────────
    elif entity_type == "event" and graph_label == "Event":
        event_type = _find_best_subtype(name, _EVENT_PATTERNS)
        entity["event_type"] = event_type if event_type else "other"

    # ── money → FinancialRecord ───────────────────────────────────────
    elif entity_type == "money" and graph_label == "FinancialRecord":
        amount, currency = _parse_amount_from_text(name)
        entity["amount"] = amount
        entity["currency"] = currency

    # ── date → Date ──────────────────────────────────────────────────
    elif entity_type == "date" and graph_label == "Date":
        normalized = _normalize_date(name)
        entity["date_value"] = normalized
        # Exact if already ISO or successfully normalized from another format
        entity["date_precision"] = (
            "exact"
            if (normalized != name or _DATE_PATTERNS[0][0].match(name.strip()))
            else "approximate"
        )

    # ── person → Person ──────────────────────────────────────────────
    elif entity_type == "person" and graph_label == "Person":
        entity["role"] = "other"

    entity["graph_label"] = graph_label

    logger.debug(
        "entity_classified",
        name=name[:80] if len(name) > 80 else name,
        entity_type=entity_type,
        graph_label=graph_label,
        chunk_id=chunk_id,
    )

    return entity


# ---------------------------------------------------------------------------
# Type-specific property defaults
# ---------------------------------------------------------------------------

def get_entity_properties(entity: dict) -> dict:
    """Return type-specific default properties for a classified entity.

    The returned dict includes a complete property schema for the entity's
    graph_label with sensible defaults. Callers should merge this with
    any extracted properties from the entity dict.

    Args:
        entity: An entity dict that has been enriched by classify_entity()
                (i.e., it contains a 'graph_label' key).

    Returns:
        Dict of property defaults keyed by the entity's graph_label schema.
        Always includes entity_type, name, and confidence keys.
    """
    entity = _normalize_entity_dict(entity)
    graph_label = entity.get("graph_label", "Entity")
    name = _get_entity_text(entity)
    entity_type = _get_entity_type(entity)
    confidence = entity.get("confidence", 0.0)

    # Start with mandatory properties present for all entity types
    properties: Dict[str, Any] = {
        "entity_type": entity_type,
        "name": name,
        "confidence": confidence,
    }

    # Merge type-specific defaults
    defaults = _DEFAULT_PROPERTIES.get(graph_label, _DEFAULT_PROPERTIES["Entity"])
    properties.update(defaults)

    # Apply any values that were already set on the entity during classification
    # (these override defaults)
    type_specific_keys = list(defaults.keys())
    for key in type_specific_keys:
        if key in entity:
            properties[key] = entity[key]

    logger.debug(
        "entity_properties_resolved",
        name=name[:80] if len(name) > 80 else name,
        graph_label=graph_label,
        property_keys=list(properties.keys()),
    )

    return properties


# ---------------------------------------------------------------------------
# Bulk classification
# ---------------------------------------------------------------------------

def classify_entities_batch(
    entities: list,
    chunk_texts: dict = None,
) -> list:
    """Classify a list of entities, optionally using chunk text for context.

    Maps each entity's chunk_id to its source text for context-aware
    classification rules.

    Args:
        entities: List of entity dicts (from GLiNER extraction output).
        chunk_texts: Optional dict mapping chunk_id → full chunk text.

    Returns:
        List of entity dicts enriched with graph_label keys.
    """
    if not entities:
        return []

    chunk_texts = chunk_texts or {}
    classified = []

    for entity in entities:
        chunk_id = entity.get("chunk_id", "")
        chunk_text = chunk_texts.get(chunk_id, "")
        classified_entity = classify_entity(entity, chunk_text=chunk_text)
        classified.append(classified_entity)

    logger.info(
        "entities_batch_classified",
        input_count=len(entities),
        output_count=len(classified),
    )

    return classified


# ---------------------------------------------------------------------------
# Main pipeline integration point
# ---------------------------------------------------------------------------

def enrich_entities_for_graph(
    entities: list,
    chunk_texts: dict = None,
) -> list:
    """Take raw extraction entities and return graph-ready entities.

    This is the main integration point called by the pipeline dispatcher
    (e.g., ExtractWorker or GraphWorker). It:
    1. Classifies each entity (assigns graph_label).
    2. Attaches type-specific default properties.
    3. Preserves all original fields.

    Args:
        entities: Raw entities from entity extraction. Each dict must have
                  at minimum: text (or name), entity_type, chunk_id.
        chunk_texts: Optional dict mapping chunk_id → full chunk text
                     for context-aware classification.

    Returns:
        List of enriched entity dicts ready for graph write (FalkorDB MERGE).
        Each dict includes:
        - All original extraction fields preserved
        - graph_label: the FalkorDB node type
        - properties: type-specific property dict (merged defaults)
        - name: entity surface form (copied from text if needed)
    """
    if not entities:
        logger.debug("enrich_entities_for_graph_empty")
        return []

    start_count = len(entities)

    # Step 1: Classify all entities
    classified = classify_entities_batch(entities, chunk_texts)

    # Step 2: Attach properties and normalize
    enriched = []
    for entity in classified:
        # Preserve all original fields
        enriched_entity = dict(entity)

        # Generate type-specific properties
        properties = get_entity_properties(enriched_entity)

        # Attach properties dict for graph write
        enriched_entity["properties"] = properties

        enriched.append(enriched_entity)

    # Summary stats
    label_counts: Dict[str, int] = {}
    for e in enriched:
        gl = e.get("graph_label", "Entity")
        label_counts[gl] = label_counts.get(gl, 0) + 1

    logger.info(
        "entities_enriched_for_graph",
        input_count=start_count,
        output_count=len(enriched),
        label_distribution=label_counts,
    )

    return enriched
