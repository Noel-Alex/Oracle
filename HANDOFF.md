# ORACLE Research Agent - Handoff Document

## Current Status: CRITICAL DATA LOSS ISSUE

### Problem Summary
The ORACLE research agent is experiencing a **76% data loss** during the embedding generation and Qdrant storage phase. Only 702 out of 2,948 vectors are being stored in Qdrant, despite all batch writes reporting success.

### Investigation Timeline

#### Initial Discovery
- Date: May 13, 2026
- Issue: Test results showing only 702/2948 vectors stored in Qdrant
- Impact: 76% data loss in the knowledge base

#### Investigation Steps Completed

1. **Dimension Mismatch Investigation** ✅
   - Verified Qdrant collection configured with 256 dimensions
   - Verified embedding generation configured for 256 dimensions
   - Verified test results show embeddings are 256 dimensions
   - **Result**: No dimension mismatch found

2. **Batch Upsert Implementation Review** ✅
   - Reviewed `vector_store.py` batch upsert implementation
   - Confirmed `DEFAULT_BATCH_SIZE = 100` in vector_store.py
   - Confirmed embedding generation uses batch size of 32
   - **Result**: Batch upsert implementation appears correct

3. **Qdrant Logs Analysis** ✅
   - Checked Qdrant logs for errors or warnings
   - All PUT requests returning 200 OK
   - Found 93 PUT requests in logs
   - **Result**: No errors in Qdrant logs

4. **Batch Write Success Verification** ✅
   - Analyzed test output for batch write success logs
   - All 93 batch writes showing success
   - Last batch write has 4 vectors (expected for final batch)
   - **Result**: All batch writes reporting success

5. **Configuration Verification** ✅
   - Verified embedding model: `jinaai/jina-embeddings-v5-text-small-retrieval`
   - Verified embedding dimension: 256
   - Verified batch size: 32
   - **Result**: Configuration appears correct

### Key Findings

#### What We Know ✅
1. All batch writes are reporting success (93 batches, 2948 total vectors)
2. No dimension mismatch between collection and embeddings
3. No errors in Qdrant logs
4. Batch upsert implementation appears correct
5. Configuration is consistent across all components

#### What We Don't Know ❌
1. Why only 702 vectors are actually stored in Qdrant
2. Where the 2,246 missing vectors are going
3. Whether this is a Qdrant issue, application issue, or test issue
4. Whether the data is being written but not persisted
5. Whether there's a timing issue or race condition

### Current Hypotheses

#### Hypothesis 1: Qdrant Persistence Issue
- **Description**: Vectors are being written but not persisted to disk
- **Evidence**: All writes report success, but count is wrong
- **Next Steps**: Check Qdrant disk usage, verify persistence settings

#### Hypothesis 2: Collection Recreation Issue
- **Description**: Collection is being recreated during test, losing data
- **Evidence**: Test shows collection deletion and recreation
- **Next Steps**: Verify collection recreation logic, check for race conditions

#### Hypothesis 3: Batch Write Race Condition
- **Description**: Multiple workers writing to same collection causing conflicts
- **Evidence**: Using 4 workers for embedding generation
- **Next Steps**: Check for concurrent write issues, verify worker coordination

#### Hypothesis 4: Qdrant Memory/Disk Limit
- **Description**: Qdrant hitting memory or disk limits, silently dropping data
- **Evidence**: 76% data loss is consistent
- **Next Steps**: Check Qdrant resource usage, verify limits

#### Hypothesis 5: Test Measurement Issue
- **Description**: Test is measuring wrong collection or at wrong time
- **Evidence**: All writes report success
- **Next Steps**: Verify test measurement logic, add more detailed logging

### Files and Components Involved

#### Core Files
- `oracle/vector_store.py` - Vector storage and Qdrant interaction
- `oracle/embedding.py` - Embedding generation and batch processing
- `tests/test_complete_e2e.py` - End-to-end test
- `oracle/config/defaults.yaml` - Configuration settings

#### Docker Services
- `oracle-qdrant` - Qdrant vector database
- `oracle-tei` - Text Embeddings Inference service
- `oracle-gliner` - GLiNER entity extraction service

### Environment Details

#### Hardware
- GPU: RTX 4080
- CUDA: 13.0
- Python: 3.12.13

#### Services Running
- Qdrant: localhost:16333
- TEI: localhost:7997
- GLiNER: localhost:8001

#### Configuration
- Embedding Model: `jinaai/jina-embeddings-v5-text-small-retrieval`
- Embedding Dimension: 256
- Batch Size: 32
- Max Workers: 4

### Next Steps for Investigation

#### Priority 1: Verify Qdrant Persistence
1. Check Qdrant disk usage and storage location
2. Verify Qdrant persistence settings in docker-compose
3. Test if data persists after container restart
4. Check Qdrant memory usage during ingestion

#### Priority 2: Add Detailed Logging
1. Add logging before and after each Qdrant write
2. Log the exact number of vectors being written in each batch
3. Add logging to verify collection state after each write
4. Add logging to track total vectors in collection over time

#### Priority 3: Test with Single Worker
1. Run test with max_workers=1 to eliminate race conditions
2. Compare results with multi-worker test
3. Verify if issue is related to concurrent writes

#### Priority 4: Verify Collection Recreation Logic
1. Check if collection is being recreated during test
2. Verify timing of collection deletion vs. data write
3. Add logging to track collection lifecycle

#### Priority 5: Test with Smaller Dataset
1. Create test with smaller dataset (e.g., 100 vectors)
2. Verify if issue occurs with smaller datasets
3. Check if issue is scale-related

#### Priority 6: Check Qdrant Configuration
1. Review Qdrant configuration in docker-compose
2. Check for any limits or constraints
3. Verify Qdrant version and compatibility

### Test Commands

#### Run Full E2E Test
```bash
cd /home/nol/Documents/hermes-projects/oracle
python tests/test_complete_e2e.py
```

#### Check Qdrant Collection Info
```bash
curl http://localhost:16333/collections/oracle_embeddings
```

#### Check Qdrant Logs
```bash
docker logs oracle-qdrant --tail 100
```

#### Check Qdrant Disk Usage
```bash
docker exec oracle-qdrant du -sh /qdrant/storage
```

#### Restart Qdrant
```bash
docker restart oracle-qdrant
```

### Expected Behavior

#### What Should Happen
1. 2,948 chunks are generated from test corpus
2. 2,948 embeddings are generated (256 dimensions each)
3. 2,948 vectors are stored in Qdrant
4. Test verifies all 2,948 vectors are present
5. Test passes with 100% data retention

#### What's Actually Happening
1. 2,948 chunks are generated ✅
2. 2,948 embeddings are generated ✅
3. 93 batch writes report success ✅
4. Only 702 vectors are stored in Qdrant ❌
5. Test fails with 76% data loss ❌

### Contact Information

#### Project Context
- Project: ORACLE Research Agent
- Purpose: Build a research agent with 300GB corpus
- User Preference: Values thorough testing, direct issue assessment
- Tech Stack: Python, Qdrant, GLiNER, TEI, Docker

#### Key Requirements
- GLiNER should be on GPU ✅ (Currently running on GPU)
- Optimize for quality and throughput
- Well-maintained and written codebase
- Commit changes with proper .gitignore

### Additional Notes

#### Recent Changes
- Updated embedding model to `jinaai/jina-embeddings-v5-text-small-retrieval`
- Updated embedding dimension to 256
- Fixed dimension mismatch between collection and embeddings
- Verified GLiNER running on GPU

#### Known Issues
- 76% data loss in Qdrant storage (CRITICAL)
- All batch writes report success despite data loss
- No errors in logs to indicate problem

#### Workarounds
- None currently available
- Issue blocks full system functionality

### Success Criteria

#### Resolution Requirements
1. All 2,948 vectors are stored in Qdrant
2. Test passes with 100% data retention
3. No data loss during embedding generation and storage
4. System can handle full 300GB corpus without data loss

#### Verification Steps
1. Run full E2E test
2. Verify all vectors stored in Qdrant
3. Test with larger datasets
4. Verify persistence after container restart
5. Load test with concurrent operations

---

## Handoff Checklist

### For the Next Developer
- [ ] Read through this entire document
- [ ] Understand the current issue and investigation status
- [ ] Review the files and components involved
- [ ] Run the test commands to reproduce the issue
- [ ] Start with Priority 1 investigation steps
- [ ] Document any new findings
- [ ] Update this document as progress is made

### Before Starting Work
- [ ] Ensure all services are running (Qdrant, TEI, GLiNER)
- [ ] Verify GPU is available for GLiNER
- [ ] Check current git branch and status
- [ ] Review recent commits for context
- [ ] Set up logging for detailed investigation

### During Investigation
- [ ] Document all findings in this document
- [ ] Update hypotheses as new evidence emerges
- [ ] Add logging to track down the issue
- [ ] Test each hypothesis systematically
- [ ] Communicate any blockers or issues

### After Resolution
- [ ] Verify all 2,948 vectors are stored
- [ ] Run full E2E test suite
- [ ] Test with larger datasets
- [ ] Update documentation
- [ ] Commit changes with proper message
- [ ] Update this document with resolution details

---

**Last Updated**: May 13, 2026
**Status**: CRITICAL - 76% data loss issue under investigation
**Next Priority**: Verify Qdrant persistence and add detailed logging