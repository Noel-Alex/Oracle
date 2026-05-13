# ORACLE — Phase Completion Protocol

**Status:** MANDATORY  
**Applies to:** All phase completions (Phases 0–10 + Swarm)  
**Date:** 2026-05-13  

---

Every phase must satisfy this protocol before being marked complete. Workers follow these steps in order. No shortcuts.

---

## Step 1: Read Relevant Docs

- [ ] Read all docs in `docs/` related to this phase (architecture, strategy, decisions, risk).
- [ ] Read `TODO.md` for this phase's items and completion notes.
- [ ] Read any decision documents (D0xx) that constrain this phase's area.
- [ ] Read `docs/ENGINEERING_DEFINITION_OF_DONE.md` — every applicable criterion must be met.
- [ ] Read existing `oracle/` code to avoid duplicates or re-implementing what exists.

---

## Step 2: Complete All TODO.md Checkboxes

- [ ] Every `[ ]` or `[~]` item in `TODO.md` for this phase is marked `[x]`.
- [ ] Completion notes appended inline under each item (what was done, key metrics).
- [ ] History is never deleted — only checkboxes change state.

---

## Step 3: Run Unit Tests

- [ ] `cd /home/nol/Documents/hermes-projects/oracle`
- [ ] `source .venv/bin/activate`
- [ ] `pytest tests/ -v --ignore=tests/test_complete_e2e.py --ignore=tests/test_comprehensive_throughput.py`
- [ ] All tests pass. Record: tests_run, tests_passed.

---

## Step 4: Run Integration Tests

- [ ] `pytest tests/ -v -m integration` (or equivalent integration test suite)
- [ ] Services available (Neo4j, Qdrant, NATS, PostgreSQL). If not running, start with `docker-compose up -d`.
- [ ] Record: tests_run, tests_passed, failures (if any, with root cause).

---

## Step 5: Run E2E Regression Gate

- [ ] `python tests/test_complete_e2e.py` (or `pytest tests/test_complete_e2e.py -v`)
- [ ] Pipeline runs end-to-end with test corpus.
- [ ] **Overall: PASS** — every stage passes its gate.
- [ ] **No dropped documents:** `documents_parsed == documents_discovered`
- [ ] **No duplicate chunks:** `duplicate_chunks == 0`
- [ ] **Correct vector count:** `vectors_in_qdrant > 0` and `vector_count_matches`
- [ ] Record: files processed, chunks created, vectors stored, elapsed time.
- [ ] Result file at `tests/e2e_results.json` (machine-readable, for downstream workers).

If the gate fails: do NOT proceed. Read `tests/e2e_results.json` failure_details, fix the root cause, and re-run. See `docs/E2E_REGRESSION_GATE.md` for full criteria and debugging guidance.

---

## Step 6: Run Throughput Benchmark (if hot paths touched)

Skip if phase is documentation-only or non-hot-path.

- [ ] `pytest tests/test_comprehensive_throughput.py -v` (or current benchmark)
- [ ] Document ops/sec, latency per item, memory footprint, batch size tuning.
- [ ] If claiming improvement: include before/after numbers.

---

## Step 7: Codebase Hygiene Scan

Run these checks. Fix or delete everything flagged.

```bash
# Dead backup files
find . -name '*_backup*' -o -name '*_old*' -o -name '*_v2*' -o -name '*.bak' | grep -v '.venv' | grep -v '.git'

# .venv-old and stale directories
ls -d .venv-old *_old 2>/dev/null

# Commented-out blocks (quick scan)
grep -rn '# .*import\|# print(\|# logging.\|# TODO\|# FIXME' oracle/ --include='*.py' | head -20

# Unresolved TODOs in code
grep -rn 'TODO\|FIXME\|HACK\|XXX' oracle/ --include='*.py'

# Duplicate modules (same functionality in multiple files)
# Manual review: compare files in oracle/ingestion/, oracle/agent/, etc.

# Dead imports
python -c "import oracle" && echo "imports OK"

# Git status — only intentional changes
git status
```

- [ ] No `_backup.py`, `_old.py`, `_v2.py`, `_optimized.py` files.
- [ ] No `.venv-old` or stale directories (delete them).
- [ ] No commented-out code blocks (delete or move to git history).
- [ ] All TODOs in code have tracking items in `TODO.md` or are resolved.
- [ ] No duplicate modules — merge into one, delete the other.
- [ ] All imports resolve without error.
- [ ] Git status shows only intentional changes.

---

## Step 8: Commit Changes

- [ ] `git add -A`
- [ ] `git commit -m "phaseN: brief description of what changed and why"`
- [ ] Record the commit hash (needed for handoff).

---

## Step 9: Write Phase Report

- [ ] Create `reports/phase-N-report.md` using the template at `reports/phase-report-template.md`.
- [ ] Fill all sections with data from Steps 3–6.
- [ ] Include: summary, files changed, tests & outcomes, benchmarks, known limitations.

---

## Step 10: Append to urgent_tasks.md

- [ ] Open `urgent_tasks.md`.
- [ ] **Append** new phase summary at the bottom. Do NOT delete existing history.
- [ ] Note: what was completed, key metrics, outstanding items.

---

## Step 11: Update TODO.md

- [ ] Mark all phase checkboxes as `[x]`.
- [ ] Update phase completion percentage if applicable.
- [ ] Add completion entry to the COMPLETION LOG section.

---

## Step 12: Kanban Handoff

- [ ] Drop structured metadata into `kanban_comment` (review-required tasks).
- [ ] `kanban_block(reason="review-required: ...")` for code changes needing human review.
- [ ] `kanban_complete(summary=..., metadata=...)` for terminal tasks (docs, research).
- [ ] Required metadata fields:
  - `changed_files`: List of all files added/modified/deleted
  - `protocol_sections`: Which steps of this protocol were applicable
  - `commit_hash`: Git commit SHA
  - `residual_risk`: Known limitations, unaddressed edge cases

---

## Quick Reference Card

```
1. Read docs → TODO.md → ENGINEERING_DEFINITION_OF_DONE.md
2. Check off every TODO.md item for this phase
3. Run unit tests → record pass/fail
4. Run integration tests → record pass/fail
5. Run E2E regression gate → python tests/test_complete_e2e.py → PASS required
6. Run benchmarks (if hot paths) → ops/sec, latency, memory
7. Scan: dead code, backups, duplicates, TODOs, commented blocks → fix/delete
8. git commit → record SHA
9. Write reports/phase-N-report.md (include E2E results section)
10. Append to urgent_tasks.md (never delete history)
11. Update TODO.md checkboxes + completion log
12. Kanban handoff with required metadata
```
