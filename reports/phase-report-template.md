# Phase N — [Title] — YYYY-MM-DD

## Summary

One-paragraph description of what this phase accomplished.

## Files Created/Modified

### Modified
- `path/to/file.py` — description of change

### Created
- `path/to/file.py` — description of new file

### Deleted
- `path/to/file.py` — reason for deletion

## Services Added/Configured

| Service | Image/Version | Port | Status |
|---------|--------------|------|--------|
| Name | image:tag | 8080 | Running / Added |

## Tests & Outcomes

### Unit Tests
| Metric | Value |
|--------|-------|
| Tests run | N |
| Tests passed | N |
| Coverage | NN% |
| Execution time | Ns |

### Integration Tests
| Test | Status | Notes |
|------|--------|-------|
| Service connection | Pass/Fail | |
| Data round-trip | Pass/Fail | |
| Error handling | Pass/Fail | |

### E2E Test
| Metric | Before This Phase | After This Phase |
|--------|-------------------|------------------|
| Documents processed | N | N |
| Vectors stored | N/N (XX%) | N/N (XX%) |
| Error rate | X% | X% |
| Execution time | Xs | Xs |

## Benchmarks (if applicable)

| Operation | Ops/Sec | Latency/Item | Memory | Batch Size |
|-----------|---------|-------------|--------|------------|
| Parsing | N | Xms | XMB | N |
| Chunking | N | Xms | XMB | N |
| Embedding | N | Xms | XMB | N |
| Entity extraction | N | Xms | XMB | N |
| Vector write | N | Xms | XMB | N |

### Performance Claims (if applicable)
- Before: X ops/sec → After: Y ops/sec (Z% improvement)
- [Include profiling methodology and reproduce steps]

## Deviations from Previous Work

If this phase fixes or changes something from a prior investigation:
- **Previous hypothesis:** What was thought before
- **Actual root cause:** What was found
- **Fix:** What was changed

## Known Limitations

- Item 1
- Item 2

## Decisions Made

- Decision 1 and rationale
- Decision 2 and rationale

## Commit

```
Commit: <git-sha>
Message: "phaseN: brief-description"
```
