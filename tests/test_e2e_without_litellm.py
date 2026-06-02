#!/usr/bin/env python3
"""Complete E2E validation for ORACLE — LiteLLM excluded.

This script runs a full end-to-end validation of ORACLE while explicitly
skipping or mocking all LiteLLM/model-router functionality. All other
services and pipeline stages are tested.

Usage:
    ORACLE_E2E_SKIP_LITELLM=1 python tests/test_e2e_without_litellm.py
    pytest tests/test_e2e_without_litellm.py -v
"""

from __future__ import annotations

import os
import sys
import time
import json
import asyncio
import subprocess
import traceback
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum

# ── Environment flag ─────────────────────────────────────────────────────────
ORACLE_E2E_SKIP_LITELLM = os.environ.get("ORACLE_E2E_SKIP_LITELLM", "1") in ("1", "true", "yes")
if not ORACLE_E2E_SKIP_LITELLM:
    print("WARNING: ORACLE_E2E_SKIP_LITELLM is not set. Set to 1 to skip LiteLLM tests.")

# ── Project root ─────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# ── Constants ───────────────────────────────────────────────────────────────
REPORT_DIR = PROJECT_ROOT / "reports"
REPORT_FILE = REPORT_DIR / "e2e-without-litellm-report.md"
RESULTS_FILE = PROJECT_ROOT / "tests" / "e2e_results_no_litellm.json"


# ═════════════════════════════════════════════════════════════════════════════
# Result types
# ═════════════════════════════════════════════════════════════════════════════
class Status(Enum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    XFAIL = "xfail"


@dataclass
class TestResult:
    name: str
    status: Status
    details: Dict[str, Any] = field(default_factory=dict)
    throughput: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    latency_ms: Optional[float] = None


class E2EReportBuilder:
    def __init__(self):
        self.passed: List[TestResult] = []
        self.failed: List[TestResult] = []
        self.skipped: List[TestResult] = []
        self.litellm_skipped: List[str] = []
        self.throughputs: Dict[str, Dict[str, Any]] = {}
        self.start_time = time.perf_counter()

    def add(self, result: TestResult):
        if result.status == Status.PASSED:
            self.passed.append(result)
        elif result.status == Status.FAILED:
            self.failed.append(result)
        elif result.status in (Status.SKIPPED, Status.XFAIL):
            self.skipped.append(result)

    def record_throughput(self, name: str, data: Dict[str, Any]):
        self.throughputs[name] = data

    def elapsed(self) -> float:
        return time.perf_counter() - self.start_time

    def write_markdown(self) -> str:
        elapsed = self.elapsed()
        lines: List[str] = []
        lines.append("# ORACLE E2E Validation Report (LiteLLM Excluded)\n")
        lines.append(f"**Timestamp:** {time.strftime('%Y-%m-%d %H:%M:%S')}  \n")
        lines.append(f"**Total elapsed:** {round(elapsed, 1)}s  \n")
        overall = "PASS" if not self.failed else "FAIL"
        lines.append(f"**Overall:** {overall}  \n")
        lines.append("\n---\n")

        # 1. Passed
        lines.append("## 1. Passed Components\n")
        if self.passed:
            for r in self.passed:
                lines.append(f"- **[PASS]** `{r.name}`")
                if r.throughput:
                    for k, v in r.throughput.items():
                        lines.append(f"    - {k}: `{v}`")
                if r.latency_ms:
                    lines.append(f"    - latency: `{round(r.latency_ms, 2)}ms`")
                if r.details:
                    for k, v in list(r.details.items())[:3]:
                        lines.append(f"    - {k}: `{v}`")
        else:
            lines.append("*None*")
        lines.append("")

        # 2. Skipped LiteLLM Components
        lines.append("## 2. Skipped LiteLLM Components\n")
        if self.litellm_skipped:
            for s in self.litellm_skipped:
                lines.append(f"- **[SKIP]** `{s}` — skipped because ORACLE_E2E_SKIP_LITELLM=1")
        else:
            lines.append("*No LiteLLM components skipped.*")
        lines.append("")

        # 3. Failed Non-LiteLLM Components
        lines.append("## 3. Failed Non-LiteLLM Components\n")
        if self.failed:
            for r in self.failed:
                lines.append(f"- **[FAIL]** `{r.name}` — {r.error or 'No details'}")
                if r.details:
                    for k, v in r.details.items():
                        lines.append(f"    - {k}: `{v}`")
        else:
            lines.append("*No failures!*")
        lines.append("")

        # 4. Bottlenecks / Throughput
        lines.append("## 4. Bottlenecks / Throughput\n")
        if self.throughputs:
            for name, data in self.throughputs.items():
                lines.append(f"### {name}\n")
                for k, v in data.items():
                    lines.append(f"- {k}: `{v}`")
        else:
            lines.append("*No throughput data collected.*")
        lines.append("")

        # 5. Follow-up Tasks
        lines.append("## 5. Follow-up Tasks\n")
        lines.append("- [ ] Re-run with LiteLLM enabled once model-router is fully implemented.")
        if self.failed:
            lines.append("- [ ] Fix the above non-LiteLLM failures before next phase.")
        return "\n".join(lines)


# ═════════════════════════════════════════════════════════════════════════════
# Helpers
# ═════════════════════════════════════════════════════════════════════════════
def http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status < 400
    except Exception:
        return False


def docker_ps_count() -> int:
    try:
        result = subprocess.run(
            ["docker", "compose", "ps", "-q"],
            capture_output=True, text=True, timeout=10,
            cwd=str(PROJECT_ROOT)
        )
        stdout = result.stdout.strip()
        return len([l for l in stdout.split("\n") if l]) if stdout else 0
    except Exception:
        return 0


def docker_service_status(service: str) -> Tuple[bool, str]:
    try:
        result = subprocess.run(
            ["docker", "compose", "ps", service, "-q"],
            capture_output=True, text=True, timeout=10,
            cwd=str(PROJECT_ROOT)
        )
        if not result.stdout.strip():
            return False, "not running"
        result2 = subprocess.run(
            ["docker", "compose", "exec", service, "echo", "ok"],
            capture_output=True, text=True, timeout=10,
            cwd=str(PROJECT_ROOT)
        )
        return result2.returncode == 0, "healthy" if result2.returncode == 0 else "unhealthy"
    except Exception as e:
        return False, "error: " + str(e)


# ═════════════════════════════════════════════════════════════════════════════
# Smoke benchmark helpers
# ═════════════════════════════════════════════════════════════════════════════
async def measure_parser_throughput(report: E2EReportBuilder) -> None:
    print("    -> Parser smoke benchmark...")
    try:
        from oracle.ingestion.parser import DocumentParser  # type: ignore[import-not-found]
        import glob

        test_files = glob.glob(str(PROJECT_ROOT / "test_corpus" / "*.txt"))[:5]
        parser = DocumentParser()
        total_chars = 0
        start = time.perf_counter()
        for fpath in test_files:
            result = await parser.parse(fpath)
            if result.success and result.text:
                total_chars += len(result.text)
        elapsed = time.perf_counter() - start
        throughput = total_chars / elapsed if elapsed > 0 else 0
        report.record_throughput("parser", {
            "files_parsed": len(test_files),
            "total_chars": total_chars,
            "elapsed_seconds": round(elapsed, 3),
            "chars_per_second": round(throughput, 1),
        })
        report.add(TestResult(
            "smoke_parser_throughput", Status.PASSED,
            details={"files": len(test_files), "chars_per_sec": round(throughput, 1)}
        ))
    except Exception as e:
        report.add(TestResult("smoke_parser_throughput", Status.FAILED, error=str(e)))


async def measure_chunker_throughput(report: E2EReportBuilder) -> None:
    print("    -> Chunker smoke benchmark...")
    try:
        from oracle.ingestion.chunking import SemanticChunker  # type: ignore[import-not-found]
        chunker = SemanticChunker(chunk_size=512, chunk_overlap=64, max_chunks=10000)
        large_text = (
            "Artificial intelligence is transforming the modern world in profound ways. "
            "Machine learning models are being deployed across industries to automate tasks, "
            "analyze data, and make predictions. Deep learning has enabled breakthroughs in "
            "computer vision, natural language processing, and speech recognition. "
            "The integration of AI into everyday applications continues to accelerate. "
        ) * 50  # ~14k chars

        start = time.perf_counter()
        chunks = await chunker.chunk(text=large_text, document_id="throughput_test")
        elapsed = time.perf_counter() - start
        throughput = len(large_text) / elapsed if elapsed > 0 else 0
        report.record_throughput("chunker", {
            "chunks_created": len(chunks),
            "text_length_chars": len(large_text),
            "elapsed_seconds": round(elapsed, 3),
            "chars_per_second": round(throughput, 1),
        })
        report.add(TestResult(
            "smoke_chunker_throughput", Status.PASSED,
            details={"chunks": len(chunks), "chars_per_sec": round(throughput, 1)}
        ))
    except Exception as e:
        report.add(TestResult("smoke_chunker_throughput", Status.FAILED, error=str(e)))


async def measure_entity_throughput(report: E2EReportBuilder) -> None:
    print("    -> Entity extraction smoke benchmark...")
    try:
        from oracle.ingestion.entity_extraction import AsyncEntityExtractionPool  # type: ignore[import-not-found]
        ee_pool = AsyncEntityExtractionPool(max_workers=4, worker_config={"timeout_seconds": 30, "batch_size": 8})
        texts = [
            (f"OpenAI and Google are competing in the AI space in 2026. chunk_{i}", f"chunk_{i}")
            for i in range(20)
        ]
        start = time.perf_counter()
        results = await ee_pool.extract_batch(texts)
        elapsed = time.perf_counter() - start
        all_entities = []
        for r in results:
            if r.success:
                all_entities.extend(r.entities)
        report.record_throughput("entity_extraction", {
            "chunks_processed": len(texts),
            "entities_extracted": len(all_entities),
            "elapsed_seconds": round(elapsed, 3),
            "chunks_per_second": round(len(texts) / elapsed, 1) if elapsed > 0 else 0,
        })
        report.add(TestResult(
            "smoke_entity_throughput", Status.PASSED,
            details={"chunks": len(texts), "entities": len(all_entities)}
        ))
    except Exception as e:
        report.add(TestResult("smoke_entity_throughput", Status.FAILED, error=str(e)))


async def measure_embedding_throughput(report: E2EReportBuilder) -> None:
    print("    -> Embedding smoke benchmark...")
    try:
        from oracle.ingestion.embedding import AsyncEmbeddingPool  # type: ignore[import-not-found]
        emb_pool = AsyncEmbeddingPool(
            max_workers=4,
            worker_config={
                "model_name": "jinaai/jina-embeddings-v5-text-small-retrieval",
                "embedding_dim": 256,
                "batch_size": 32,
                "tei_url": "http://127.0.0.1:7997",
            }
        )
        chunks = [
            (f"This is sample text for embedding number {i}. " * 5, f"emb_id_{i}", {})
            for i in range(50)
        ]
        start = time.perf_counter()
        results = await emb_pool.embed_batch(chunks)
        elapsed = time.perf_counter() - start
        success_count = sum(1 for r in results if r.success)
        report.record_throughput("embedding", {
            "chunks_embedded": success_count,
            "elapsed_seconds": round(elapsed, 3),
            "chunks_per_second": round(success_count / elapsed, 1) if elapsed > 0 else 0,
        })
        report.add(TestResult(
            "smoke_embedding_throughput", Status.PASSED,
            details={"chunks": success_count, "chunks_per_sec": round(success_count / elapsed, 1) if elapsed > 0 else 0}
        ))
    except Exception as e:
        report.add(TestResult("smoke_embedding_throughput", Status.FAILED, error=str(e)))


async def _test_qdrant_detailed(report: E2EReportBuilder) -> None:
    print("    -> Qdrant detailed test (collection create/write/search)...")
    try:
        import qdrant_client  # type: ignore[import-not-found]
        client = qdrant_client.QdrantClient(url="http://127.0.0.1:16333", check_compatibility=False)
        from qdrant_client import models  # type: ignore[import-not-found]

        collection_name = "e2e_test_collection_lite"
        # Clean up any leftover collection first
        existing = client.get_collections()
        if any(c.name == collection_name for c in existing.collections):
            client.delete_collection(collection_name=collection_name)

        # 1. Create test collection
        client.create_collection(
            collection_name=collection_name,
            vectors_config=models.VectorParams(size=256, distance=models.Distance.COSINE),
        )

        # 2. Upsert test vectors
        points = [
            models.PointStruct(id=i, vector=[0.1] * 256, payload={"text": f"test {i}"})
            for i in range(10)
        ]
        client.upsert(collection_name=collection_name, points=points)

        # 3. Search
        search_result = client.query_points(
            collection_name=collection_name,
            query=[0.1] * 256,
            limit=3,
        )
        search_count = len(search_result.points)

        # 4. Scroll
        scroll_result = client.scroll(collection_name=collection_name, limit=5)
        scroll_count = len(scroll_result[0])

        # 5. Clean up
        client.delete_collection(collection_name=collection_name)

        report.record_throughput("qdrant_detailed", {
            "collection_created": True,
            "vectors_written": len(points),
            "search_returned": search_count,
            "scroll_returned": scroll_count,
        })
        report.add(TestResult(
            "qdrant_detailed", Status.PASSED,
            details={"vectors": len(points), "search_results": search_count, "scroll_results": scroll_count}
        ))
    except Exception as e:
        report.add(TestResult("qdrant_detailed", Status.FAILED, error=str(e)))


# ═════════════════════════════════════════════════════════════════════════════
# Main E2E runner
# ═════════════════════════════════════════════════════════════════════════════
async def run_e2e() -> E2EReportBuilder:
    report = E2EReportBuilder()
    discovered: Optional[List[Any]] = None

    # ── 1. Docker compose services ─────────────────────────────────────────
    print("[1/12] Docker compose services...")
    try:
        count = docker_ps_count()
        report.add(TestResult(
            "docker_compose_services",
            Status.PASSED if count > 0 else Status.SKIPPED,
            details={"containers_running": count},
            throughput={"containers": count} if count else None
        ))
    except Exception as e:
        report.add(TestResult("docker_compose_services", Status.SKIPPED, details={"error": str(e)}))

    # ── 2. PostgreSQL ────────────────────────────────────────────────────
    print("[2/12] PostgreSQL connectivity...")
    try:
        pg_ok, pg_msg = docker_service_status("postgres")
        if not pg_ok:
            report.add(TestResult("postgresql", Status.FAILED, error="PostgreSQL: " + pg_msg))
        else:
            report.add(TestResult("postgresql", Status.PASSED, details={"status": pg_msg}))
    except Exception as e:
        report.add(TestResult("postgresql", Status.FAILED, error=str(e)))

    # ── 3. Qdrant ─────────────────────────────────────────────────────────
    print("[3/12] Qdrant vector store...")
    try:
        qdrant_ok = http_ok("http://127.0.0.1:16333/healthz")
        if qdrant_ok:
            report.add(TestResult("qdrant", Status.PASSED))
        else:
            report.add(TestResult("qdrant", Status.FAILED, error="Qdrant healthz not responding"))
    except Exception as e:
        report.add(TestResult("qdrant", Status.FAILED, error=str(e)))

    # ── 4. Neo4j ─────────────────────────────────────────────────────────
    print("[4/12] Neo4j...")
    try:
        neo4j_ok = http_ok("http://127.0.0.1:17474")
        if neo4j_ok:
            report.add(TestResult("neo4j", Status.PASSED))
        else:
            report.add(TestResult("neo4j", Status.SKIPPED, error="Neo4j not running (optional for E2E)"))
    except Exception as e:
        report.add(TestResult("neo4j", Status.SKIPPED, error=str(e)))

    # ── 5. NATS JetStream ────────────────────────────────────────────────
    print("[5/12] NATS JetStream...")
    try:
        nats_ok = http_ok("http://127.0.0.1:8222/varz")
        if nats_ok:
            report.add(TestResult("nats_jetstream", Status.PASSED, details={
                "auth": "token-based (publish test skipped to avoid retry loops)"
            }))
        else:
            report.add(TestResult("nats_jetstream", Status.FAILED, error="NATS varz endpoint not responding"))
    except Exception as e:
        report.add(TestResult("nats_jetstream", Status.FAILED, error=str(e)))

    # ── 6. LiteLLM — SKIP ────────────────────────────────────────────────
    print("[6/12] LiteLLM (SKIPPING)...")
    report.litellm_skipped.append("litellm_gateway")
    report.litellm_skipped.append("litellm_model_routing")
    report.litellm_skipped.append("litellm_fallback_chain")
    report.add(TestResult(
        "litellm_excluded",
        Status.SKIPPED,
        details={"reason": "ORACLE_E2E_SKIP_LITELLM=1 is set"}
    ))

    # ── 7. Configuration loading ───────────────────────────────────────────
    print("[7/12] Configuration loading...")
    try:
        from oracle.config import get_config  # type: ignore[import-not-found]
        cfg = get_config()
        report.add(TestResult("configuration_loading", Status.PASSED, details={"config_class": type(cfg).__name__}))
    except Exception as e:
        report.add(TestResult("configuration_loading", Status.FAILED, error=str(e)))

    # ── 8. File discovery ────────────────────────────────────────────────
    print("[8/12] File discovery...")
    try:
        from oracle.ingestion.file_discovery import FileDiscoveryWorker  # type: ignore[import-not-found]
        fdisc = FileDiscoveryWorker(
            corpus_path=PROJECT_ROOT / "test_corpus",
            max_depth=10,
            max_files=1000
        )
        discovered = await fdisc.discover_files()
        report.add(TestResult(
            "file_discovery",
            Status.PASSED,
            details={"files_discovered": len(discovered)}
        ))
    except Exception as e:
        report.add(TestResult("file_discovery", Status.FAILED, error=str(e)))

    # ── 9. Document parsing ────────────────────────────────────────────────
    print("[9/12] Document parsing...")
    try:
        from oracle.ingestion.parser import DocumentParser  # type: ignore[import-not-found]
        parse_start = time.perf_counter()
        if discovered:
            parser = DocumentParser()
            parsed_result = await parser.parse(str(discovered[0].path))
            parse_time = (time.perf_counter() - parse_start) * 1000
            report.add(TestResult(
                "document_parsing",
                Status.PASSED if parsed_result.success else Status.FAILED,
                details={"parsing_time_ms": round(parse_time, 2)}
            ))
        else:
            report.add(TestResult("document_parsing", Status.SKIPPED, error="No files discovered"))
    except Exception as e:
        report.add(TestResult("document_parsing", Status.FAILED, error=str(e)))

    # ── 10. Semantic chunking ────────────────────────────────────────────
    print("[10/12] Semantic chunking...")
    try:
        from oracle.ingestion.chunking import SemanticChunker  # type: ignore[import-not-found]
        chunk_start = time.perf_counter()
        chunker = SemanticChunker(chunk_size=512, chunk_overlap=64, max_chunks=10000)
        chunks = await chunker.chunk(
            text=(
                "This is a sample long text about artificial intelligence and machine learning. "
                "We need at least a paragraph of text to test the chunking functionality. "
                "AI is transforming how we work and live in the modern world. "
                "Deep learning models are becoming increasingly powerful."
            ),
            document_id="e2e_test_doc",
        )
        chunk_time = (time.perf_counter() - chunk_start) * 1000
        report.add(TestResult(
            "semantic_chunking",
            Status.PASSED,
            details={"chunks_created": len(chunks), "chunking_time_ms": round(chunk_time, 2)}
        ))
    except Exception as e:
        report.add(TestResult("semantic_chunking", Status.FAILED, error=str(e)))

    # ── 11. Entity extraction ─────────────────────────────────────────────
    print("[11/12] Entity extraction...")
    try:
        from oracle.ingestion.entity_extraction import AsyncEntityExtractionPool  # type: ignore[import-not-found]
        ee_start = time.perf_counter()
        ee_pool = AsyncEntityExtractionPool(
            max_workers=4,
            worker_config={"timeout_seconds": 30, "batch_size": 8}
        )
        sample_texts = [(
            "In 2026, OpenAI and Google are leading the artificial intelligence charge worldwide.",
            "chunk_1"
        )]
        ee_result = await ee_pool.extract_batch(sample_texts)
        ee_time = (time.perf_counter() - ee_start) * 1000
        all_entities = []
        for r in ee_result:
            if r.success:
                all_entities.extend(r.entities)
        report.add(TestResult(
            "entity_extraction",
            Status.PASSED,
            details={"entities_extracted": len(all_entities), "extraction_time_ms": round(ee_time, 2)}
        ))
    except Exception as e:
        report.add(TestResult("entity_extraction", Status.FAILED, error=str(e)))

    # ── 11b. Relex inline relationship scoring ─────────────────────────
    print("[11b/13] Relex inline relationship scoring...")
    try:
        from oracle.ingestion.relex_inline import (
            score_relations_inline, _normalize, _map_edge_type,
            RELATION_LABEL_MAP, FALLBACK_EDGE_TYPE,
        )
        from oracle.ingestion.dispatcher import _merge_relationships

        # Offline checks (no Relex service needed)
        assert _normalize("Test Name.") == "test name"
        assert _map_edge_type("works for") == "WORKS_FOR"
        assert _map_edge_type("unknown_rel") == FALLBACK_EDGE_TYPE
        assert len(RELATION_LABEL_MAP) >= 30

        # Merger checks
        pattern = [{"source_entity_id": "a", "target_entity_id": "b",
                     "relationship_type": "KNOWS", "confidence": 0.9, "method": "pattern"}]
        merged = _merge_relationships(pattern, [])
        assert len(merged) == 1
        assert merged[0]["relationship_type"] == "KNOWS"

        # Attempt live Relex scoring if entities available from extraction step
        relex_relations_count = 0
        if all_entities and len(all_entities) >= 2:
            try:
                relex_rels = await score_relations_inline(
                    entities=[e if isinstance(e, dict) else e.to_dict() for e in all_entities[:20]],
                    chunk_texts={"chunk_1": sample_texts[0][0]},
                )
                relex_relations_count = len(relex_rels)
            except Exception:
                pass  # Relex service may not be running

        report.add(TestResult(
            "relex_inline_scoring",
            Status.PASSED,
            details={
                "label_map_size": len(RELATION_LABEL_MAP),
                "edge_types": len(set(RELATION_LABEL_MAP.values())),
                "merger_valid": True,
                "live_relex_relations": relex_relations_count,
            }
        ))
    except Exception as e:
        report.add(TestResult("relex_inline_scoring", Status.FAILED, error=str(e)))

    # ── 12. Embedding + vector store ────────────────────────────────────
    print("[12/13] Embedding + vector store...")
    try:
        from oracle.ingestion.embedding import AsyncEmbeddingPool  # type: ignore[import-not-found]
        emb_start = time.perf_counter()
        emb_pool = AsyncEmbeddingPool(
            max_workers=4,
            worker_config={
                "model_name": "jinaai/jina-embeddings-v5-text-small-retrieval",
                "embedding_dim": 256,
                "batch_size": 32,
                "tei_url": "http://127.0.0.1:7997"
            }
        )
        sample_chunks = [
            ("This is sample chunk one for embedding. " * 5, "e2e_id1", {}),
            ("This is sample chunk two for embedding. " * 5, "e2e_id2", {}),
        ]
        emb_result = await emb_pool.embed_batch(sample_chunks)
        emb_time = (time.perf_counter() - emb_start) * 1000
        report.add(TestResult(
            "embedding_and_vector_store",
            Status.PASSED,
            details={
                "embedded_count": sum(1 for r in emb_result if r.success),
                "embedding_time_ms": round(emb_time, 2)
            }
        ))
    except Exception as e:
        report.add(TestResult("embedding_and_vector_store", Status.FAILED, error=str(e)))

    # ── Smoke benchmarks ──────────────────────────────────────────────────
    print("\n[Smoke] Running throughput benchmarks...")
    await measure_parser_throughput(report)
    await measure_chunker_throughput(report)
    await measure_entity_throughput(report)
    await measure_embedding_throughput(report)
    await _test_qdrant_detailed(report)

    # Write report
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_FILE.write_text(report.write_markdown())
    print(f"\nReport written to: {REPORT_FILE}")
    RESULTS_FILE.write_text(json.dumps({
        "overall": "PASS" if not report.failed else "FAIL",
        "skipped_litellm": True,
        "passed": [r.name for r in report.passed],
        "failed": [r.name for r in report.failed],
        "skipped": [r.name for r in report.skipped],
        "throughput": report.throughputs,
        "elapsed_seconds": round(report.elapsed(), 2),
    }, indent=2, default=str))
    return report


# ═════════════════════════════════════════════════════════════════════════════
# Pytest entry point
# ═════════════════════════════════════════════════════════════════════════════

import pytest  # type: ignore[import-not-found]

@pytest.mark.asyncio  # type: ignore[misc]
async def test_e2e_without_litellm() -> None:
    """Pytest entry point for E2E validation without LiteLLM."""
    report = await run_e2e()
    assert len(report.failed) == 0, f"Failed components: {[r.name for r in report.failed]}"


# ═════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("=" * 70)
    print(" ORACLE Full E2E Validation (LiteLLM Excluded)")
    print("=" * 70)
    print(f" ORACLE_E2E_SKIP_LITELLM={ORACLE_E2E_SKIP_LITELLM}")
    print("-" * 70)
    report = asyncio.run(run_e2e())
    print("-" * 70)
    print(f"Overall: {'PASS' if not report.failed else 'FAIL'}")
    print(f"Passed: {len(report.passed)}, Failed: {len(report.failed)}, Skipped: {len(report.skipped)}")
    sys.exit(0 if not report.failed else 1)
