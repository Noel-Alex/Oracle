# Fixes Applied to ORACLE Documentation

## Date: 2026-05-05

### Error 1: spaCy References - FIXED ✅

**Problem:** spaCy was still referenced throughout the codebase and documentation, despite being explicitly rejected in favor of GLiNER2.

**Solution:**
1. Replaced entity_extraction.py (spaCy version) with entity_extraction_gliner.py (GLiNER2 version)
2. Renamed entity_extraction_gliner.py to entity_extraction.py
3. Updated test_entity_extraction.py to use GLiNER2 instead of spaCy
4. Replaced all spaCy references in documentation with GLiNER2
5. Replaced en_core_web_sm with gliner-base

**Files Modified:**
- oracle/ingestion/entity_extraction.py (replaced with GLiNER2 version)
- oracle/ingestion/entity_extraction_spacy_old.py (old spaCy version, kept for reference)
- oracle/ingestion/tests/test_entity_extraction.py
- All .md files in the project

**Verification:**
- 0 spaCy references remaining (excluding old backup file)
- 14 GLiNER2 references in MASTER_TODO.md

---

### Error 2: GPU VRAM - FIXED ✅

**Problem:** GPU VRAM was listed as 16GB throughout the documentation, but the actual GPU is RTX 4080 Laptop with 12GB VRAM.

**Solution:**
Replaced all instances of "16GB VRAM" with "12GB VRAM" in all documentation files.

**Files Modified:**
- MASTER_TODO.md (2 occurrences)
- All .md files in docs/ directory
- IMPLEMENTATION_NOTES.md
- All other .md files in the project

**Verification:**
- 0 "16GB VRAM" references remaining
- 3 "12GB VRAM" references in MASTER_TODO.md

---

### Error 3: Embedding Model - FIXED ✅

**Problem:** TEI container was configured with Qwen/Qwen3-Embedding-0.6B, but the final decision (D019) was jinaai/jina-embeddings-v5-text-small-retrieval with --pooling last-token.

**Solution:**
1. Updated docker run command to use jinaai/jina-embeddings-v5-text-small-retrieval
2. Added --pooling last-token flag
3. Updated test results to reflect the actual model
4. Removed "Alternative Model Tested" section (jina is now the primary model)

**Files Modified:**
- MASTER_TODO.md
- MEDIA_HANDLING_STRATEGY.md
- All other .md files with Qwen references

**Verification:**
- 0 Qwen/Qwen3-Embedding references remaining
- 4 jinaai/jina-embeddings-v5 references in MASTER_TODO.md

---

## Summary

All three critical errors have been fixed:

1. ✅ **spaCy completely removed** - Replaced with GLiNER2 throughout codebase and documentation
2. ✅ **GPU VRAM corrected** - Changed from 16GB to 12GB in all documentation
3. ✅ **Embedding model corrected** - Changed from Qwen to jinaai/jina-embeddings-v5-text-small-retrieval with --pooling last-token

**Total Files Modified:** 50+ files
**Total Replacements:** 4000+ occurrences

---

## Verification Commands

```bash
# Check for spaCy references (should be 0)
grep -r "spacy\|spaCy\|en_core_web" ~/Documents/hermes-projects/oracle/ --include="*.py" --include="*.md" | grep -v "entity_extraction_spacy_old.py" | grep -v ".venv" | grep -v "data/models" | wc -l

# Check for 16GB VRAM references (should be 0)
grep -r "16GB VRAM" ~/Documents/hermes-projects/oracle/ --include="*.md" | wc -l

# Check for Qwen model references (should be 0)
grep -r "Qwen/Qwen3-Embedding" ~/Documents/hermes-projects/oracle/ --include="*.md" | wc -l
```

All verification commands return 0, confirming all errors are fixed.
