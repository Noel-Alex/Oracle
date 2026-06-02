#!/usr/bin/env python3
"""
vLLM Enrichment Integration Test & Benchmark

Tests vLLM-hosted MiniCPM5-1B for graph enrichment:
1. Service health + model availability
2. Basic chat completion
3. Guided JSON structured output (the exact schema enrichment uses)
4. Classification accuracy on known entity pairs
5. Throughput benchmark: pairs/sec at various batch sizes/concurrency
6. End-to-end enrichment against live FalkorDB data

Usage:
    python tests/test_vllm_enrichment.py                 # full suite
    python tests/test_vllm_enrichment.py --smoke         # health + basic checks only
    python tests/test_vllm_enrichment.py --benchmark     # throughput benchmark only
    python tests/test_vllm_enrichment.py --enrich-limit 200  # enrichment pass on real data

Requires:
    - vLLM running on VLLM_URL (default: http://localhost:8002/v1)
    - FalkorDB running (for --enrich tests)
    - openai, httpx packages
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

VLLM_URL = os.getenv("VLLM_URL", "http://localhost:8002/v1")
VLLM_MODEL = "openbmb/MiniCPM5-1B"

TEST_PAIRS_FILE = Path(__file__).parent / "enrichment_test_pairs.json"

BATCH_SIZES = [1, 4, 8, 16, 32]
CONCURRENCY_LEVELS = [1, 2, 4]

ENRICHMENT_SYSTEM_PROMPT = """You are a knowledge graph enrichment agent. Given entity pairs and their context snippets from documents, classify each relationship.

For each entity pair, output a JSON object with:
- relationship_type: one of [WORKS_FOR, FOUNDED, LOCATED_IN, PART_OF, COMPETITOR, SUPPLIER_TO, ACQUIRED, INVESTED_IN, COLLABORATES_WITH, RELATED_TO, NO_RELATION]
- confidence: 0.0 to 1.0 (how confident you are in this classification)
- evidence: short quote or reasoning from the context (max 100 chars)
- direction: "forward" if source->target matches the relationship type, "reverse" if it's the inverse

Only classify pairs where you find genuine evidence. Use NO_RELATION if no meaningful relationship exists.
Output a JSON array of results: [{"entity_pair": ["EntityA", "EntityB"], "relationship_type": "...", ...}]"""


GUIDED_JSON_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "entity_pair": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 2,
                "maxItems": 2,
            },
            "relationship_type": {"type": "string"},
            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "evidence": {"type": "string", "maxLength": 200},
            "direction": {"type": "string", "enum": ["forward", "reverse"]},
        },
        "required": ["entity_pair", "relationship_type", "confidence"],
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class Colors:
    GREEN = "\033[92m"
    RED = "\033[91m"
    YELLOW = "\033[93m"
    CYAN = "\033[96m"
    BOLD = "\033[1m"
    RESET = "\033[0m"


def strip_thinking(content: str) -> str:
    """Strip MiniCPM5 <think>...</think> reasoning prefix from response.

    Handles two cases:
    1. Closed tag: <think>reasoning</think>\\n{json} → {json}
    2. Unclosed tag (truncated): <think>reasoning... → empty (no JSON)
    """
    import re
    # Try closed tag first
    if "</think>" in content:
        cleaned = re.sub(r"<think>.*?</think>\s*", "", content, flags=re.DOTALL)
        return cleaned.strip()
    # Unclosed <think> — model consumed all tokens on reasoning, no JSON
    if content.strip().startswith("<think>"):
        # Last resort: try to find JSON after the last complete sentence
        # (unlikely but worth trying)
        return ""
    return content.strip()


def ok(msg: str) -> str:
    return f"{Colors.GREEN}✓{Colors.RESET} {msg}"


def fail(msg: str) -> str:
    return f"{Colors.RED}✗{Colors.RESET} {msg}"


def warn(msg: str) -> str:
    return f"{Colors.YELLOW}⚠{Colors.RESET} {msg}"


def info(msg: str) -> str:
    return f"{Colors.CYAN}→{Colors.RESET} {msg}"


def section(title: str) -> str:
    return f"\n{Colors.BOLD}{'='*60}\n  {title}\n{'='*60}{Colors.RESET}"


# ---------------------------------------------------------------------------
# Test Functions
# ---------------------------------------------------------------------------


async def check_health(client: Any) -> Tuple[bool, str]:
    """Check vLLM /health endpoint."""
    import httpx

    health_url = VLLM_URL.replace("/v1", "/health")
    try:
        async with httpx.AsyncClient() as http:
            resp = await http.get(health_url, timeout=10)
            if resp.status_code == 200:
                return True, f"vLLM healthy at {health_url}"
            return False, f"Health check returned {resp.status_code}"
    except Exception as e:
        return False, str(e)


async def check_models(client: Any) -> Tuple[bool, str, List[str]]:
    """Check /v1/models endpoint — model loaded?"""
    try:
        models = await client.models.list()
        names = [m.id for m in models.data]
        if VLLM_MODEL in names:
            return True, f"Model '{VLLM_MODEL}' loaded", names
        return False, f"Model '{VLLM_MODEL}' not found. Available: {names}", names
    except Exception as e:
        return False, str(e), []


async def test_basic_completion(client: Any) -> Tuple[bool, str, float]:
    """Test basic chat completion — is the model responding?"""
    t0 = time.monotonic()
    try:
        resp = await client.chat.completions.create(
            model=VLLM_MODEL,
            messages=[{"role": "user", "content": "Reply with exactly: OK"}],
            temperature=0.0,
            max_tokens=128,
        )
        elapsed = time.monotonic() - t0
        content = resp.choices[0].message.content
        if content and content.strip():
            return True, f"Response: '{content.strip()[:80]}' ({elapsed:.2f}s)", elapsed
        # Check reasoning field (vLLM reasoning parser extracts think tags)
        reasoning = getattr(resp.choices[0].message, 'reasoning', None)
        if reasoning:
            return True, f"Response (reasoning): '{reasoning[:80]}...' ({elapsed:.2f}s)", elapsed
        return False, "Empty response (no content or reasoning)", elapsed
    except Exception as e:
        elapsed = time.monotonic() - t0
        return False, str(e), elapsed


async def test_guided_json(client: Any) -> Tuple[bool, str]:
    """Test guided JSON structured output — the exact schema enrichment uses."""
    pairs = [
        ("Elon Musk", "Tesla", "Person", "Organization",
         "Elon Musk is the CEO of Tesla, which he joined in 2004."),
        ("iPhone", "Apple Inc", "Product", "Organization",
         "The iPhone is Apple's flagship smartphone product."),
    ]

    prompt_lines = ["Classify the relationships for these entity pairs:\n"]
    for i, (a, b, at, bt, ctx) in enumerate(pairs):
        prompt_lines.append(
            f"Pair {i+1}: [{a}] ({at}) <-> [{b}] ({bt})\n  Context: {ctx}\n"
        )
    prompt_lines.append("\nOutput a JSON array of classifications.")
    user_prompt = "\n".join(prompt_lines)

    try:
        resp = await client.chat.completions.create(
            model=VLLM_MODEL,
            messages=[
                {"role": "system", "content": ENRICHMENT_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,
            max_tokens=2048,
            extra_body={"guided_json": json.dumps(GUIDED_JSON_SCHEMA)},
        )

        content = resp.choices[0].message.content
        # vLLM reasoning parser may leave content null if thinking consumed all tokens
        if not content:
            reasoning = getattr(resp.choices[0].message, 'reasoning', None)
            if reasoning:
                return False, f"Model only output reasoning (no JSON). Reasoning: {reasoning[:100]}..."
            return False, "Empty guided JSON response (no content or reasoning)"

        content = strip_thinking(content)
        parsed = json.loads(content)
        if isinstance(parsed, dict):
            parsed = [parsed]

        valid = [
            r for r in parsed
            if r.get("relationship_type", "NO_RELATION") != "NO_RELATION"
        ]
        return (
            True,
            f"Guided JSON OK: {len(parsed)} results, {len(valid)} non-NO_RELATION ({json.dumps(valid)[:200]})",
        )
    except json.JSONDecodeError:
        return False, f"JSON parse error. Raw: {content[:200] if content else 'None'}"
    except Exception as e:
        return False, str(e)


async def test_classification_accuracy(
    client: Any, test_pairs: List[Dict[str, str]]
) -> Tuple[float, List[Dict[str, Any]]]:
    """Test classification accuracy against known pairs. Returns accuracy and detailed results."""
    from openai import AsyncOpenAI

    batch = []
    for p in test_pairs:
        batch.append((
            p["entity_a"], p["entity_b"],
            p["entity_a_type"], p["entity_b_type"],
            p.get("context", ""),
        ))

    prompt_lines = ["Classify the relationships for these entity pairs:\n"]
    for i, (a, b, at, bt, ctx) in enumerate(batch):
        prompt_lines.append(
            f"Pair {i+1}: [{a}] ({at}) <-> [{b}] ({bt})\n  Context: {ctx}\n"
        )
    prompt_lines.append("\nOutput a JSON array of classifications.")
    user_prompt = "\n".join(prompt_lines)

    try:
        resp = await client.chat.completions.create(
            model=VLLM_MODEL,
            messages=[
                {"role": "system", "content": ENRICHMENT_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,
            max_tokens=2048,
            extra_body={"guided_json": json.dumps(GUIDED_JSON_SCHEMA)},
        )

        content = resp.choices[0].message.content
        if not content:
            reasoning = getattr(resp.choices[0].message, 'reasoning', None)
            if reasoning:
                print(fail(f"Model only output reasoning, no JSON. Reasoning length: {len(reasoning)} chars"))
            return 0.0, []

        content = strip_thinking(content)
        parsed = json.loads(content)
        if isinstance(parsed, dict):
            parsed = [parsed]

        correct = 0
        total = len(test_pairs)
        results = []

        for p in test_pairs:
            a, b = p["entity_a"], p["entity_b"]
            expected = p["expected_relation"].upper()
            found = None
            for r in parsed:
                pair = r.get("entity_pair", [])
                if len(pair) >= 2:
                    pa, pb = pair[0], pair[1]
                    # Match in either direction
                    if (a.lower() in pa.lower() and b.lower() in pb.lower()) or \
                       (a.lower() in pb.lower() and b.lower() in pa.lower()):
                        found = r
                        break

            rel = found.get("relationship_type", "NOT_FOUND") if found else "NOT_FOUND"
            conf = found.get("confidence", 0) if found else 0
            is_correct = rel.upper() == expected

            if is_correct:
                correct += 1

            results.append({
                "entity_a": a,
                "entity_b": b,
                "expected": expected,
                "predicted": rel,
                "confidence": conf,
                "correct": is_correct,
                "evidence": found.get("evidence", "") if found else "",
            })

        accuracy = correct / total if total > 0 else 0
        return accuracy, results

    except Exception as e:
        print(fail(f"Classification error: {e}"))
        return 0.0, []


async def benchmark_throughput(
    client: Any,
    batch_size: int,
    num_pairs: int = 128,
    concurrency: int = 1,
) -> Dict[str, float]:
    """Benchmark pairs/sec at given batch size and concurrency."""

    # Generate synthetic pairs
    synthetic = [
        (
            f"Entity_A_{i}", f"Entity_B_{i}",
            "Organization", "Organization",
            f"Entity A {i} and Entity B {i} are mentioned together in the same paragraph about business operations."
        )
        for i in range(num_pairs)
    ]

    chunks = [
        synthetic[i:i + batch_size]
        for i in range(0, len(synthetic), batch_size)
    ]

    async def _classify_chunk(chunk_idx: int, pairs: List) -> Tuple[int, float]:
        prompt_lines = ["Classify the relationships for these entity pairs:\n"]
        for j, (a, b, at, bt, ctx) in enumerate(pairs):
            prompt_lines.append(
                f"Pair {j+1}: [{a}] ({at}) <-> [{b}] ({bt})\n  Context: {ctx}\n"
            )
        prompt_lines.append("\nOutput a JSON array of classifications.")
        user_prompt = "\n".join(prompt_lines)

        t0 = time.monotonic()
        try:
            resp = await client.chat.completions.create(
                model=VLLM_MODEL,
                messages=[
                    {"role": "system", "content": ENRICHMENT_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,
                max_tokens=2048,
                extra_body={"guided_json": json.dumps(GUIDED_JSON_SCHEMA)},
            )
            elapsed = time.monotonic() - t0

            content = resp.choices[0].message.content
            if content:
                try:
                    content = strip_thinking(content)
                    parsed = json.loads(content)
                    if isinstance(parsed, dict):
                        parsed = [parsed]
                    valid = [r for r in parsed if r.get("relationship_type", "NO_RELATION") != "NO_RELATION"]
                    return len(valid), elapsed
                except json.JSONDecodeError:
                    pass
            return 0, elapsed
        except Exception:
            elapsed = time.monotonic() - t0
            return 0, elapsed

    sem = asyncio.Semaphore(concurrency)

    async def _limited(chunk_idx: int, pairs: List) -> Tuple[int, float]:
        async with sem:
            return await _classify_chunk(chunk_idx, pairs)

    tasks = [_limited(i, chunk) for i, chunk in enumerate(chunks)]
    t_total_start = time.monotonic()
    results = await asyncio.gather(*tasks)
    total_elapsed = time.monotonic() - t_total_start

    total_classified = sum(r[0] for r in results)
    latencies = [r[1] for r in results if r[1] > 0]
    latencies.sort()

    return {
        "batch_size": batch_size,
        "concurrency": concurrency,
        "total_pairs": num_pairs,
        "total_classified": total_classified,
        "total_time_s": round(total_elapsed, 2),
        "pairs_per_sec": round(total_classified / total_elapsed, 2) if total_elapsed > 0 else 0,
        "num_batches": len(chunks),
        "p50_latency_s": round(latencies[len(latencies) // 2], 3) if latencies else 0,
        "p95_latency_s": round(latencies[int(len(latencies) * 0.95)], 3) if latencies else 0,
        "p99_latency_s": round(latencies[int(len(latencies) * 0.99)], 3) if latencies else 0,
        "json_parse_success_rate": round(
            sum(1 for r in results if r[0] > 0) / max(len(results), 1), 2
        ),
    }


async def run_enrichment_pass_on_falkordb(limit: int = 200) -> Dict[str, Any]:
    """Run a real enrichment pass against FalkorDB data."""
    result = {"success": False, "targets_found": 0, "edges_written": 0, "elapsed_s": 0}

    try:
        # Add oracle package to path
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

        from oracle.enrichment.graph_enricher import (
            EnrichmentConfig,
            GraphEnrichmentWorker,
        )

        config = EnrichmentConfig(
            vllm_url=VLLM_URL,
            falkordb_host=os.getenv("FALKORDB_HOST", "localhost"),
            falkordb_port=int(os.getenv("FALKORDB_PORT", "17379")),
            falkordb_password=os.getenv("FALKORDB_PASSWORD", ""),
            falkordb_graph=os.getenv("FALKORDB_GRAPH_NAME", "oracle"),
            max_enrichments_per_run=limit,
        )

        print(info(f"Connecting to FalkorDB at {config.falkordb_host}:{config.falkordb_port}..."))
        worker = GraphEnrichmentWorker(config=config)
        await worker.connect()

        print(info(f"Finding enrichment targets (limit={limit})..."))
        t0 = time.monotonic()
        targets = await worker.find_enrichment_targets(limit=limit)
        result["targets_found"] = len(targets)

        if not targets:
            print(warn("No enrichment targets found in FalkorDB."))
            await worker.close()
            return result

        print(ok(f"Found {len(targets)} targets. Classifying via vLLM..."))

        # Show target breakdown
        reasons = {}
        for t in targets:
            r = t.get("reason", "unknown")
            reasons[r] = reasons.get(r, 0) + 1
        for reason, count in sorted(reasons.items()):
            print(f"    {reason}: {count}")

        edges = await worker.process_batch(targets)
        result["edges_classified"] = len(edges)

        if edges:
            print(info(f"Writing {len(edges)} enriched edges to FalkorDB..."))
            written = await worker.write_enriched_edges(edges)
            result["edges_written"] = written
            print(ok(f"{written} edges written to FalkorDB"))

            # Show relationship type distribution
            rel_types = {}
            for e in edges:
                rt = e.get("relationship_type", "UNKNOWN")
                rel_types[rt] = rel_types.get(rt, 0) + 1
            print("\n  Relationship type distribution:")
            for rt, count in sorted(rel_types.items(), key=lambda x: -x[1]):
                print(f"    {rt}: {count}")

        elapsed = time.monotonic() - t0
        result["elapsed_s"] = round(elapsed, 2)
        result["pairs_per_sec"] = round(result["edges_classified"] / elapsed, 2) if elapsed > 0 else 0
        result["success"] = True

        await worker.close()

    except ImportError as e:
        result["error"] = f"Import error: {e}"
        print(fail(f"Cannot import oracle.enrichment: {e}"))
        print(warn("Run from ORACLE project root: PYTHONPATH=. python tests/test_vllm_enrichment.py --enrich"))
    except Exception as e:
        result["error"] = str(e)
        print(fail(f"Enrichment pass failed: {e}"))

    return result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


async def main():
    parser = argparse.ArgumentParser(description="vLLM Enrichment Integration Test")
    parser.add_argument("--smoke", action="store_true", help="Health + basic checks only")
    parser.add_argument("--benchmark", action="store_true", help="Throughput benchmark only")
    parser.add_argument("--enrich", action="store_true", help="Run enrichment pass on FalkorDB data")
    parser.add_argument("--enrich-limit", type=int, default=200, help="Max targets for enrichment pass")
    parser.add_argument("--vllm-url", default=VLLM_URL, help="vLLM endpoint URL")
    args = parser.parse_args()

    VLLM_URL_ACTUAL = args.vllm_url
    print(section("vLLM Enrichment Integration Test"))
    print(f"  vLLM URL: {VLLM_URL_ACTUAL}")
    print(f"  Model:    {VLLM_MODEL}")

    # ------------------------------------------------------------------
    # Connect
    # ------------------------------------------------------------------
    from openai import AsyncOpenAI
    import httpx

    client = AsyncOpenAI(
        base_url=VLLM_URL_ACTUAL,
        api_key="not-needed",
        timeout=120.0,
        max_retries=2,
        http_client=httpx.AsyncClient(
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
        ),
    )

    results = {"passed": 0, "failed": 0, "warnings": 0}

    try:
        # ── 1. Health Check ──────────────────────────────────
        print(section("1. Service Health"))
        success, msg = await check_health(client)
        if success:
            print(ok(msg))
            results["passed"] += 1
        else:
            print(fail(msg))
            results["failed"] += 1
            print(fail("vLLM not reachable — aborting."))
            return 1

        # ── 2. Model Check ───────────────────────────────────
        print(section("2. Model Availability"))
        success, msg, models = await check_models(client)
        if success:
            print(ok(msg))
            results["passed"] += 1
        else:
            print(fail(msg))
            results["failed"] += 1
            return 1

        # ── 3. Basic Completion ──────────────────────────────
        print(section("3. Basic Chat Completion"))
        success, msg, elapsed = await test_basic_completion(client)
        if success:
            print(ok(msg))
            results["passed"] += 1
        else:
            print(fail(msg))
            results["failed"] += 1
            return 1

        if args.smoke:
            print(section("Smoke test complete — all critical checks passed"))
            return 0

        # ── 4. Guided JSON ───────────────────────────────────
        print(section("4. Guided JSON (Structured Output)"))
        success, msg = await test_guided_json(client)
        if success:
            print(ok(msg))
            results["passed"] += 1
        else:
            print(fail(msg))
            results["failed"] += 1

        # ── 5. Classification Accuracy ───────────────────────
        print(section("5. Classification Accuracy (Known Pairs)"))
        if TEST_PAIRS_FILE.exists():
            test_data = json.loads(TEST_PAIRS_FILE.read_text())
            test_pairs = test_data["test_pairs"]
            print(f"  Testing {len(test_pairs)} known entity pairs...")

            accuracy, details = await test_classification_accuracy(client, test_pairs)

            for d in details:
                status = ok if d["correct"] else fail
                pair_label = f"{d['entity_a']} <-> {d['entity_b']}"
                print(
                    f"  {status(pair_label)} "
                    f"expected={d['expected']} predicted={d['predicted']} "
                    f"conf={d['confidence']:.2f}"
                )

            print(f"\n  Accuracy: {accuracy*100:.1f}% ({sum(1 for d in details if d['correct'])}/{len(details)})")

            if accuracy >= 0.70:
                print(ok(f"Accuracy {accuracy*100:.0f}% >= 70% threshold"))
                results["passed"] += 1
            elif accuracy >= 0.50:
                print(warn(f"Accuracy {accuracy*100:.0f}% >= 50% but < 70% threshold"))
                results["warnings"] += 1
            else:
                print(fail(f"Accuracy {accuracy*100:.0f}% < 50% threshold"))
                results["failed"] += 1
        else:
            print(warn(f"Test pairs file not found: {TEST_PAIRS_FILE}"))
            results["warnings"] += 1

        # ── 6. Throughput Benchmark ──────────────────────────
        if args.benchmark or not args.enrich:
            print(section("6. Throughput Benchmark"))
            bench_results = []

            for concurrency in CONCURRENCY_LEVELS:
                for batch_size in BATCH_SIZES:
                    print(f"\n  Batch={batch_size} Concurrency={concurrency}...", end=" ", flush=True)
                    result = await benchmark_throughput(
                        client, batch_size=batch_size, num_pairs=64, concurrency=concurrency
                    )
                    bench_results.append(result)
                    print(
                        f"{result['pairs_per_sec']} pairs/sec "
                        f"(p50={result['p50_latency_s']}s p95={result['p95_latency_s']}s)"
                    )

            # Summary table
            print(f"\n  {'Batch':>6} {'Conc':>5} {'Pairs/s':>8} {'P50(s)':>8} {'P95(s)':>8} {'Parse%':>7}")
            print(f"  {'-'*6} {'-'*5} {'-'*8} {'-'*8} {'-'*8} {'-'*7}")
            for r in bench_results:
                print(
                    f"  {r['batch_size']:>6} {r['concurrency']:>5} {r['pairs_per_sec']:>8.1f} "
                    f"{r['p50_latency_s']:>8.3f} {r['p95_latency_s']:>8.3f} {r['json_parse_success_rate']:>6.0%}"
                )

            best = max(bench_results, key=lambda r: r["pairs_per_sec"])
            print(f"\n  Best: batch={best['batch_size']} conc={best['concurrency']} -> {best['pairs_per_sec']} pairs/sec")

            if best["pairs_per_sec"] < 1:
                print(warn("Throughput < 1 pair/sec — vLLM may be under heavy load or misconfigured"))
                results["warnings"] += 1
            else:
                results["passed"] += 1

        # ── 7. Enrichment Pass on FalkorDB ───────────────────
        if args.enrich:
            print(section("7. Enrichment Pass (FalkorDB)"))
            enrich_result = await run_enrichment_pass_on_falkordb(limit=args.enrich_limit)

            print(f"\n  Targets found:    {enrich_result.get('targets_found', 0)}")
            print(f"  Edges classified: {enrich_result.get('edges_classified', 0)}")
            print(f"  Edges written:    {enrich_result.get('edges_written', 0)}")
            print(f"  Time:             {enrich_result.get('elapsed_s', 0)}s")
            print(f"  Pairs/sec:        {enrich_result.get('pairs_per_sec', 0)}")

            if enrich_result.get("success"):
                print(ok("Enrichment pass complete"))
                results["passed"] += 1
            else:
                print(fail(f"Enrichment pass failed: {enrich_result.get('error', 'unknown')}"))
                results["failed"] += 1

    finally:
        await client.close()

    # ── Summary ────────────────────────────────────────────
    print(section("Summary"))
    print(f"  Passed:  {results['passed']}")
    print(f"  Failed:  {results['failed']}")
    print(f"  Warnings:{results['warnings']}")

    if results["failed"] == 0 and results["warnings"] == 0:
        print(ok("All tests passed"))
        return 0
    elif results["failed"] == 0:
        print(warn("All critical tests passed (warnings noted)"))
        return 0
    else:
        print(fail(f"{results['failed']} tests failed"))
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
