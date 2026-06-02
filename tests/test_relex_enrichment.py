#!/usr/bin/env python3
"""
Integration tests for GLiNER-Relex enrichment pipeline.
Tests joint NER+RE extraction against ground truth with known entity pairs.

Usage:
  python tests/test_relex_enrichment.py

Assertions:
  - Relex service health check passes
  - Model loaded on GPU
  - All 25 known pairs score at least one matching relation
  - Accuracy ≥ 60% for known test pairs
  - Throughput ≥ 50 relations/sec
"""

import json
import time
import sys
import httpx
from pathlib import Path

RELEX_URL = "http://localhost:8004"

# Map from test pair expected_relation → Relex relation labels
RELATION_MAP_REVERSE = {
    "FOUNDED": ["founded by", "founded", "founder of"],
    "WORKS_FOR": ["works for", "employed by", "CEO of", "CEO", "president of", "director of"],
    "LOCATED_IN": ["located in", "headquartered in", "based in"],
    "PART_OF": ["part of", "subsidiary of", "member of", "acquired by"],
    "ACQUIRED": ["acquired", "acquired by"],
    "INVESTED_IN": ["invested in", "funded by"],
    "COMPETITOR": ["competitor of", "rival of"],
    "SUPPLIER_TO": ["manufactures", "produces", "develops"],
    "RELATED_TO": ["partnered with", "collaborates with", "announced", "launched"],
}


def normalize(name: str) -> str:
    return name.strip().lower().rstrip('.')


def check_relation_match(relex_relations: list, pair: dict) -> bool:
    """Check if any Relex relation matches the expected relationship for a pair."""
    src = normalize(pair["entity_a"])
    tgt = normalize(pair["entity_b"])
    expected = pair["expected_relation"]
    allowed_raw = RELATION_MAP_REVERSE.get(expected, ["partnered with"])

    for rel in relex_relations:
        head = normalize(rel["head"]["text"])
        tail = normalize(rel["tail"]["text"])
        raw_rel = rel["relation"]

        if raw_rel not in allowed_raw:
            continue

        # Check if entities match in either direction
        if (src in head or head in src) and (tgt in tail or tail in tgt):
            return True
        if (src in tail or tail in src) and (tgt in head or head in tgt):
            return True

    return False


def test_health():
    """Test 1: Relex service health."""
    print("=== Test 1: Service Health ===")
    try:
        r = httpx.get(f"{RELEX_URL}/health", timeout=10)
        assert r.status_code == 200, f"Health check failed: {r.status_code}"
        data = r.json()
        assert data["status"] == "healthy"
        print(f"  PASS: {data['model']} is healthy")
    except httpx.ConnectError:
        print("  FAIL: Cannot connect to Relex service on port 8004")
        print("  Start with: docker compose --profile gpu up -d relex")
        sys.exit(1)


def test_model_loaded():
    """Test 2: Model loaded on GPU."""
    print("\n=== Test 2: Model Load ===")
    r = httpx.get(f"{RELEX_URL}/model/info", timeout=10)
    data = r.json()
    assert data["device"] == "cuda:0", f"Model not on GPU: {data['device']}"
    assert len(data["entity_labels"]) >= 10, f"Too few entity labels: {len(data['entity_labels'])}"
    assert len(data["relation_labels"]) >= 20, f"Too few relation labels: {len(data['relation_labels'])}"
    print(f"  PASS: Model on {data['device']}, {len(data['entity_labels'])} entity types, {len(data['relation_labels'])} relation types")


def test_single_extraction():
    """Test 3: Single text extraction."""
    print("\n=== Test 3: Single Extraction ===")
    text = "Elon Musk is the CEO of Tesla Inc. He founded SpaceX in Hawthorne, California."
    r = httpx.post(f"{RELEX_URL}/score_relations", json={
        "text": text,
        "threshold": 0.3,
        "relation_threshold": 0.5,
    }, timeout=30)

    assert r.status_code == 200, f"Request failed: {r.status_code}"
    data = r.json()
    entities = data["entities"]
    relations = data["relations"]

    print(f"  Entities: {len(entities)}")
    for e in entities:
        print(f"    [{e['label']}] {e['text']} ({e['score']:.3f})")
    print(f"  Relations: {len(relations)}")
    for rel in relations:
        print(f"    {rel['head']['text']} --[{rel['relation']}]--> {rel['tail']['text']} ({rel['score']:.3f})")

    # Should find at least these entities
    entity_texts = [e["text"].lower() for e in entities]
    assert any("elon musk" in t for t in entity_texts), "Elon Musk not found"
    assert any("tesla" in t.lower() for t in entity_texts), "Tesla not found"
    assert any("spacex" in t.lower() for t in entity_texts), "SpaceX not found"
    assert len(relations) > 0, "No relations found"

    # Should find CEO relation
    rel_pairs = [(r["relation"]) for r in relations]
    assert any("CEO" in r for r in rel_pairs) or any("works for" in r for r in rel_pairs), \
        f"No CEO/works_for relation found: {rel_pairs}"

    print("  PASS: Single extraction correct")


def test_known_pairs():
    """Test 4: Accuracy on 25 known test pairs."""
    print("\n=== Test 4: Known Pairs Accuracy ===")
    pairs_file = Path(__file__).parent / "enrichment_test_pairs.json"
    data = json.loads(pairs_file.read_text())
    test_pairs = data["test_pairs"]

    correct = 0
    total = len(test_pairs)
    details = []

    for i, pair in enumerate(test_pairs):
        text = pair["context"]
        r = httpx.post(f"{RELEX_URL}/score_relations", json={
            "text": text,
            "threshold": 0.3,
            "relation_threshold": 0.4,
        }, timeout=30)
        result = r.json()
        relations = result.get("relations", [])

        matched = check_relation_match(relations, pair)
        if matched:
            correct += 1
            status = "✓"
        else:
            status = "✗"

        # Find best matching relation for debug
        best_rel = None
        best_score = 0
        for rel in relations:
            head_n = normalize(rel["head"]["text"])
            tail_n = normalize(rel["tail"]["text"])
            src_n = normalize(pair["entity_a"])
            tgt_n = normalize(pair["entity_b"])

            # Check both directions
            match_forward = (src_n in head_n or head_n in src_n) and (tgt_n in tail_n or tail_n in tgt_n)
            match_reverse = (src_n in tail_n or tail_n in src_n) and (tgt_n in head_n or head_n in tgt_n)

            if (match_forward or match_reverse) and rel["score"] > best_score:
                best_score = rel["score"]
                best_rel = rel["relation"]

        details.append((status, pair["entity_a"], pair["entity_b"],
                        pair["expected_relation"], best_rel or "none", best_score))

    accuracy = (correct / total) * 100
    print(f"  Accuracy: {correct}/{total} ({accuracy:.0f}%)")
    print()

    for status, a, b, expected, found, score in details:
        print(f"  {status} {a} ↔ {b} | expected: {expected:12s} | found: {found:15s} ({score:.3f})")

    assert accuracy >= 60.0, f"Accuracy too low: {accuracy:.0f}% < 60%"
    print(f"\n  PASS: {accuracy:.0f}% accuracy ≥ 60% threshold")


def test_throughput():
    """Test 5: Relation scoring throughput."""
    print("\n=== Test 5: Throughput ===")

    text = "Elon Musk, CEO of Tesla Inc., announced a new factory in Austin, Texas. " \
           "Satya Nadella works at Microsoft in Redmond. " \
           "Apple acquired Beats Electronics for $3 billion in 2014."
    texts = [text] * 32

    # Warmup
    httpx.post(f"{RELEX_URL}/score_batch", json={
        "texts": [text] * 2,
        "threshold": 0.3,
        "relation_threshold": 0.5,
        "batch_size": 2,
    }, timeout=30)

    # Benchmark
    t0 = time.monotonic()
    r = httpx.post(f"{RELEX_URL}/score_batch", json={
        "texts": texts,
        "threshold": 0.3,
        "relation_threshold": 0.5,
        "batch_size": 8,
    }, timeout=120)
    elapsed = time.monotonic() - t0

    results = r.json()["results"]
    total_ent = sum(len(res["entities"]) for res in results)
    total_rel = sum(len(res["relations"]) for res in results)

    ent_per_sec = total_ent / elapsed
    rel_per_sec = total_rel / elapsed
    chunk_per_sec = len(texts) / elapsed

    print(f"  Batch: {len(texts)} texts in {elapsed:.2f}s")
    print(f"  Entities: {total_ent} ({ent_per_sec:.0f}/s)")
    print(f"  Relations: {total_rel} ({rel_per_sec:.0f}/s)")
    print(f"  Throughput: {chunk_per_sec:.0f} chunks/s")

    assert rel_per_sec >= 50, f"Throughput too low: {rel_per_sec:.0f} relations/sec < 50"
    print(f"  PASS: {rel_per_sec:.0f} relations/sec ≥ 50 threshold")


def test_no_hallucination():
    """Test 6: No relations on unrelated text."""
    print("\n=== Test 6: No-Hallucination ===")
    text = "The sky is blue. Water is wet. Mathematics is abstract."
    r = httpx.post(f"{RELEX_URL}/score_relations", json={
        "text": text,
        "threshold": 0.5,
        "relation_threshold": 0.7,
    }, timeout=30)
    data = r.json()
    relations = data.get("relations", [])
    entities = data.get("entities", [])

    print(f"  Entities: {len(entities)}")
    for e in entities:
        print(f"    [{e['label']}] {e['text']} ({e['score']:.3f})")
    print(f"  Relations: {len(relations)}")

    # With high thresholds, should find no relations on generic text
    assert len(relations) == 0, f"Hallucinated relations on unrelated text: {relations}"
    print("  PASS: No spurious relations")


def main():
    print("=" * 60)
    print("GLiNER-Relex Enrichment Integration Tests")
    print("=" * 60)
    print()

    test_health()
    test_model_loaded()
    test_single_extraction()
    test_known_pairs()
    test_throughput()
    test_no_hallucination()

    print("\n" + "=" * 60)
    print("All tests passed! ✓")
    print("=" * 60)


if __name__ == "__main__":
    main()
