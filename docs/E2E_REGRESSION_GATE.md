# ORACLE — E2E Regression Gate

**Status:** MANDATORY  
**Applies to:** All pipeline-affecting changes and all phase completions  
**Enforced by:** Worker protocol before `kanban_complete` / `kanban_comment`

---

## What this gate does

After every pipeline-affecting code change and after every phase completion, the E2E regression gate validates the full ingestion pipeline end-to-end. It catches cross-component failures that unit or integration tests miss.

## Command

```bash
cd ~/Documents/hermes-projects/oracle
source .venv/bin/activate

# Test corpus (fast, for CI/dev)
python tests/test_complete_e2e.py

# pytest mode
pytest tests/test_complete_e2e.py -v
```

## Stages validated

| Stage | What it checks |
|-------|----------------|
| File discovery | Files found in `test_corpus` (or full corpus) |
| Document parsing | **No dropped documents** — every discovered file must parse |
| Semantic chunking | **No duplicate chunk IDs** — every chunk is unique |
| Entity extraction | GLiNER2 extraction completes without errors |
| Embedding + Qdrant | **Correct vector count** — embedded == stored, no data loss |
| Graph write | Validates knowledge graph (conditional — skips until wired) |
| Report/provenance | Validates reporting (conditional — skips until wired) |

## Pass/fail criteria

**ALL of the following must be true:**

1. `documents_parsed == documents_discovered` — zero dropped documents
2. `duplicate_chunks == 0` — zero duplicate chunk IDs
3. `vectors_in_qdrant > 0` — at least one vector stored
4. `vector_count_matches` — embedded count equals Qdrant stored count
5. No stage status is `failed`

If any criterion fails, the gate returns `overall: "FAIL"` and writes detailed diagnostics.

## Machine-readable result file

After every run, `tests/e2e_results.json` is created with this structure:

```json
{
  "timestamp": "2026-05-13T19:30:00+0000",
  "elapsed_seconds": 45.12,
  "overall": "PASS",

  "stages": [
    {
      "stage": "file_discovery",
      "status": "passed",
      "passed": true,
      "files_discovered": 21
    },
    {
      "stage": "document_parsing",
      "status": "passed",
      "passed": true,
      "documents_discovered": 21,
      "documents_parsed": 21,
      "dropped_documents": 0
    },
    // ... more stages
  ],

  "failure_details": [
    {
      "stage": "semantic_chunking",
      "error": "duplicate chunks: 3"
    }
  ]
}
```

### Key fields for debugging

| Field | Meaning |
|-------|---------|
| `stages[*].status` | `passed`, `failed`, or `skipped` |
| `stages[*].passed` | Boolean — true means this stage met its gate |
| `failure_details` | Array of failed stages with error summaries |
| `elapsed_seconds` | Total wall time |

## Integration with phase completion

The `docs/PHASE_COMPLETION_PROTOCOL.md` Step 5 mandates running this gate. Phase reports include the E2E results section (see `reports/phase-report-template.md`).

## Integration with TODO.md

Housekeeping rule 2 in `TODO.md` requires: "After every phase: run full E2E test, verify no regressions."

## Integration with ENGINEERING_DEFINITION_OF_DONE.md

Section 8 of the DoD document requires E2E test runs for all pipeline-affecting changes. This gate is the standardized implementation.
