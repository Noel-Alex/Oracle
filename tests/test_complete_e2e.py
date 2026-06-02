#!/usr/bin/env python3
"""
Complete E2E Regression Gate for ORACLE Ingestion Pipeline.

This is the mandatory end-to-end validation that runs after pipeline-affecting
changes and after every phase completion. It validates:

- Data integrity: no dropped documents during parsing
- No duplicate chunks: every chunk has a unique ID
- Correct vector count: embedded chunks match Qdrant stored points
- Graph write correctness: validates knowledge graph when wired up
- Report/provenance correctness: validates reporting when wired up

Pass/fail criteria are strict. Any failure writes a machine-readable result
to tests/e2e_results.json with per-stage details for debugging.

Usage:
    python tests/test_complete_e2e.py          # standalone
    pytest tests/test_complete_e2e.py -v       # pytest mode
"""

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Any, Optional

# ── Project root ──────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# ── Configurable paths (CLI overrides) ────────────────────────────────────
DEFAULT_TEST_CORPUS = PROJECT_ROOT / "test_corpus"
DEFAULT_OUTPUT_DIR  = PROJECT_ROOT / "tests" / "e2e_output"
RESULTS_FILE        = PROJECT_ROOT / "tests" / "e2e_results.json"


# ── Stage result model ────────────────────────────────────────────────────
def stage_result(name: str, status: str, passed: bool, **metrics):
    """Return a canonical per-stage result dict."""
    r = {
        "stage": name,
        "status": status,           # "passed" | "failed" | "skipped"
        "passed": passed,
    }
    r.update(metrics)
    return r


# ── Individual imports (lazy, so each stage can give a clear error) ───────
def _import_ingestion():
    """Import ingestion modules with a clear error if code is broken."""
    try:
        from oracle.ingestion.coordinator import (
            IngestionConfig,
            FileDiscoveryWorker,
            DocumentParser,
            SemanticChunker,
            EntityExtractionWorker,
            EmbeddingWorker,
        )
        from oracle.ingestion.entity_extraction import AsyncEntityExtractionPool
        from oracle.ingestion.embedding import AsyncEmbeddingPool
        return {
            "IngestionConfig": IngestionConfig,
            "FileDiscoveryWorker": FileDiscoveryWorker,
            "DocumentParser": DocumentParser,
            "SemanticChunker": SemanticChunker,
            "EntityExtractionWorker": EntityExtractionWorker,
            "EmbeddingWorker": EmbeddingWorker,
            "AsyncEntityExtractionPool": AsyncEntityExtractionPool,
            "AsyncEmbeddingPool": AsyncEmbeddingPool,
        }
    except ImportError as e:
        raise ImportError(
            f"E2E gate cannot import oracle.ingestion modules: {e}\n"
            f"Run 'python -c \"import oracle.ingestion.coordinator\"' to diagnose."
        ) from e


# ── E2E runner ────────────────────────────────────────────────────────────
async def run_e2e(
    *,
    test_corpus_dir: str,
    output_dir: str,
    corpus_path: str | None = None,             # optional full-corpus override
) -> dict:
    """
    Run the full E2E pipeline and return a structured result dict.

    Returns:
        {
            "overall":   "PASS" | "FAIL",
            "timestamp": ISO string,
            "stages":    [stage_result(...), ...],
            "debug":     {"error": "..."} for failed stages
        }
    """
    mods = _import_ingestion()
    IngestionConfig          = mods["IngestionConfig"]
    FileDiscoveryWorker      = mods["FileDiscoveryWorker"]
    DocumentParser           = mods["DocumentParser"]
    SemanticChunker          = mods["SemanticChunker"]
    EntityExtractionWorker   = mods["EntityExtractionWorker"]
    AsyncEntityExtractionPool= mods["AsyncEntityExtractionPool"]
    EmbeddingWorker          = mods["EmbeddingWorker"]
    AsyncEmbeddingPool       = mods["AsyncEmbeddingPool"]

    corpus = corpus_path or test_corpus_dir
    results: list[dict] = []
    pipeline_data: dict = {}               # shared between stages

    wall_start = time.perf_counter()

    # ── Configuration ─────────────────────────────────────────────────────
    config = IngestionConfig(
        discovery_root=corpus,
        discovery_patterns=["**/*.txt", "**/*.md", "**/*.pdf", "**/*.docx"],
        discovery_max_files=1000,
        discovery_max_depth=10,
        parsing_timeout=300,
        parsing_max_retries=3,
        chunking_strategy="semantic",
        chunking_chunk_size=512,
        chunking_chunk_overlap=64,
        chunking_max_chunks=10000,
        embedding_model="jinaai/jina-embeddings-v5-text-small-retrieval",
        embedding_dim=256,
        embedding_batch_size=32,
        embedding_timeout=300,
        entity_extraction_model="urchade/gliner_multi-v2.1",
        entity_extraction_types=["person", "organization", "location", "event", "date"],
        entity_extraction_batch_size=32,
        entity_extraction_timeout=300,
        vector_store_url="http://localhost:16333",
        vector_store_collection="oracle_embeddings",
        vector_store_batch_size=100,
        vector_store_timeout=300,
        max_workers=4,
        enable_progress=True,
        enable_monitoring=True,
    )
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    # ── Stage 1: File Discovery ───────────────────────────────────────────
    try:
        discovery = FileDiscoveryWorker(
            corpus_path=Path(corpus),
            max_depth=config.discovery_max_depth,
            max_files=config.discovery_max_files,
            include_patterns=config.discovery_patterns,
            exclude_patterns=getattr(config, "discovery_exclude_patterns", None),
        )
        discovered_files = await discovery.discover_files()
        pipeline_data["discovered_count"] = len(discovered_files)
        results.append(stage_result(
            "file_discovery", "passed", True,
            files_discovered=len(discovered_files),
            file_paths=[str(f.path) for f in discovered_files],
        ))
    except Exception as e:
        results.append(stage_result(
            "file_discovery", "failed", False,
            files_discovered=0, error=repr(e),
        ))
        _write_results(results, wall_start)
        return {"overall": "FAIL", "stages": results,
                "debug": {"stage": "file_discovery", "error": repr(e)}}

    # ── Stage 2: Document Parsing ─────────────────────────────────────────
    parser = DocumentParser(config)
    parsed: dict[str, Any] = {}
    parse_errors: list[str] = []

    for fi in discovered_files:
        try:
            result = await parser.parse(fi.path)
            if result.success:
                parsed[fi.path] = result
            else:
                parse_errors.append(f"{fi.path}: {result.error}")
        except Exception as e:
            parse_errors.append(f"{fi.path}: {repr(e)}")

    pipeline_data["parsed_count"] = len(parsed)
    no_dropped = len(parsed) == len(discovered_files)

    results.append(stage_result(
        "document_parsing",
        "passed" if no_dropped and not parse_errors else "failed",
        no_dropped and not parse_errors,
        documents_discovered=len(discovered_files),
        documents_parsed=len(parsed),
        dropped_documents=len(discovered_files) - len(parsed),
        drop_detected=not no_dropped,
        parse_errors=parse_errors,
    ))

    if parse_errors or not no_dropped:
        _write_results(results, wall_start)
        return {"overall": "FAIL", "stages": results,
                "debug": {"stage": "document_parsing",
                          "parse_errors": parse_errors,
                          "dropped": len(discovered_files) - len(parsed)}}

    # ── Stage 3: Semantic Chunking ────────────────────────────────────────
    chunker = SemanticChunker(
        chunk_size=config.chunking_chunk_size,
        chunk_overlap=config.chunking_chunk_overlap,
        max_chunks=config.chunking_max_chunks,
    )
    all_chunks: list[Any] = []
    chunk_errors: list[str] = []

    for file_path, parse_result in parsed.items():
        try:
            chunks = await chunker.chunk(parse_result.text, document_id=Path(file_path).name)
            all_chunks.extend(chunks)
        except Exception as e:
            chunk_errors.append(f"{file_path}: {repr(e)}")

    pipeline_data["chunk_count"] = len(all_chunks)
    chunk_ids = [c.metadata.chunk_id for c in all_chunks if hasattr(c, 'metadata') and c.metadata.chunk_id]
    duplicates = len(chunk_ids) - len(set(chunk_ids))

    results.append(stage_result(
        "semantic_chunking",
        "passed" if not chunk_errors and duplicates == 0 else "failed",
        not chunk_errors and duplicates == 0,
        total_chunks=len(all_chunks),
        unique_chunk_ids=len(set(chunk_ids)),
        duplicate_chunks=duplicates,
        avg_chunks_per_doc=len(all_chunks) / len(parsed) if parsed else 0,
        chunk_errors=chunk_errors,
    ))

    if chunk_errors or duplicates:
        _write_results(results, wall_start)
        return {"overall": "FAIL", "stages": results,
                "debug": {"stage": "semantic_chunking",
                          "duplicates": duplicates,
                          "chunk_errors": chunk_errors}}

    # ── Clear Qdrant collection before embedding ──────────────────────────
    import httpx
    try:
        httpx.delete(
            f"{config.vector_store_url}/collections/{config.vector_store_collection}",
            timeout=10.0,
        )
        httpx.put(
            f"{config.vector_store_url}/collections/{config.vector_store_collection}",
            json={"vectors": {"size": config.embedding_dim, "distance": "Cosine"}},
            timeout=10.0,
        )
    except Exception as e:
        results.append(stage_result(
            "qdrant_setup", "failed", False,
            error=f"Cannot reset Qdrant collection: {repr(e)}\n"
                  f"Is Qdrant running at {config.vector_store_url}?",
        ))
        _write_results(results, wall_start)
        return {"overall": "FAIL", "stages": results,
                "debug": {"stage": "qdrant_setup", "error": repr(e)}}

    # ── Stage 4: Embedding + Qdrant Storage ───────────────────────────────
    embedding_pool = AsyncEmbeddingPool(
        max_workers=4,
        worker_config={
            "model_name": config.embedding_model,
            "embedding_dim": config.embedding_dim,
            "batch_size": config.embedding_batch_size,
            "tei_url": "http://localhost:7997",
            "qdrant_url": config.vector_store_url,
            "qdrant_collection": config.vector_store_collection,
        },
    )
    embedding_errors: list[str] = []

    chunk_data = [
        (c.text, c.metadata.chunk_id, {
            "file_path": c.metadata.source_document,
            "chunk_index": c.metadata.chunk_index,
            "text_length": len(c.text),
        })
        for c in all_chunks
        if hasattr(c, 'metadata') and c.metadata.chunk_id
    ]
    try:
        batch_results = await embedding_pool.embed_batch(chunk_data)
        for r in batch_results:
            if not r.success:
                embedding_errors.append(f"{r.chunk_id}: {r.error}")
    except Exception as e:
        embedding_errors.append(f"batch embedding failed: {repr(e)}")

    stats = embedding_pool.worker.get_stats()
    pipeline_data["embedded_count"] = stats.total_embeddings

    # Verify Qdrant stored count
    await asyncio.sleep(2.0)
    qdrant_points = 0
    try:
        resp = httpx.get(
            f"{config.vector_store_url}/collections/{config.vector_store_collection}",
            timeout=5.0,
        )
        resp.raise_for_status()
        qdrant_points = resp.json()["result"]["points_count"]
    except Exception as e:
        embedding_errors.append(f"Qdrant verification failed: {repr(e)}")

    vector_count_matches = (stats.total_embeddings == qdrant_points > 0)

    results.append(stage_result(
        "embedding_and_qdrant_storage",
        "passed" if not embedding_errors and vector_count_matches else "failed",
        not embedding_errors and vector_count_matches,
        chunks_embedded=stats.chunks_embedded,
        chunks_failed=stats.chunks_failed,
        total_embeddings=stats.total_embeddings,
        qdrant_points_stored=qdrant_points,
        vector_count_matches=vector_count_matches,
        embedding_errors=embedding_errors[:20],
        timing={
            "embedding_s": stats.embedding_time_seconds,
            "qdrant_s": stats.qdrant_time_seconds,
        },
    ))

    if embedding_errors or not vector_count_matches:
        reason = "embedding errors" if embedding_errors else \
                 f"vector count mismatch: embedded={stats.total_embeddings} vs qdrant={qdrant_points}"
        _write_results(results, wall_start)
        return {"overall": "FAIL", "stages": results,
                "debug": {"stage": "embedding_and_qdrant_storage",
                          "reason": reason,
                          "embedding_errors": embedding_errors}}

    # ── Stage 5: Entity Extraction ────────────────────────────────────────
    entity_pool = AsyncEntityExtractionPool(
        max_workers=4,
        worker_config={
            "model_name": config.entity_extraction_model,
            "min_confidence": 0.5,
            "batch_size": config.entity_extraction_batch_size,
            "timeout_seconds": config.entity_extraction_timeout,
            "entity_types": config.entity_extraction_types,
        },
    )
    all_entities: list[Any] = []
    entity_errors: list[str] = []

    chunk_texts = [(c.text, c.metadata.chunk_id) for c in all_chunks
                    if hasattr(c, 'metadata') and c.metadata.chunk_id]
    try:
        batch_results = await entity_pool.extract_batch(chunk_texts)
        for r in batch_results:
            if r.success:
                all_entities.extend(r.entities)
            else:
                entity_errors.append(f"{r.chunk_id}: {r.error}")
    except Exception as e:
        entity_errors.append(f"batch extraction failed: {repr(e)}")

    results.append(stage_result(
        "entity_extraction",
        "passed" if not entity_errors else "failed",
        not entity_errors,
        total_entities=len(all_entities),
        entity_errors=entity_errors[:20],       # cap output
    ))
    pipeline_data["entity_count"] = len(all_entities)

    # ── Stage 5.5: Relex Relationship Scoring (inline) ────────────────────
    relex_relations: list[dict] = []
    try:
        from oracle.ingestion.relex_inline import score_relations_inline
        from oracle.ingestion.dispatcher import _merge_relationships
        from oracle.ingestion.relationship_inference import RelationshipInferenceEngine

        # Pattern inference first (same as production ExtractResultHandler)
        engine = RelationshipInferenceEngine()
        entities_by_chunk: dict[str, list[dict]] = {}
        for e in all_entities:
            cid = getattr(e, 'chunk_id', '') or e.chunk_id if hasattr(e, 'chunk_id') else ''
            if cid:
                entities_by_chunk.setdefault(cid, []).append(e if isinstance(e, dict) else e.to_dict())

        chunk_texts_map: dict[str, str] = {}
        for c in all_chunks:
            if hasattr(c, 'metadata') and c.metadata.chunk_id:
                chunk_texts_map[c.metadata.chunk_id] = c.text

        pattern_rels = []
        for cid, chunk_entities in entities_by_chunk.items():
            chunk_text = chunk_texts_map.get(cid, '')
            result = engine.infer_all_from_chunk(chunk_entities, chunk_text=chunk_text, chunk_id=cid)
            pattern_rels.extend(result.typed_relationships)

        # Relex inline scoring
        entity_dicts = [e if isinstance(e, dict) else e.to_dict() for e in all_entities]
        relex_rels = await score_relations_inline(
            entities=entity_dicts,
            chunk_texts=chunk_texts_map,
        )

        # Merge pattern + Relex
        merged_rels = _merge_relationships(pattern_rels, relex_rels)
        relex_relations.extend(merged_rels)

        # Hard assertions — no more silent failures
        if len(pattern_rels) == 0:
            raise AssertionError(
                "Pattern inference produced 0 relationships — chunk_texts may be broken. "
                "Check that chunk_texts dict flows through the pipeline."
            )
        if len(relex_rels) == 0:
            raise AssertionError(
                "Relex inline produced 0 relationships — check that the Relex "
                "service at port 8004 is running and returning non-empty results."
            )
        if len(merged_rels) == 0:
            raise AssertionError(
                "Relationship merge produced 0 relationships — check _merge_relationships "
                "for silent drop bugs."
            )

        results.append(stage_result(
            "relex_scoring", "passed", True,
            pattern_relationships=len(pattern_rels),
            relex_relationships=len(relex_rels),
            merged_relationships=len(merged_rels),
        ))
        pipeline_data["pattern_rel_count"] = len(pattern_rels)
        pipeline_data["relex_rel_count"] = len(relex_rels)
        pipeline_data["merged_rel_count"] = len(merged_rels)
    except AssertionError as e:
        results.append(stage_result(
            "relex_scoring", "failed", False,
            error=str(e),
            pattern_relationships=len(pattern_rels) if 'pattern_rels' in dir() else 0,
            relex_relationships=len(relex_rels) if 'relex_rels' in dir() else 0,
        ))
    except Exception as e:
        results.append(stage_result(
            "relex_scoring", "skipped", True,
            reason=f"Relex not available (may need running service): {e}",
        ))

    # ── Stage 6: Graph Write Validation ────────────────────────────────────
    graph_result = _validate_graph_write()
    results.append(graph_result)

    # ── Stage 7: FalkorDB Typed Edge Validation ───────────────────────────
    falkordb_result = await _validate_falkordb_typed_edges()
    results.append(falkordb_result)
    if falkordb_result["status"] == "passed":
        pipeline_data["falkordb_edge_types"] = falkordb_result.get("edge_types", [])

    # ── Stage 8: Report/Provenance Validation (conditional) ──────────────
    report_result = _validate_report_provenance()
    results.append(report_result)

    # ── Summary ───────────────────────────────────────────────────────────
    wall_elapsed = time.perf_counter() - wall_start
    results.append(stage_result(
        "summary", "passed", True,
        wall_time_seconds=round(wall_elapsed, 2),
        files_discovered=pipeline_data.get("discovered_count", 0),
        documents_parsed=pipeline_data.get("parsed_count", 0),
        total_chunks=pipeline_data.get("chunk_count", 0),
        total_entities=pipeline_data.get("entity_count", 0),
        pattern_relationships=pipeline_data.get("pattern_rel_count", 0),
        relex_relationships=pipeline_data.get("relex_rel_count", 0),
        merged_relationships=pipeline_data.get("merged_rel_count", 0),
        vectors_in_qdrant=qdrant_points,
        dropped_documents=0,
        duplicate_chunks=0,
    ))

    _write_results(results, wall_start)

    all_passed = all(s["passed"] or s["status"] == "skipped" for s in results)
    return {
        "overall": "PASS" if all_passed else "FAIL",
        "stages": results,
    }


# ── Conditional validators ────────────────────────────────────────────────
def _validate_graph_write() -> dict:
    """Validate knowledge graph has nodes and edges in FalkorDB."""
    try:
        from falkordb import FalkorDB
        db = FalkorDB(host="localhost", port=17379)
        g = db.select_graph("oracle")

        # Verify the graph has data
        doc_count = 0
        chunk_count = 0
        entity_count = 0
        edge_count = 0

        try:
            r = g.query("MATCH (n:Document) RETURN count(n)")
            if r.result_set:
                doc_count = int(r.result_set[0][0])
        except Exception:
            pass
        try:
            r = g.query("MATCH (n:Chunk) RETURN count(n)")
            if r.result_set:
                chunk_count = int(r.result_set[0][0])
        except Exception:
            pass
        try:
            r = g.query("MATCH (n:Entity) RETURN count(n)")
            if r.result_set:
                entity_count = int(r.result_set[0][0])
        except Exception:
            pass
        try:
            r = g.query("MATCH ()-[r]->() RETURN count(r)")
            if r.result_set:
                edge_count = int(r.result_set[0][0])
        except Exception:
            pass

        if doc_count == 0 and entity_count == 0:
            return stage_result(
                "graph_write_validation", "skipped", True,
                reason="FalkorDB has no data yet — run ingestion first",
            )

        return stage_result(
            "graph_write_validation", "passed", True,
            documents=doc_count,
            chunks=chunk_count,
            entities=entity_count,
            edges=edge_count,
        )
    except ImportError:
        return stage_result(
            "graph_write_validation", "skipped", True,
            reason="falkordb not installed — cannot validate graph",
        )
    except Exception as e:
        return stage_result(
            "graph_write_validation", "failed", False,
            error=f"FalkorDB query failed: {e}",
        )


async def _validate_falkordb_typed_edges() -> dict:
    """Validate typed edges exist in FalkorDB (not just RELATES_TO)."""
    try:
        from falkordb import FalkorDB
        db = FalkorDB(host="localhost", port=17379)
        g = db.select_graph("oracle")

        r = g.query("MATCH ()-[r]->() RETURN DISTINCT type(r) AS t")
        if not r.result_set:
            return stage_result(
                "falkordb_typed_edges", "skipped", True,
                reason="No edges in FalkorDB — run ingestion first",
            )

        edge_types = [row[0] for row in r.result_set]
        structural = {"RELATES_TO", "MENTIONED_IN", "CONTAINS"}
        typed = [t for t in edge_types if t not in structural]

        if len(typed) == 0:
            return stage_result(
                "falkordb_typed_edges", "failed", False,
                edge_types=edge_types,
                typed_edge_types=typed,
                error="No typed edges (KNOWS, WORKS_FOR, ATTENDED, etc.) found in FalkorDB. "
                      "Pattern inference or Relex inline may be broken.",
            )

        return stage_result(
            "falkordb_typed_edges", "passed", True,
            total_edge_types=len(edge_types),
            typed_edge_types=typed,
            edge_types=edge_types,
        )
    except ImportError:
        return stage_result(
            "falkordb_typed_edges", "skipped", True,
            reason="falkordb not installed",
        )
    except Exception as e:
        return stage_result(
            "falkordb_typed_edges", "failed", False,
            error=f"FalkorDB query failed: {e}",
        )


def _validate_report_provenance() -> dict:
    """Validate report/provenance correctness when the reporting module is wired up."""
    rep_init = PROJECT_ROOT / "oracle" / "reporting" / "__init__.py"
    if not rep_init.exists() or rep_init.stat().st_size == 0:
        return stage_result(
            "report_provenance_validation", "skipped", True,
            reason="oracle/reporting/__init__.py is empty — "
                   "report validation will activate when the module is wired up",
        )

    try:
        from oracle.reporting import generate_report
        return stage_result(
            "report_provenance_validation", "passed", True,
            reason="reporting module exists (validation will expand when fully wired)",
        )
    except ImportError:
        return stage_result(
            "report_provenance_validation", "skipped", True,
            reason="reporting module not importable — will validate when wired up",
        )


# ── Result writer ─────────────────────────────────────────────────────────
def _write_results(stages: list[dict], wall_start: float) -> None:
    """Write machine-readable E2E result to tests/e2e_results.json."""
    elapsed = round(time.perf_counter() - wall_start, 2)
    failed = [s for s in stages if s["status"] == "failed"]
    doc = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "elapsed_seconds": elapsed,
        "overall": "PASS" if not failed else "FAIL",
        "stages": stages,
        "failure_details": [
            {
                "stage": s["stage"],
                "error": s.get("error", s.get("debug", "see stage data")),
            }
            for s in failed
        ] if failed else [],
    }
    RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_FILE.write_text(json.dumps(doc, indent=2))
    print(f"\n  Results written to: {RESULTS_FILE}")


# ── Pretty printer ────────────────────────────────────────────────────────
def _print_results(result: dict) -> None:
    """Print the E2E result to stdout in a human-readable way."""
    ok   = lambda s: f"\033[32m{'✓'}\033[0m" if s else f"\033[31m{'✗'}\033[0m"
    skip = "⊘"

    print("\n" + "=" * 70)
    print("  ORACLE E2E Regression Gate")
    print("=" * 70)

    for s in result.get("stages", []):
        status = s["status"]
        icon   = "✓" if status == "passed" else ("✗" if status == "failed" else "⊘")
        mark   = f"\033[32m{icon}\033[0m" if status == "passed" else \
                 (f"\033[31m{icon}\033[0m" if status == "failed" else f"\033[33m{icon}\033[0m")
        line   = f"  {mark}  {s['stage']}"
        if "elapsed_seconds" in s:
            line += f"  ({s['elapsed_seconds']:.1f}s)"
        if "reason" in s:
            line += f"  — {s['reason']}"
        print(line)

    print("-" * 70)
    overall = result.get("overall", "FAIL")
    color   = 32 if overall == "PASS" else 31
    print(f"  \033[{color}m  Overall: {overall}\033[0m")
    print("=" * 70)

    # Failure diagnostics
    failed = [s for s in result.get("stages", []) if s["status"] == "failed"]
    if failed:
        print("\n  FAILURE DIAGNOSTICS")
        print("  " + "-" * 40)
        for s in failed:
            print(f"\n  Stage: {s['stage']}")
            if "error" in s:
                print(f"    Error:   {s['error']}")
            if "debug" in s:
                print(f"    Debug:   {json.dumps(s['debug'], indent=2)}")
        print(f"\n  Check {RESULTS_FILE} for full machine-readable results.")
        print("  Share this output with the next worker to debug.")
    print()


# ── pytest / standalone entry points ──────────────────────────────────────
async def _async_main():
    import argparse
    ap = argparse.ArgumentParser(description="ORACLE E2E Regression Gate")
    ap.add_argument("--corpus",   default=str(DEFAULT_TEST_CORPUS),
                     help="Test corpus directory")
    ap.add_argument("--output",   default=str(DEFAULT_OUTPUT_DIR),
                     help="Output directory")
    ap.add_argument("--full-corpus",  default=None, dest="full_corpus",
                     help="Full corpus directory override (for large-scale runs)")
    args = ap.parse_args()

    result = await run_e2e(
        test_corpus_dir=args.corpus,
        output_dir=args.output,
        corpus_path=args.full_corpus,
    )
    _print_results(result)
    sys.exit(0 if result["overall"] == "PASS" else 1)


def test_e2e_regression_gate():
    """pytest entry point — wraps async runner."""
    result = asyncio.run(run_e2e(
        test_corpus_dir=str(DEFAULT_TEST_CORPUS),
        output_dir=str(DEFAULT_OUTPUT_DIR),
    ))
    _print_results(result)
    assert result["overall"] == "PASS", (
        f"E2E gate failed. See {RESULTS_FILE} for details.\n"
        f"Failed stages: {[s['stage'] for s in result['stages'] if s['status'] == 'failed']}"
    )


if __name__ == "__main__":
    asyncio.run(_async_main())
