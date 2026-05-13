# ORACLE Master TODO

> **⚠️ SUPERSEDED** — This v1-first task list has been superseded by D019 (swarm-first architecture). See `docs/DECISION_D019_SWARM_FIRST.md` for the active swarm-first implementation tasks. Retained as migration context.
>
> **ALL WORKERS:** Before starting any task, read `docs/ENGINEERING_DEFINITION_OF_DONE.md`. All completions MUST satisfy its criteria.

**Version:** 1.0  
**Date:** 2026-05-03  
**Status:** Superseded by D019 (2026-05-13)  
**Based On:** Replaced by decision D019 (superseded)

---

## Phase 0: Infrastructure Setup

### Week 1, Day 1-2: Service Installation
- [ ] Install Docker and Docker Compose
- [ ] Install Neo4j with GDS plugin
- [ ] Install Qdrant
- [ ] Install Python 3.12+ (already done)
- [ ] Install uv package manager (already done)
- [ ] Verify CUDA installation

**Testing:** Verify all services are running and healthy with `docker ps` and `nvidia-smi`

### Week 1, Day 3-4: Model Stack Setup
- [ ] Install GLiNER2 (CPU-first)
- [ ] Install infinity-emb with jina-embeddings-v5-text-small
- [ ] Configure API keys (Groq, Gemini, OpenRouter)
- [ ] Test all models in isolation
- [ ] Benchmark model performance

**Testing:** Thoroughly test each model independently before integration. Verify GLiNER2 extracts entities correctly, infinity-emb generates 1024-dim embeddings, and all API providers respond correctly.

### Week 1, Day 5: GPU Mutex Implementation
- [ ] Implement asyncio.Lock GPU mutex (already done - see oracle/gpu_mutex.py)
- [ ] Implement priority queue for GPU access (already done)
- [ ] Configure priority levels (INGESTION_EMBEDDING > INVESTIGATION_REASONING > VISUALIZATION) (already done)
- [ ] Test GPU mutex with concurrent access (already done - see oracle/tests/test_gpu_mutex.py)
- [ ] Verify VRAM usage stays within limits

**Testing:** Run comprehensive concurrent access tests. Verify GPU mutex prevents concurrent access, priority queue respects priority levels, VRAM usage never exceeds 16GB, and no CUDA out of memory errors occur.

### Week 1, Day 6-7: Project Structure
- [ ] Create project directory structure (already done)
- [ ] Initialize uv project (already done)
- [ ] Create configuration files (defaults.yaml, dev.yaml, staging.yaml, production.yaml) (already done)
- [ ] Set up configuration management system (already done - see oracle/config.py)
- [ ] Create initial documentation (already done)

**Testing:** Verify project structure matches specification, `uv sync` installs all dependencies, configuration system works correctly, and documentation is complete.

---

## Phase 1: Ingestion Pipeline

### Week 2, Day 1-3: Document Parsing
- [ ] Implement Docling wrapper (already done - see oracle/ingestion/parser.py)
- [ ] Implement LiteParse fallback (already done)
- [ ] Implement async parser pool (already done - see AsyncParserPool)
- [ ] Implement file discovery worker
- [ ] Test with various file types (PDF, DOCX, images, video, audio)

**Testing:** Thoroughly test with a diverse corpus. Verify Docling parses all supported file types, LiteParse fallback works for simple PDFs, parser pool handles 4+ concurrent files, and file discovery walks corpus directory correctly.

### Week 2, Day 4-5: Semantic Chunking
- [ ] Implement semantic chunker
- [ ] Implement header-based splitting
- [ ] Implement paragraph-based splitting
- [ ] Implement sentence-based splitting
- [ ] Test chunk quality and size

**Testing:** Verify chunks respect document structure, chunks are ~512 tokens with 64-token overlap, chunks carry full lineage (source, section, page), and no chunks exceed token limit.

### Week 3, Day 1-2: Embedding Generation
- [ ] Implement infinity-emb client
- [ ] Implement async batching
- [ ] Implement GPU mutex integration
- [ ] Implement Qdrant writer
- [ ] Test embedding throughput

**Testing:** Verify infinity-emb generates 1024-dim embeddings, batching achieves 10-50x throughput improvement, GPU mutex prevents VRAM exhaustion, and Qdrant writes succeed with metadata.

### Week 3, Day 3-4: Entity Extraction
- [ ] Implement GLiNER2 wrapper
- [ ] Implement entity type definitions
- [ ] Implement relationship type definitions
- [ ] Implement Neo4j writer
- [ ] Test extraction quality

**Testing:** Verify GLiNER2 extracts entities correctly, entities are typed (PERSON, ORGANIZATION, etc.), relationships are typed (KNOWS, EMPLOYED_BY, etc.), and Neo4j writes succeed with proper schema.

### Week 3, Day 5-7: Pipeline Integration
- [ ] Implement main pipeline orchestrator
- [ ] Implement SQLite ingestion ledger
- [ ] Implement fault tolerance and retry logic
- [ ] Implement progress tracking
- [ ] Test end-to-end with smoke test corpus

**Testing:** Run comprehensive end-to-end tests. Verify pipeline processes files end-to-end, SQLite ledger tracks all files, fault tolerance handles failures gracefully, progress tracking shows real-time status, and smoke test corpus processes successfully.

---

## Phase 2: Knowledge Graph Layer

### Week 4, Day 1-2: Neo4j Schema
- [ ] Define node types (Entity, Chunk, Document, Claim, Inference)
- [ ] Define relationship types (MENTIONED_IN, RELATES, SUPPORTED_BY, etc.)
- [ ] Implement constraints and indexes
- [ ] Implement full-text search indexes
- [ ] Test schema with sample data

**Testing:** Verify all node types defined with constraints, all relationship types defined, indexes improve query performance, and full-text search works correctly.

### Week 4, Day 3-4: Named Graph Management
- [ ] Implement graph manager
- [ ] Implement graph type definitions (temporal, associate_network, etc.)
- [ ] Implement graph creation API
- [ ] Implement graph deletion API
- [ ] Test with sample graphs

**Testing:** Verify named graphs created successfully, graph types match specification, graph metadata persisted to Neo4j, and graph deletion works correctly.

### Week 5, Day 1-2: GDS Algorithm Integration
- [ ] Implement PageRank algorithm
- [ ] Implement Louvain community detection
- [ ] Implement algorithm result storage
- [ ] Implement algorithm scheduling
- [ ] Test with sample graphs

**Testing:** Verify PageRank runs successfully on named graphs, Louvain detects communities correctly, results stored on nodes (pagerank, community), and algorithm scheduling works correctly.

### Week 5, Day 3-4: Provenance Graph
- [ ] Define provenance schema (Claim, Inference, Source)
- [ ] Implement claim creation
- [ ] Implement inference tracking
- [ ] Implement contradiction detection
- [ ] Test with sample investigation

**Testing:** Verify claims created with proper provenance, inferences tracked with source links, contradictions detected automatically, and provenance queries work correctly.

### Week 5, Day 5-7: Graph Query Optimization
- [ ] Implement query caching
- [ ] Implement query optimization hints
- [ ] Implement query profiling
- [ ] Test with complex queries

**Testing:** Verify query caching improves performance, optimization hints reduce query time, profiling identifies bottlenecks, and complex queries complete within acceptable time.

---

## Phase 3: Research Agent Core

### Week 6, Day 1-3: Agent Architecture
- [ ] Implement agent state machine
- [ ] Implement tool registry
- [ ] Implement context manager
- [ ] Implement memory system
- [ ] Test agent lifecycle

**Testing:** Verify agent transitions between states correctly, tools registered and invoked properly, context managed across turns, memory persists correctly, and agent lifecycle works end-to-end.

### Week 6, Day 4-5: Tool Implementation
- [ ] Implement graph query tool
- [ ] Implement vector search tool
- [ ] Implement entity extraction tool
- [ ] Implement reasoning tool
- [ ] Test tool integration

**Testing:** Verify each tool works independently, tools can be chained together, tool results are properly formatted, and error handling works correctly.

### Week 7, Day 1-2: Multi-Model Orchestration
- [ ] Implement model router
- [ ] Implement fallback logic
- [ ] Implement cost optimization
- [ ] Test with multiple models

**Testing:** Verify model router selects appropriate model, fallback logic handles failures, cost optimization reduces spend, and multiple models work together seamlessly.

### Week 7, Day 3-4: Investigation Workflows
- [ ] Implement investigation planner
- [ ] Implement step executor
- [ ] Implement result aggregator
- [ ] Test with sample investigations

**Testing:** Verify investigation plans are coherent, steps execute in correct order, results are aggregated properly, and investigations complete successfully.

### Week 7, Day 5-7: Agent Testing
- [ ] Implement agent test suite
- [ ] Implement integration tests
- [ ] Implement performance tests
- [ ] Test with real-world scenarios

**Testing:** Run comprehensive test suite. Verify all unit tests pass, integration tests cover critical paths, performance meets requirements, and real-world scenarios work correctly.

---

## Phase 4: TUI Interface

### Week 8, Day 1-3: TUI Framework
- [ ] Implement TUI framework (Textual)
- [ ] Implement main layout
- [ ] Implement navigation system
- [ ] Implement event handling
- [ ] Test basic functionality

**Testing:** Verify TUI renders correctly, navigation works smoothly, events are handled properly, and basic functionality works as expected.

### Week 8, Day 4-5: Agent Interface
- [ ] Implement chat interface
- [ ] Implement command palette
- [ ] Implement context display
- [ ] Test agent interaction

**Testing:** Verify chat interface works smoothly, command palette is responsive, context display is accurate, and agent interaction feels natural.

### Week 8, Day 6-7: Visualization Preview
- [ ] Implement graph preview widget
- [ ] Implement result display widget
- [ ] Implement progress indicator
- [ ] Test visualization integration

**Testing:** Verify graph preview renders correctly, results display clearly, progress indicator is accurate, and visualization integration works seamlessly.

---

## Phase 5: Visualization Engine

### Week 9, Day 1-3: Graph Visualization
- [ ] Implement graph renderer (Cytoscape.js)
- [ ] Implement layout algorithms
- [ ] Implement interaction handlers
- [ ] Test with sample graphs

**Testing:** Verify graph renders correctly, layouts are readable, interactions are responsive, and sample graphs display properly.

### Week 9, Day 4-5: Result Visualization
- [ ] Implement result cards
- [ ] Implement timeline view
- [ ] Implement network view
- [ ] Test with sample results

**Testing:** Verify result cards display clearly, timeline view is accurate, network view is informative, and sample results visualize correctly.

### Week 9, Day 6-7: Export Functionality
- [ ] Implement PNG export
- [ ] Implement SVG export
- [ ] Implement PDF export
- [ ] Test export quality

**Testing:** Verify PNG exports are high-quality, SVG exports are scalable, PDF exports are print-ready, and all exports preserve data accurately.

---

## Phase 6: Report Generation

### Week 10, Day 1-3: Report Templates
- [ ] Implement report template system
- [ ] Implement markdown generator
- [ ] Implement HTML generator
- [ ] Test template rendering

**Testing:** Verify templates render correctly, markdown is valid, HTML is well-formed, and template system is flexible.

### Week 10, Day 4-5: Report Content
- [ ] Implement executive summary generator
- [ ] Implement detailed findings generator
- [ ] Implement recommendations generator
- [ ] Test report quality

**Testing:** Verify executive summaries are concise, detailed findings are comprehensive, recommendations are actionable, and report quality is high.

### Week 10, Day 6-7: Report Export
- [ ] Implement PDF export
- [ ] Implement DOCX export
- [ ] Implement HTML export
- [ ] Test export formats

**Testing:** Verify PDF exports are professional, DOCX exports are editable, HTML exports are web-ready, and all formats preserve formatting.

---

## Phase 7: Testing & Validation

### Week 11, Day 1-3: Unit Testing
- [ ] Implement comprehensive unit tests
- [ ] Achieve 80%+ code coverage
- [ ] Implement test fixtures
- [ ] Run test suite

**Testing:** Verify all unit tests pass, code coverage meets target, fixtures are reusable, and test suite runs quickly.

### Week 11, Day 4-5: Integration Testing
- [ ] Implement integration tests
- [ ] Test all component interactions
- [ ] Test end-to-end workflows
- [ ] Run integration suite

**Testing:** Verify all integration tests pass, component interactions work correctly, workflows complete successfully, and integration suite is comprehensive.

### Week 12, Day 1-2: Performance Testing
- [ ] Implement performance benchmarks
- [ ] Test with large corpora
- [ ] Test under load
- [ ] Optimize bottlenecks

**Testing:** Verify performance meets requirements, large corpora process efficiently, system handles load gracefully, and bottlenecks are identified and resolved.

### Week 12, Day 3-4: Security Testing
- [ ] Implement security tests
- [ ] Test for vulnerabilities
- [ ] Test input validation
- [ ] Test access controls

**Testing:** Verify no critical vulnerabilities, input validation is robust, access controls are enforced, and security posture is strong.

### Week 12, Day 5-7: User Acceptance Testing
- [ ] Implement UAT scenarios
- [ ] Test with real users
- [ ] Collect feedback
- [ ] Address issues

**Testing:** Verify UAT scenarios pass, users find system usable, feedback is positive, and critical issues are resolved.

---

## Phase 8: Documentation

### Week 13, Day 1-3: User Documentation
- [ ] Write user guide
- [ ] Write tutorial
- [ ] Write FAQ
- [ ] Review and refine

**Testing:** Verify user guide is comprehensive, tutorial is easy to follow, FAQ answers common questions, and documentation is clear.

### Week 13, Day 4-5: Developer Documentation
- [ ] Write API documentation
- [ ] Write architecture guide
- [ ] Write contribution guide
- [ ] Review and refine

**Testing:** Verify API documentation is complete, architecture guide is accurate, contribution guide is helpful, and documentation is up-to-date.

### Week 13, Day 6-7: Deployment Documentation
- [ ] Write deployment guide
- [ ] Write operations guide
- [ ] Write troubleshooting guide
- [ ] Review and refine

**Testing:** Verify deployment guide works, operations guide is practical, troubleshooting guide solves problems, and documentation is reliable.

---

## Milestones

1. **Milestone 1: Infrastructure Complete** (End of Week 1)
   - All services running
   - Model stack configured
   - GPU mutex working
   - Project structure complete

2. **Milestone 2: Ingestion Pipeline Complete** (End of Week 3)
   - Document parsing working
   - Semantic chunking working
   - Embedding generation working
   - Entity extraction working
   - Pipeline integrated

3. **Milestone 3: Knowledge Graph Complete** (End of Week 5)
   - Neo4j schema defined
   - Named graphs working
   - GDS algorithms integrated
   - Provenance tracking working
   - Query optimization working

4. **Milestone 4: Research Agent Complete** (End of Week 7)
   - Agent architecture working
   - Tools implemented
   - Multi-model orchestration working
   - Investigation workflows working
   - Agent tested

5. **Milestone 5: TUI Complete** (End of Week 8)
   - TUI framework working
   - Agent interface working
   - Visualization preview working

6. **Milestone 6: Visualization Complete** (End of Week 9)
   - Graph visualization working
   - Result visualization working
   - Export functionality working

7. **Milestone 7: Reports Complete** (End of Week 10)
   - Report templates working
   - Report content working
   - Report export working

8. **Milestone 8: Testing Complete** (End of Week 12)
   - Unit tests passing
   - Integration tests passing
   - Performance meeting requirements
   - Security validated
   - UAT passed

9. **Milestone 9: Documentation Complete** (End of Week 13)
   - User documentation complete
   - Developer documentation complete
   - Deployment documentation complete

---

## Dependencies

### External Dependencies
- Docker and Docker Compose
- Neo4j with GDS plugin
- Qdrant
- Python 3.12+
- uv package manager
- CUDA toolkit

### Model Dependencies
- GLiNER2
- infinity-emb with jina-embeddings-v5-text-small
- Groq API
- Gemini API
- OpenRouter API

### Python Dependencies
- See pyproject.toml for complete list

---

## Risk Management

### High Risks
1. **Model availability** - Mitigation: Implement fallback models
2. **GPU resource exhaustion** - Mitigation: GPU mutex with priority queue
3. **Neo4j performance** - Mitigation: Query optimization and caching

### Medium Risks
1. **Integration complexity** - Mitigation: Incremental testing
2. **Documentation drift** - Mitigation: Automated documentation checks
3. **Performance bottlenecks** - Mitigation: Early profiling and optimization

### Low Risks
1. **User adoption** - Mitigation: Comprehensive tutorials
2. **Maintenance burden** - Mitigation: Clean architecture and tests
3. **Feature creep** - Mitigation: Strict scope management

---

## Notes

- All testing should be thorough and comprehensive
- Testing should not be taken lightly - it will be hell to debug after building a lot
- Each phase should have comprehensive testing before moving to the next
- Integration tests should cover all critical paths
- Performance tests should verify requirements are met
- Security tests should validate the system is secure
- User acceptance testing should ensure the system meets user needs

---

**Last Updated:** 2026-05-03
**Next Review:** 2026-05-10
