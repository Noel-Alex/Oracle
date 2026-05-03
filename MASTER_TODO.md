# ORACLE Master TODO - Code Implementation

**Version:** 3.0
**Date:** 2026-05-04
**Status:** Active
**Based On:** Implementation Roadmap v1.0 + Current Codebase Status

---

## Current Status Summary

### Completed Components ✅
- GPU Mutex (production-grade, comprehensive tests)
- Configuration System (production-grade)
- File Discovery Worker V2 (22 tests, 100% pass, 83% coverage)
- Document Parser V2 (35 tests, 100% pass, 70% coverage)
- Semantic Chunking Worker (37 tests, 100% pass, 88% coverage)
- Embedding Worker (26 tests, 100% pass, 84% coverage)
- Entity Extraction Worker (28 tests, 100% pass, 82% coverage)
- Vector Store Worker (27 tests, 100% pass, 79% coverage)
- Ingestion Coordinator (18 tests, 100% pass, 90% coverage)

**Total Tests:** 214 tests, 100% pass rate, 78% overall coverage

### In Progress Components 🔄
- Phase 1: Ingestion Pipeline (implementation complete, needs E2E testing)
- Phase 1: Coverage gap analysis and improvement
- Phase 1: Output quality validation

### Not Started Components ⏳
- Phase 2: Knowledge Graph Layer
- Phase 3: Research Agent Core
- Phase 4: TUI Interface
- Phase 5: Visualization Engine
- Phase 6: Report Generation
- Phase 7: Testing & Validation
- Phase 8: Documentation

---

## CRITICAL: Phase 1 Completion Tasks (DO BEFORE PHASE 2)

### 1. Real End-to-End Ingestion Test
- [ ] Download test corpus files to test_corpus/ folder:
  - [ ] Plain PDF documents (various sizes: 1-page, 10-page, 100-page)
  - [ ] Scanned PDF documents (OCR required)
  - [ ] Image files (PNG, JPG with text)
  - [ ] Short audio files (MP3, WAV - for future audio processing)
  - [ ] Short video files (MP4 - for future video processing)
  - [ ] Plain text files (.txt, .md)
  - [ ] DOCX files
  - [ ] Mixed content documents
- [ ] Set up all services via docker-compose:
  - [ ] Create docker-compose.yml with all services
  - [ ] Qdrant (real instance, not mock)
  - [ ] Neo4j (real instance, not mock)
  - [ ] infinity-emb or sentence-transformers (real instance, not mock)
  - [ ] GLiNER2 (real instance, not mock)
  - [ ] SQLite ledger (real database)
  - [ ] Test all services start correctly
  - [ ] Test all services are accessible
- [ ] Run full 6-stage pipeline on test corpus against real services
- [ ] Verify every file appears as "complete" in SQLite ledger
- [ ] Verify every file's chunks appear in Qdrant with correct vector dimensions
- [ ] Verify every file's entities appear in Neo4j with correct types and relationships
- [ ] Test deduplication: run pipeline again on same files, verify they're skipped
- [ ] Validate entity/chunk counts are plausible for each file type
  - [ ] 10-page PDF should produce reasonable chunk count (not 2 or 500)
  - [ ] Entity counts should be proportional to document length
- [ ] Document all results in E2E_TEST_RESULTS.md
- [ ] Create performance benchmarks document with real measurements

### 2. Coverage Gap Analysis and Improvement
- [ ] Run pytest --cov --cov-report=term-missing
- [ ] Identify all uncovered lines in critical paths
- [ ] Add tests for except blocks and error handling paths:
  - [ ] Test timeout handling under real load
  - [ ] Test retry exhaustion paths
  - [ ] Test partial write failures (embedding succeeds but vector store write fails)
  - [ ] Test SQLite ledger's crash-recovery logic
- [ ] Add tests for crash-recovery path:
  - [ ] Simulate mid-pipeline crash (kill process after stage 3)
  - [ ] Restart pipeline
  - [ ] Verify ledger correctly resumes from stage 4
  - [ ] Verify no re-processing of completed stages
  - [ ] Verify no loss of partial work
- [ ] Add tests for partial failure paths:
  - [ ] Simulate embedding succeeds for 90% of chunks, then infinity-emb goes down
  - [ ] Verify ledger correctly marks file as incomplete
  - [ ] Verify restart correctly retries only failed chunks
  - [ ] Verify no duplicate chunks in Qdrant
- [ ] Target: at least one test for each critical error path
- [ ] Target: 80%+ overall coverage (currently 78%)
- [ ] Update coverage report

### 3. Output Quality Validation
- [ ] Take 10 chunks from known document, verify text coherence:
  - [ ] No truncated sentences at chunk boundaries
  - [ ] No garbled OCR output
  - [ ] No missing section headers
  - [ ] Chunks maintain context and readability
- [ ] Take 20 GLiNER2 entities from known document, manually verify against source:
  - [ ] Calculate precision (correct entities / total extracted)
  - [ ] Identify missed entity types
  - [ ] Document baseline metrics
  - [ ] Compare against expected entity types
- [ ] Run 5 vector search queries against Qdrant collection:
  - [ ] Verify top-3 results are semantically relevant
  - [ ] Document retrieval quality baseline
  - [ ] Test with various query types (specific, general, multi-term)
- [ ] Create quality validation report

### 4. Batch Size Optimization
- [ ] Test embedding worker with different batch sizes:
  - [ ] Batch size 32
  - [ ] Batch size 64
  - [ ] Batch size 128
  - [ ] Batch size 256
- [ ] Measure chunks/second for each batch size
- [ ] Monitor VRAM usage for each batch size
- [ ] Identify optimal batch size for 12GB VRAM
- [ ] Document optimal batch size in config
- [ ] Update performance benchmarks document

### 5. Performance Benchmarks Update
- [ ] Replace all estimated numbers with measured numbers:
  - [ ] Actual parsing throughput for each document type
  - [ ] Actual embedding throughput (chunks/sec)
  - [ ] Actual GLiNER2 extraction throughput (chunks/sec)
  - [ ] Actual vector store write throughput
  - [ ] Projected total ingestion time for 300GB based on real measurements
- [ ] Update performance benchmarks document
- [ ] Create performance comparison chart

### 6. Docker Compose Setup
- [ ] Create docker-compose.yml with:
  - [ ] ORACLE service
  - [ ] Qdrant service
  - [ ] Neo4j service with GDS plugin
  - [ ] infinity-emb or sentence-transformers service
  - [ ] GLiNER2 service
  - [ ] Prometheus service
  - [ ] Grafana service
  - [ ] AlertManager service
- [ ] Configure networks
- [ ] Configure volumes for persistence
- [ ] Configure environment variables
- [ ] Test docker-compose up
- [ ] Test service communication
- [ ] Test data persistence across restarts

### 7. Monitoring Stack Setup
- [ ] Configure Prometheus:
  - [ ] Set up metrics collection
  - [ ] Configure scrape targets
  - [ ] Set up retention policies
- [ ] Configure Grafana:
  - [ ] Set up dashboards
  - [ ] Create panels for key metrics
  - [ ] Configure alerts
- [ ] Configure AlertManager:
  - [ ] Set up notification channels
  - [ ] Configure alert rules
  - [ ] Test alert delivery
- [ ] Test end-to-end metrics flow

---

## Phase 2: Knowledge Graph Layer

### Week 4, Day 1-2: Neo4j Schema
- [ ] Define node types:
  - [ ] Entity (PERSON, ORGANIZATION, LOCATION, etc.)
  - [ ] Chunk (text segments)
  - [ ] Document (source documents)
  - [ ] Claim (assertions with provenance)
  - [ ] Inference (reasoning steps)
- [ ] Define relationship types:
  - [ ] MENTIONED_IN (entity in chunk)
  - [ ] PART_OF (chunk in document)
  - [ ] RELATES (entity-entity relationships)
  - [ ] SUPPORTED_BY (claim-evidence)
  - [ ] CONTRADICTS (claim-claim)
- [ ] Implement constraints:
  - [ ] Unique constraints on IDs
  - [ ] Existence constraints on required properties
- [ ] Implement indexes:
  - [ ] Index on frequently queried properties
  - [ ] Full-text search indexes
- [ ] Test schema with sample data
- [ ] Verify query performance

### Week 4, Day 3-4: Named Graph Management
- [ ] Implement graph manager (oracle/knowledge_graph/graph_manager.py)
- [ ] Implement graph type definitions:
  - [ ] temporal (time-based graphs)
  - [ ] associate_network (entity relationships)
  - [ ] topic_graph (concept relationships)
- [ ] Implement graph creation API
- [ ] Implement graph deletion API
- [ ] Implement graph metadata storage
- [ ] Test with sample graphs
- [ ] Verify graph isolation

### Week 5, Day 1-2: GDS Algorithm Integration
- [ ] Implement PageRank algorithm integration
- [ ] Implement Louvain community detection
- [ ] Implement algorithm result storage:
  - [ ] Store PageRank scores on nodes
  - [ ] Store community assignments on nodes
- [ ] Implement algorithm scheduling
- [ ] Test with sample graphs
- [ ] Verify algorithm correctness

### Week 5, Day 3-4: Provenance Graph
- [ ] Define provenance schema:
  - [ ] Claim node type
  - [ ] Inference node type
  - [ ] Source node type
- [ ] Implement claim creation
- [ ] Implement inference tracking
- [ ] Implement contradiction detection
- [ ] Test with sample investigation
- [ ] Verify provenance queries

### Week 5, Day 5-7: Graph Query Optimization
- [ ] Implement query templates
- [ ] Implement query caching
- [ ] Implement query result streaming
- [ ] Optimize slow queries
- [ ] Test query performance
- [ ] Verify query efficiency

---

## Phase 3: Research Agent Core

### Week 6, Day 1-2: LangGraph Orchestrator
- [ ] Define investigation state schema
- [ ] Implement LangGraph state machine
- [ ] Implement node definitions:
  - [ ] initialize
  - [ ] plan_hypotheses
  - [ ] gather_evidence
  - [ ] analyze_evidence
  - [ ] synthesize_findings
  - [ ] generate_report
- [ ] Implement edge definitions
- [ ] Implement conditional routing
- [ ] Test state machine execution

### Week 6, Day 3-4: SQLite Checkpointing
- [ ] Implement AsyncSqliteSaver
- [ ] Implement checkpoint persistence
- [ ] Implement checkpoint loading
- [ ] Implement checkpoint cleanup
- [ ] Test pause/resume functionality
- [ ] Verify checkpoint integrity

### Week 7, Day 1-2: Specialist Sub-Agents
- [ ] Implement SourceCritic agent
- [ ] Implement Historian agent
- [ ] Implement Statistician agent
- [ ] Implement DevilsAdvocate agent
- [ ] Implement PatternDetector agent
- [ ] Implement ReportWriter agent
- [ ] Test each agent independently
- [ ] Verify agent outputs

### Week 7, Day 3-4: Model Router
- [ ] Implement model selection logic
- [ ] Implement API provider routing
- [ ] Implement fallback logic
- [ ] Implement GPU mutex integration
- [ ] Test model routing
- [ ] Verify all models accessible

### Week 8, Day 1-2: Investigation Journal
- [ ] Implement journal manager
- [ ] Implement journal entry types
- [ ] Implement journal summary generation
- [ ] Implement journal persistence
- [ ] Test journal functionality
- [ ] Verify journal compression

### Week 8, Day 3-5: Agent Integration
- [ ] Integrate all components
- [ ] Implement agent communication
- [ ] Implement error handling
- [ ] Implement logging
- [ ] Test end-to-end investigation
- [ ] Verify agent coordination

---

## Phase 4: TUI Interface

### Week 9, Day 1-2: TUI Framework
- [ ] Set up Textual application
- [ ] Implement main layout
- [ ] Implement panel structure
- [ ] Implement CSS styling
- [ ] Test TUI rendering

### Week 9, Day 3-4: TUI Components
- [ ] Implement investigation status panel
- [ ] Implement agent log panel
- [ ] Implement corpus stats panel
- [ ] Implement command input
- [ ] Implement command parsing
- [ ] Test all components

### Week 9, Day 5-7: TUI Integration
- [ ] Integrate with research agent
- [ ] Implement real-time updates
- [ ] Implement keyboard shortcuts
- [ ] Implement help system
- [ ] Test TUI functionality
- [ ] Verify user experience

---

## Phase 5: Visualization Engine

### Week 10, Day 1-2: Visualization Server
- [ ] Set up FastAPI server
- [ ] Implement Neo4j export endpoints
- [ ] Implement graph data streaming
- [ ] Implement WebSocket support
- [ ] Test server functionality

### Week 10, Day 3-4: Frontend Implementation
- [ ] Implement 3d-force-graph setup
- [ ] Implement knowledge graph view
- [ ] Implement reasoning graph view
- [ ] Implement node styling
- [ ] Implement edge styling
- [ ] Test visualization

### Week 10, Day 5-7: Aesthetic Enhancement
- [ ] Implement cyberpunk color scheme
- [ ] Implement bloom effects
- [ ] Implement particle flow
- [ ] Implement PageRank-based sizing
- [ ] Implement community-based coloring
- [ ] Test aesthetics

---

## Phase 6: Report Generation

### Week 11, Day 1-2: Report Compiler
- [ ] Implement report data gathering
- [ ] Implement report structure
- [ ] Implement section generation
- [ ] Implement citation linking
- [ ] Test report generation

### Week 11, Day 3-4: Report Templates
- [ ] Create report template
- [ ] Implement Jinja2 rendering
- [ ] Implement dynamic sections
- [ ] Implement styling
- [ ] Test template rendering

### Week 11, Day 5-7: Report Export
- [ ] Implement markdown export
- [ ] Implement PDF export (via Obsidian)
- [ ] Implement report validation
- [ ] Implement report preview
- [ ] Test export functionality

---

## Phase 7: Testing & Validation

### Week 12, Day 1-3: Unit Tests
- [ ] Write unit tests for knowledge graph
- [ ] Write unit tests for research agent
- [ ] Write unit tests for TUI
- [ ] Write unit tests for visualization
- [ ] Write unit tests for report generation
- [ ] Verify all tests pass
- [ ] Verify coverage > 80%

### Week 12, Day 4-5: Integration Tests
- [ ] Write integration tests for pipeline
- [ ] Write integration tests for agent
- [ ] Write integration tests for databases
- [ ] Write integration tests for APIs
- [ ] Test all integrations
- [ ] Verify no integration issues

### Week 13, Day 1-2: End-to-End Tests
- [ ] Write end-to-end test for investigation
- [ ] Write end-to-end test for ingestion
- [ ] Write end-to-end test for visualization
- [ ] Write end-to-end test for reporting
- [ ] Test all workflows
- [ ] Verify all workflows work

### Week 13, Day 3-4: Performance Benchmarks
- [ ] Benchmark ingestion throughput
- [ ] Benchmark embedding speed
- [ ] Benchmark extraction speed
- [ ] Benchmark query performance
- [ ] Compare to baseline
- [ ] Verify performance requirements met

### Week 13, Day 5-7: Validation
- [ ] Validate all components
- [ ] Validate configuration
- [ ] Validate documentation
- [ ] Validate user experience
- [ ] Sign off on implementation

---

## Phase 8: Documentation

### Week 14, Day 1-2: Documentation Updates
- [ ] Update architecture documentation
- [ ] Update configuration documentation
- [ ] Update API documentation
- [ ] Update decision log
- [ ] Update all references
- [ ] Verify all documentation consistent

### Week 14, Day 3-4: User Guide
- [ ] Create installation guide
- [ ] Create quick start guide
- [ ] Create user manual
- [ ] Create FAQ
- [ ] Create examples
- [ ] Verify all guides complete

### Week 14, Day 5-7: Developer Guide
- [ ] Create developer setup guide
- [ ] Create contribution guide
- [ ] Create API reference
- [ ] Create architecture guide
- [ ] Create testing guide
- [ ] Verify all guides complete

---

## Testing Reminders

**CRITICAL:** Testing is not optional. Test thoroughly at each step.

- Test every component independently
- Test all component interactions
- Test error handling paths
- Test edge cases
- Test performance
- Test with real data
- Test with real services
- Test crash recovery
- Test partial failures
- Test deduplication
- Test data integrity
- Test user experience

**It will be hell to debug later if you skip testing now.**

---

## Git Workflow

- Commit regularly with meaningful messages
- Use .gitignore properly
- Never commit secrets
- Never commit test data
- Never commit large files
- Review code before committing
- Test before committing
- Document changes in commit messages

---

## Next Steps

**IMMEDIATE PRIORITY (This Week):**
1. Complete Phase 1 E2E testing
2. Improve coverage to 80%+
3. Validate output quality
4. Optimize batch sizes
5. Set up Docker Compose
6. Set up monitoring stack

**SHORT-TERM PRIORITY (Next 2 Weeks):**
1. Complete Phase 1 and sign off
2. Start Phase 2: Knowledge Graph Layer
3. Implement Neo4j schema
4. Implement named graph management

**MEDIUM-TERM PRIORITY (Next 1-2 Months):**
1. Complete Phase 2: Knowledge Graph Layer
2. Start Phase 3: Research Agent Core
3. Implement LangGraph orchestrator
4. Implement specialist agents

---

**Last Updated:** 2026-05-04
**Next Review:** 2026-05-11
**Current Phase:** Phase 1 Completion (CRITICAL - DO BEFORE PHASE 2)
