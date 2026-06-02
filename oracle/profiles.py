"""
ORACLE Corpus Profile System

Profiles allow different corpuses with different ingestion configs, entity types,
and relationship patterns. Each named profile encapsulates everything the ingestion
pipeline needs to know about a specific corpus.

Key Features:
- Named profiles with overridable ingestion parameters
- Auto-detection of profile from corpus path
- Built-in profiles for common corpuses (epstein_files, bible_kjv, default)
- Profile registry with dict serialization for API/frontend use
- On-the-fly profile creation for unknown corpuses
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import structlog

from oracle.config import OracleConfig

logger = structlog.get_logger()


# =============================================================================
# CorpusProfile dataclass
# =============================================================================


@dataclass
class CorpusProfile:
    """Configuration profile for a named corpus.

    Each profile defines what entity types to extract, how to classify them,
    what chunking parameters to use, and optional relationship pattern overrides.
    """

    name: str
    display_name: str
    corpus_path: str
    description: str = ""
    entity_types: List[str] = field(default_factory=list)
    entity_classification_overrides: Dict[str, str] = field(default_factory=dict)
    relationship_pattern_overrides: List[dict] = field(default_factory=list)
    chunk_size: int = 512
    chunk_overlap: int = 64
    batch_size: int = 32
    embedding_model: str = "jina-embeddings-v5-text-small"
    embedding_dim: int = 1024
    gliner_model: str = "knowledgator/gliner-bi-base-v2.0"
    min_entity_confidence: float = 0.5
    additional_metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, Any]:
        """Serialize to a dictionary suitable for API / frontend consumption."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CorpusProfile":
        """Reconstruct a CorpusProfile from a dictionary."""
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        kwargs = {k: v for k, v in data.items() if k in valid_fields}
        if "name" not in kwargs or "display_name" not in kwargs or "corpus_path" not in kwargs:
            raise ValueError(
                "CorpusProfile.from_dict requires at least 'name', 'display_name', and 'corpus_path'"
            )
        return cls(**kwargs)


# =============================================================================
# ProfileRegistry
# =============================================================================


class ProfileRegistry:
    """Registry that holds all known corpus profiles.

    Profiles can be registered at startup (built-ins) or dynamically at runtime.
    Lookup by name is the primary access pattern.
    """

    def __init__(self):
        self._profiles: Dict[str, CorpusProfile] = {}

    # -- registration -----------------------------------------------------------

    def register(self, profile: CorpusProfile) -> None:
        """Register a profile, overwriting any existing profile with the same name."""
        self._profiles[profile.name] = profile
        logger.debug("profile_registered", name=profile.name, display_name=profile.display_name)

    # -- lookup -----------------------------------------------------------------

    def get(self, name: str) -> CorpusProfile:
        """Return the profile with the given name.

        Raises ValueError if no profile is registered under *name*.
        """
        if name not in self._profiles:
            raise ValueError(
                f"Unknown profile: {name!r}. "
                f"Available profiles: {list(self._profiles.keys())}"
            )
        return self._profiles[name]

    def get_or_default(self, name: str) -> CorpusProfile:
        """Return the named profile, falling back to the 'default' profile.

        If the fallback also does not exist a ValueError is raised.
        """
        try:
            return self.get(name)
        except ValueError:
            logger.debug("profile_not_found_using_default", requested=name)
            return self.get("default")

    def list_profiles(self) -> List[str]:
        """Return a sorted list of registered profile names."""
        return sorted(self._profiles.keys())

    def to_dict(self) -> Dict[str, Any]:
        """Serialize the entire registry for API / frontend use."""
        return {
            "profiles": {name: profile.to_dict() for name, profile in self._profiles.items()},
            "count": len(self._profiles),
        }


# =============================================================================
# Built-in profiles
# =============================================================================


def _build_builtins() -> List[CorpusProfile]:
    """Return the list of built-in corpus profiles.

    These are the known corpuses that ship with sensible defaults. Users can
    add more profiles at runtime via the registry or CLI.
    """
    profiles: List[CorpusProfile] = []

    # -- epstein_files ----------------------------------------------------------
    profiles.append(
        CorpusProfile(
            name="epstein_files",
            display_name="Epstein Files",
            corpus_path="data/epstein_files/",
            description=(
                "Epstein case court documents, flight logs, depositions, emails, "
                "and financial records"
            ),
            entity_types=[
                "person",
                "organization",
                "location",
                "date",
                "event",
                "money",
                "law",
                "facility",
                "gpe",
            ],
            entity_classification_overrides={},
            relationship_pattern_overrides=[],
            chunk_size=512,
            chunk_overlap=64,
            batch_size=32,
        )
    )

    # -- default ----------------------------------------------------------------
    profiles.append(
        CorpusProfile(
            name="default",
            display_name="Default Corpus",
            corpus_path="data/corpus/",
            description="General-purpose corpus with broad entity type coverage",
            entity_types=[
                "person",
                "organization",
                "location",
                "event",
                "date",
                "money",
                "product",
                "work_of_art",
                "law",
                "facility",
                "norp",
                "gpe",
            ],
            entity_classification_overrides={},
            relationship_pattern_overrides=[],
            chunk_size=512,
            chunk_overlap=64,
            batch_size=32,
        )
    )

    # -- bible_kjv --------------------------------------------------------------
    profiles.append(
        CorpusProfile(
            name="bible_kjv",
            display_name="Bible (King James Version)",
            corpus_path="data/bible_kjv/",
            description=(
                "King James Bible — smaller chunks for verse-level granularity"
            ),
            entity_types=[
                "person",
                "location",
                "event",
                "date",
                "norp",
                "gpe",
                "organization",
            ],
            entity_classification_overrides={},
            relationship_pattern_overrides=[],
            chunk_size=256,
            chunk_overlap=32,
            batch_size=32,
        )
    )

    return profiles


# =============================================================================
# Module-level registry singleton
# =============================================================================

_registry: Optional[ProfileRegistry] = None


def get_registry() -> ProfileRegistry:
    """Return the module-level ProfileRegistry, initializing built-ins on first call."""
    global _registry
    if _registry is None:
        _registry = ProfileRegistry()
        for profile in _build_builtins():
            _registry.register(profile)
        logger.info("profile_registry_initialized", count=len(_registry._profiles))
    return _registry


def reset_registry() -> ProfileRegistry:
    """Reset and return a fresh registry (useful for testing)."""
    global _registry
    _registry = None
    return get_registry()


# =============================================================================
# Convenience functions
# =============================================================================


def get_profile_for_corpus(corpus_path: str) -> CorpusProfile:
    """Auto-detect which profile to use based on the corpus path.

    Heuristic: if the last component of *corpus_path* matches a known profile
    name, return that profile. Otherwise create a new profile on-the-fly with
    the last directory component as its name.

    Falls back to 'default' when no meaningful name can be derived.
    """
    registry = get_registry()
    path = Path(corpus_path).resolve()
    name = path.name if path.name else path.parent.name

    if not name:
        logger.warning("empty_corpus_path_name", corpus_path=corpus_path)
        return registry.get("default")

    # Direct match against known profiles
    if name in registry._profiles:
        logger.debug("profile_matched_by_directory", name=name, corpus_path=corpus_path)
        return registry.get(name)

    # Partial / heuristic match
    for profile_name, profile in registry._profiles.items():
        if profile_name in name or name in profile_name:
            logger.debug(
                "profile_matched_heuristic",
                profile=profile_name,
                directory=name,
                corpus_path=corpus_path,
            )
            return profile

    # No match — create an on-the-fly profile inheriting defaults
    logger.info("creating_adhoc_profile", name=name, corpus_path=corpus_path)
    default = registry.get("default")
    adhoc = CorpusProfile(
        name=name,
        display_name=name.replace("_", " ").title(),
        corpus_path=str(path),
        description=f"Auto-detected corpus at {corpus_path}",
        entity_types=list(default.entity_types),
        entity_classification_overrides=dict(default.entity_classification_overrides),
        relationship_pattern_overrides=list(default.relationship_pattern_overrides),
        chunk_size=default.chunk_size,
        chunk_overlap=default.chunk_overlap,
        batch_size=default.batch_size,
        embedding_model=default.embedding_model,
        embedding_dim=default.embedding_dim,
        gliner_model=default.gliner_model,
        min_entity_confidence=default.min_entity_confidence,
    )
    # Register the adhoc profile so subsequent lookups are fast
    registry.register(adhoc)
    return adhoc


def load_profile(
    name: str,
    config: Optional[OracleConfig] = None,
) -> CorpusProfile:
    """Load a named profile, optionally applying configuration overrides.

    When *config* is provided the profile's ingestion parameters are overridden
    with values from the active OracleConfig's ingestion and entity_extraction
    sections. This lets the runtime config tune profile defaults.

    Parameters
    ----------
    name : str
        Profile name to load (e.g. "epstein_files", "default").
    config : OracleConfig or None
        Active OracleConfig whose ingestion / extraction settings should
        override the profile defaults.

    Returns
    -------
    CorpusProfile
        The loaded profile with any config-driven overrides applied.
    """
    registry = get_registry()
    profile = registry.get_or_default(name)

    if config is not None:
        # Ingest overrides from OracleConfig.ingestion
        profile.batch_size = config.ingestion.batch_size
        profile.chunk_size = config.ingestion.chunk_size
        profile.chunk_overlap = config.ingestion.chunk_overlap

        # Entity extraction overrides
        profile.gliner_model = config.entity_extraction.model
        profile.min_entity_confidence = config.entity_extraction.confidence_threshold

        # Embedding overrides
        profile.embedding_model = config.embedding.model
        profile.embedding_dim = config.embedding.dimension

        logger.debug(
            "profile_loaded_with_config_overrides",
            name=name,
            chunk_size=profile.chunk_size,
            gliner_model=profile.gliner_model,
        )
    else:
        logger.debug("profile_loaded", name=name)

    return profile
