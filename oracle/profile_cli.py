#!/usr/bin/env python3
"""
ORACLE Profile Management CLI

Provides a command-line interface for managing corpus profiles.
Profiles control how different corpuses are ingested: which entity types
are extracted, how documents are chunked, and what relationship patterns
are applied.

Usage:
    python -m oracle.profile_cli [command] [options]

Commands:
    list                       List all registered profiles
    show <name>                Show details for a specific profile
    create <name>              Create a new profile
    ingest <name>              Trigger ingestion for a profile
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

# Add parent directory to path if running directly
sys.path.insert(0, str(Path(__file__).parent.parent))

from oracle.profiles import (
    CorpusProfile,
    ProfileRegistry,
    get_registry,
    get_profile_for_corpus,
    load_profile,
    reset_registry,
)

# =============================================================================
# Command implementations
# =============================================================================


def cmd_list(args: argparse.Namespace) -> int:
    """List all registered profiles."""
    registry = get_registry()
    names = registry.list_profiles()

    if not names:
        print("No profiles registered.")
        return 0

    print(f"Registered profiles ({len(names)}):")
    print("-" * 60)

    for name in names:
        profile = registry.get(name)
        tag = " [built-in]" if name in {"default", "epstein_files", "bible_kjv"} else ""
        print(f"  {profile.name:30s}  {profile.display_name}{tag}")

    if args.json:
        import json
        print()
        print(json.dumps(registry.to_dict(), indent=2))

    return 0


def cmd_show(args: argparse.Namespace) -> int:
    """Show detailed information for a specific profile."""
    registry = get_registry()

    try:
        profile = registry.get_or_default(args.name)
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1

    if args.json:
        import json
        print(json.dumps(profile.to_dict(), indent=2))
        return 0

    # Pretty-print
    print(f"Profile: {profile.name}")
    print(f"  Display Name:           {profile.display_name}")
    print(f"  Description:            {profile.description}")
    print(f"  Corpus Path:            {profile.corpus_path}")
    print(f"  Created At:             {profile.created_at}")
    print()
    print("Ingestion Settings:")
    print(f"  Chunk Size:             {profile.chunk_size}")
    print(f"  Chunk Overlap:          {profile.chunk_overlap}")
    print(f"  Batch Size:             {profile.batch_size}")
    print(f"  Min Entity Confidence:  {profile.min_entity_confidence}")
    print()
    print("Models:")
    print(f"  GLiNER Model:           {profile.gliner_model}")
    print(f"  Embedding Model:        {profile.embedding_model}")
    print(f"  Embedding Dimension:    {profile.embedding_dim}")
    print()
    print(f"Entity Types ({len(profile.entity_types)}):")
    for et in profile.entity_types:
        print(f"  - {et}")

    if profile.entity_classification_overrides:
        print()
        print("Entity Classification Overrides:")
        for src, dst in profile.entity_classification_overrides.items():
            print(f"  {src} -> {dst}")

    if profile.relationship_pattern_overrides:
        print()
        print(f"Relationship Pattern Overrides ({len(profile.relationship_pattern_overrides)}):")
        for i, pat in enumerate(profile.relationship_pattern_overrides, 1):
            label = pat.get("label", f"pattern_{i}")
            print(f"  [{i}] {label}")

    if profile.additional_metadata:
        print()
        print("Additional Metadata:")
        for key, val in profile.additional_metadata.items():
            print(f"  {key}: {val}")

    return 0


def cmd_create(args: argparse.Namespace) -> int:
    """Create a new profile and register it."""
    registry = get_registry()

    name = args.name
    corpus_path = args.corpus_path
    description = args.description or f"User-created profile for {corpus_path}"

    # Resolve corpus path relative to cwd if not absolute
    path = Path(corpus_path)
    if not path.is_absolute():
        path = Path.cwd() / path
    corpus_path = str(path.resolve())

    # If the name already exists, warn unless --force
    if name in registry._profiles and not args.force:
        print(f"Profile {name!r} already exists. Use --force to overwrite.")
        return 1

    # Inherit defaults from the 'default' profile
    default = registry.get("default")

    profile = CorpusProfile(
        name=name,
        display_name=name.replace("_", " ").title(),
        corpus_path=corpus_path,
        description=description,
        entity_types=list(default.entity_types),
        entity_classification_overrides=dict(default.entity_classification_overrides),
        relationship_pattern_overrides=list(default.relationship_pattern_overrides),
        chunk_size=args.chunk_size or default.chunk_size,
        chunk_overlap=args.chunk_overlap or default.chunk_overlap,
        batch_size=args.batch_size or default.batch_size,
        embedding_model=args.embedding_model or default.embedding_model,
        embedding_dim=args.embedding_dim or default.embedding_dim,
        gliner_model=args.gliner_model or default.gliner_model,
        min_entity_confidence=args.min_entity_confidence or default.min_entity_confidence,
    )

    registry.register(profile)
    print(f"Created profile: {profile.name} ({profile.display_name})")
    print(f"  Corpus Path: {profile.corpus_path}")
    print(f"  Chunk Size:  {profile.chunk_size}")

    if args.json:
        import json
        print(json.dumps(profile.to_dict(), indent=2))

    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    """Trigger ingestion for the named profile.

    Loads the profile and launches the ingestion pipeline with the profile's
    configuration. This wires through to the IngestionCoordinator.

    Note: requires a running ORACLE stack (Neo4j, Qdrant, embedding service, etc.).
    """
    registry = get_registry()

    try:
        profile = registry.get_or_default(args.name)
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1

    print(f"Preparing ingestion for profile: {profile.name}")
    print(f"  Display Name:  {profile.display_name}")
    print(f"  Corpus Path:   {profile.corpus_path}")
    print(f"  Entity Types:  {len(profile.entity_types)}")
    print(f"  Chunk Size:    {profile.chunk_size}")
    print(f"  Chunk Overlap: {profile.chunk_overlap}")
    print(f"  Batch Size:    {profile.batch_size}")

    # Resolve the absolute corpus path
    corpus_path = Path(profile.corpus_path)
    if not corpus_path.exists():
        print(f"Error: Corpus path does not exist: {corpus_path}")
        return 1

    print()
    print("Launching ingestion pipeline...")

    try:
        from oracle.config import get_config

        config = get_config()

        # Apply profile overrides to the active config's ingestion section
        config.ingestion.batch_size = profile.batch_size
        config.ingestion.chunk_size = profile.chunk_size
        config.ingestion.chunk_overlap = profile.chunk_overlap
        config.entity_extraction.model = profile.gliner_model
        config.entity_extraction.confidence_threshold = profile.min_entity_confidence
        config.entity_extraction.batch_size = profile.batch_size
        config.embedding.model = profile.embedding_model
        config.embedding.dimension = profile.embedding_dim

        from oracle.ingestion.coordinator import IngestionCoordinator, IngestionConfig

        ingestion_cfg = IngestionConfig(
            workers=config.ingestion.workers,
            batch_size=profile.batch_size,
            chunk_size=profile.chunk_size,
            chunk_overlap=profile.chunk_overlap,
        )

        coordinator = IngestionCoordinator(
            corpus_path=str(corpus_path),
            config=ingestion_cfg,
        )

        import asyncio
        result = asyncio.run(coordinator.run())

        print()
        print("Ingestion complete.")
        if result:
            print(f"  Documents processed: {result.documents_processed}")
            print(f"  Chunks created:     {result.chunks_created}")
            print(f"  Entities extracted: {result.entities_extracted}")
            print(f"  Embeddings created: {result.embeddings_created}")
            print(f"  Elapsed time:       {result.elapsed_seconds:.2f}s")

        return 0

    except ImportError as exc:
        print(f"Error: Could not import ingestion modules: {exc}")
        print("Make sure the ORACLE ingestion pipeline is installed and configured.")
        return 1
    except Exception as exc:
        print(f"Error during ingestion: {exc}")
        return 1


# =============================================================================
# Argument parser
# =============================================================================


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the profile CLI."""
    parser = argparse.ArgumentParser(
        description="ORACLE Profile Management CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  oracle profile list                              List all profiles
  oracle profile show epstein_files                Show epstein_files profile details
  oracle profile show epstein_files --json         Show as JSON
  oracle profile create my_corpus                   Create a new profile
      --corpus-path ./data/my_docs
      --description "My custom document set"
  oracle profile ingest epstein_files               Ingest the Epstein corpus
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # -- list ------------------------------------------------------------------
    list_parser = subparsers.add_parser("list", help="List all registered profiles")
    list_parser.add_argument(
        "--json", action="store_true", help="Output as JSON"
    )

    # -- show ------------------------------------------------------------------
    show_parser = subparsers.add_parser("show", help="Show profile details")
    show_parser.add_argument("name", help="Profile name")
    show_parser.add_argument(
        "--json", action="store_true", help="Output as JSON"
    )

    # -- create ----------------------------------------------------------------
    create_parser = subparsers.add_parser("create", help="Create a new profile")
    create_parser.add_argument("name", help="Profile name (e.g. my_corpus)")
    create_parser.add_argument(
        "--corpus-path",
        required=True,
        help="Path to the corpus directory",
    )
    create_parser.add_argument(
        "--description",
        help="Human-readable description of the corpus",
    )
    create_parser.add_argument(
        "--chunk-size", type=int, help="Override default chunk size"
    )
    create_parser.add_argument(
        "--chunk-overlap", type=int, help="Override default chunk overlap"
    )
    create_parser.add_argument(
        "--batch-size", type=int, help="Override default batch size"
    )
    create_parser.add_argument(
        "--embedding-model", help="Override default embedding model"
    )
    create_parser.add_argument(
        "--embedding-dim", type=int, dest="embedding_dim", help="Override default embedding dimension"
    )
    create_parser.add_argument(
        "--gliner-model", help="Override default GLiNER model"
    )
    create_parser.add_argument(
        "--min-entity-confidence",
        type=float,
        dest="min_entity_confidence",
        help="Override default minimum entity confidence threshold",
    )
    create_parser.add_argument(
        "--force", action="store_true", help="Overwrite existing profile"
    )
    create_parser.add_argument(
        "--json", action="store_true", help="Output new profile as JSON"
    )

    # -- ingest ----------------------------------------------------------------
    ingest_parser = subparsers.add_parser("ingest", help="Trigger ingestion for a profile")
    ingest_parser.add_argument("name", help="Profile name to ingest")

    return parser


# =============================================================================
# Main entry point
# =============================================================================


def main(argv: Optional[list] = None) -> int:
    """Run the profile CLI.

    Parameters
    ----------
    argv : list or None
        Argument list; sys.argv[1:] is used when None.

    Returns
    -------
    int
        Exit code (0 on success, 1 on error).
    """
    parser = build_parser()

    if argv is None:
        argv = sys.argv[1:]

    if not argv:
        parser.print_help()
        return 0

    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 1

    command_map = {
        "list": cmd_list,
        "show": cmd_show,
        "create": cmd_create,
        "ingest": cmd_ingest,
    }

    handler = command_map.get(args.command)
    if handler is None:
        print(f"Unknown command: {args.command}")
        parser.print_help()
        return 1

    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
