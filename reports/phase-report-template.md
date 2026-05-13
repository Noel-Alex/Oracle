# Phase N-Report — {Phase Name}

**Status:** {Complete | Partial}  
**Date:** YYYY-MM-DD  
**Worker:** {profile name}  
**Commit:** {git SHA}

---

## Summary

One paragraph: what was done, key metrics, what changed.

## Files Changed

| File | Action | Description |
|------|--------|-------------|
| `path/to/file.py` | modified | ... |
| `path/to/file.py` | created | ... |
| `path/to/file.py` | deleted | ... |

## TODO.md Updates

List each checkbox changed and its new status:
- [x] ... (was [ ])
- [x] ... (was [~])

## Unit Tests

```
pytest tests/ -v --ignore=tests/test_complete_e2e.py --ignore=tests/test_comprehensive_throughput.py
```

- **tests_run:** N
- **tests_passed:** N
- **tests_failed:** N
- **Coverage:** X% (on changed modules)

## Integration Tests

```
pytest tests/ -v -m integration
```

- **tests_run:** N
- **tests_passed:** N
- **Services verified:** Qdrant, Neo4j, NATS, PostgreSQL

## E2E Regression Gate Results

```
python tests/test_complete_e2e.py
```

- **Overall:** PASS / FAIL
- **Elapsed:** X.Xs
- **Elapsed:** X.Xs
- **Documents processed:** N
- **Vectors stored:** N
- **Error rate:** X%

### Stage Breakdown

| Stage | Status | Key Metrics |
|-------|--------|-------------|
| File discovery | passed | N files |
| Document parsing | passed | 0 dropped |
| Semantic chunking | passed | N chunks, 0 duplicates |
| Entity extraction | passed | N entities |
| Embedding + Qdrant | passed | N vectors stored |
| Graph write | skipped | not wired yet |
| Report/provenance | skipped | not wired yet |

### Result File

Machine-readable results at: `tests/e2e_results.json`

## Throughput Benchmarks

| Metric | Before | After | Change |
|--------|--------|-------|--------|
| Ops/sec | — | — | — |
| Latency (p50) | — | — | — |
| Memory (peak) | — | — | — |

## Codebase Hygiene

- [ ] No dead backup files
- [ ] No commented-out code blocks
- [ ] No unresolved TODOs (all tracked in TODO.md)
- [ ] No duplicate modules
- [ ] All imports resolve
- [ ] git status clean

## Known Limitations / Residual Risk

- ... (things to watch for, edge cases, deferred items)

## Decisions Made

- ... (key technical choices and rationale)
