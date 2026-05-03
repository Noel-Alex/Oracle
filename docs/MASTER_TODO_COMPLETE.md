# ORACLE Master TODO - Complete

**Version:** 2.0  
**Date:** 2026-05-03  
**Status:** Active  
**Based On:** Implementation Roadmap v1.0

---

## Progress Overview

**Completed Components:**
- ✅ GPU Mutex (Community 0 - 57 nodes)
- ✅ Ingestion Parser (Community 1 - 49 nodes)
- ✅ Configuration System (Communities 2-10)
- ✅ Project Structure
- ✅ Basic Testing Infrastructure

**In Progress:**
- 🔄 Phase 1: Ingestion Pipeline (partial)

**Not Started:**
- ⏳ Phase 2: Knowledge Graph Layer
- ⏳ Phase 3: Research Agent Core
- ⏳ Phase 4: TUI Interface
- ⏳ Phase 5: Visualization Engine
- ⏳ Phase 6: Report Generation
- ⏳ Phase 7: Testing & Validation
- ⏳ Phase 8: Documentation

---

## Phase 0: Infrastructure Setup

### Week 1, Day 1-2: Service Installation
- [x] Install Docker and Docker Compose
- [ ] Install Neo4j with GDS plugin
- [ ] Install Qdrant
- [x] Install Python 3.12+ (already done)
- [x] Install uv package manager (already done)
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
- [x] Implement asyncio.Lock GPU mutex (already done - see oracle/gpu_mutex.py)
- [x] Implement priority queue for GPU access (already done)
- [x] Configure priority levels (INGESTION_EMBEDDING > INVESTIGATION_REASONING > VISUALIZATION) (already done)
- [x] Test GPU mutex with concurrent access (already done - see oracle/tests/test_gpu_mutex.py)
- [ ] Verify VRAM usage stays within limits

**Testing:** Run comprehensive concurrent access tests. Verify GPU mutex prevents concurrent access, priority queue respects priority levels, VRAM usage never exceeds 16GB, and no CUDA out of memory errors occur.

### Week 1, Day 6-7: Project Structure
- [x] Create project directory structure (already done)
- [x] Initialize uv project (already done)
- [x] Create configuration files (defaults.yaml, dev.yaml, staging.yaml, production.yaml) (already done)
- [x] Set up configuration management system (already done - see oracle/config.py)
- [x] Create initial documentation (already done)

**Testing:** Verify project structure matches specification, `uv sync` installs all dependencies, configuration system works correctly, and documentation is complete.

---

## Phase 1: Ingestion Pipeline

### Week 2, Day 1-3: Document Parsing
- [x] Implement Docling wrapper (already done - see oracle/ingestion/parser.py)
- [x] Implement LiteParse fallback (already done)
- [x] Implement async parser pool (already done - see AsyncParserPool)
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
- [ ] Implement query templates
- [ ] Implement query caching
- [ ] Implement query result streaming
- [ ] Optimize slow queries
- [ ] Test query performance

**Testing:** Verify query templates cover common use cases, query caching reduces repeated queries, result streaming handles large datasets, and query performance meets baseline.

---

## Phase 3: Research Agent Core

### Week 6, Day 1-2: LangGraph Orchestrator
- [ ] Define investigation state schema
- [ ] Implement LangGraph state machine
- [ ] Implement node definitions (initialize, plan_hypotheses, etc.)
- [ ] Implement edge definitions
- [ ] Implement conditional routing

**Testing:** Verify state schema captures all investigation data, state machine executes correctly, all nodes implement required logic, and conditional routing works correctly.

### Week 6, Day 3-4: SQLite Checkpointing
- [ ] Implement AsyncSqliteSaver
- [ ] Implement checkpoint persistence
- [ ] Implement checkpoint loading
- [ ] Implement checkpoint cleanup
- [ ] Test pause/resume functionality

**Testing:** Verify checkpoints saved after every step, checkpoints loaded correctly on resume, pause/resume works across shutdowns, and old checkpoints cleaned up.

### Week 7, Day 1-2: Specialist Sub-Agents
- [ ] Implement SourceCritic agent
- [ ] Implement Historian agent
- [ ] Implement Statistician agent
- [ ] Implement DevilsAdvocate agent
- [ ] Implement PatternDetector agent
- [ ] Implement ReportWriter agent

**Testing:** Verify all specialist agents implemented, agents use appropriate models, agents produce structured output, and agents integrate with orchestrator.

### Week 7, Day 3-4: Model Router
- [ ] Implement model selection logic
- [ ] Implement API provider routing
- [ ] Implement fallback logic
- [ ] Implement GPU mutex integration
- [ ] Test model routing

**Testing:** Verify model selection uses correct provider, fallback logic works correctly, GPU mutex prevents conflicts, and all models accessible.

### Week 8, Day 1-2: Investigation Journal
- [ ] Implement journal manager
- [ ] Implement journal entry types
- [ ] Implement journal summary generation
- [ ] Implement journal persistence
- [ ] Test journal functionality

**Testing:** Verify journal entries created correctly, journal summary compresses context, journal persists across sessions, and journal queryable.

### Week 8, Day 3-5: Agent Integration
- [ ] Integrate all components
- [ ] Implement agent communication
- [ ] Implement error handling
- [ ] Implement logging
- [ ] Test end-to-end investigation

**Testing:** Verify all components integrated, agent communication works, errors handled gracefully, logging captures all events, and end-to-end investigation completes.

---

## Phase 4: TUI Interface

### Week 9, Day 1-2: TUI Framework
- [ ] Set up Textual application
- [ ] Implement main layout
- [ ] Implement panel structure
- [ ] Implement CSS styling
- [ ] Test TUI rendering

**Testing:** Verify Textual application launches, layout matches specification, panels render correctly, and CSS styling applied.

### Week 9, Day 3-4: TUI Components
- [ ] Implement investigation status panel
- [ ] Implement agent log panel
- [ ] Implement corpus stats panel
- [ ] Implement command input
- [ ] Implement command parsing

**Testing:** Verify status panel shows investigation progress, log panel shows agent activity, stats panel shows corpus metrics, command input accepts commands, and commands parsed correctly.

### Week 9, Day 5-7: TUI Integration
- [ ] Integrate with research agent
- [ ] Implement real-time updates
- [ ] Implement keyboard shortcuts
- [ ] Implement help system
- [ ] Test TUI functionality

**Testing:** Verify TUI connects to research agent, real-time updates work, keyboard shortcuts work, help system accessible, and TUI fully functional.

---

## Phase 5: Visualization Engine

### Week 10, Day 1-2: Visualization Server
- [ ] Set up FastAPI server
- [ ] Implement Neo4j export endpoints
- [ ] Implement graph data streaming
- [ ] Implement WebSocket support
- [ ] Test server functionality

**Testing:** Verify FastAPI server launches, Neo4j data exported correctly, graph data streams efficiently, and WebSocket connections work.

### Week 10, Day 3-4: Frontend Implementation
- [ ] Implement 3d-force-graph setup
- [ ] Implement knowledge graph view
- [ ] Implement reasoning graph view
- [ ] Implement node styling
- [ ] Implement edge styling

**Testing:** Verify 3d-force-graph renders correctly, knowledge graph shows entities, reasoning graph shows claims, node styling matches specification, and edge styling matches specification.

### Week 10, Day 5-7: Aesthetic Enhancement
- [ ] Implement cyberpunk color scheme
- [ ] Implement bloom effects
- [ ] Implement particle flow
- [ ] Implement PageRank-based sizing
- [ ] Implement community-based coloring

**Testing:** Verify cyberpunk aesthetic applied, bloom effects visible, particle flow shows information strength, node size reflects PageRank, and node color reflects community.

---

## Phase 6: Report Generation

### Week 11, Day 1-2: Report Compiler
- [ ] Implement report data gathering
- [ ] Implement report structure
- [ ] Implement section generation
- [ ] Implement citation linking
- [ ] Test report generation

**Testing:** Verify report data gathered correctly, report structure matches specification, all sections generated, and citations linked correctly.

### Week 11, Day 3-4: Report Templates
- [ ] Create report template
- [ ] Implement Jinja2 rendering
- [ ] Implement dynamic sections
- [ ] Implement styling
- [ ] Test template rendering

**Testing:** Verify template renders correctly, Jinja2 variables substituted, dynamic sections work, and styling applied correctly.

### Week 11, Day 5-7: Report Export
- [ ] Implement markdown export
- [ ] Implement PDF export (via Obsidian)
- [ ] Implement report validation
- [ ] Implement report preview
- [ ] Test export functionality

**Testing:** Verify markdown export works, PDF export works, report validation passes, and report preview displays.

---

## Phase 7: Testing & Validation

### Week 12, Day 1-3: Unit Tests
- [ ] Write unit tests for ingestion pipeline
- [ ] Write unit tests for knowledge graph
- [ ] Write unit tests for research agent
- [ ] Write unit tests for TUI
- [ ] Write unit tests for visualization

**Testing:** Verify all unit tests pass, code coverage > 80%, and no critical bugs found.

### Week 12, Day 4-5: Integration Tests
- [ ] Write integration tests for pipeline
- [ ] Write integration tests for agent
- [ ] Write integration tests for databases
- [ ] Write integration tests for APIs
- [ ] Test all integrations

**Testing:** Verify all integration tests pass, all components integrate correctly, and no integration issues found.

### Week 13, Day 1-2: End-to-End Tests
- [ ] Write end-to-end test for investigation
- [ ] Write end-to-end test for ingestion
- [ ] Write end-to-end test for visualization
- [ ] Write end-to-end test for reporting
- [ ] Test all workflows

**Testing:** Verify all end-to-end tests pass, all workflows work correctly, and no workflow issues found.

### Week 13, Day 3-4: Performance Benchmarks
- [ ] Benchmark ingestion throughput
- [ ] Benchmark embedding speed
- [ ] Benchmark extraction speed
- [ ] Benchmark query performance
- [ ] Compare to baseline

**Testing:** Verify ingestion meets baseline (>1000 docs/sec), embedding meets baseline (>2000 chunks/sec), extraction meets baseline (>50 chunks/sec), and queries meet baseline (<100ms).

### Week 13, Day 5-7: Validation
- [ ] Validate all components
- [ ] Validate configuration
- [ ] Validate documentation
- [ ] Validate user experience
- [ ] Sign off on implementation

**Testing:** Verify all components validated, configuration validated, documentation validated, user experience validated, and implementation approved.

---

## Phase 8: Documentation

### Week 14, Day 1-2: Documentation Updates
- [ ] Update architecture documentation
- [ ] Update configuration documentation
- [ ] Update API documentation
- [ ] Update decision log
- [ ] Update all references

**Testing:** Verify all documentation updated, all references consistent, and no outdated information.

### Week 14, Day 3-4: User Guide
- [ ] Create installation guide
- [ ] Create quick start guide
- [ ] Create user manual
- [ ] Create FAQ
- [ ] Create examples

**Testing:** Verify installation guide complete, quick start guide complete, user manual complete, FAQ comprehensive, and examples working.

### Week 14, Day 5-7: Developer Guide
- [ ] Create developer setup guide
- [ ] Create contribution guide
- [ ] Create API reference
- [ ] Create architecture guide
- [ ] Create testing guide

**Testing:** Verify developer setup guide complete, contribution guide complete, API reference complete, architecture guide complete, and testing guide complete.

---

## Milestones

### M1: Infrastructure Ready (Week 1, Day 7)
**Criteria:**
- [x] All services running (partial - Neo4j and Qdrant not installed)
- [ ] Model stack configured
- [x] GPU mutex working
- [x] Project structure complete

**Deliverables:**
- Running infrastructure
- Configured model stack
- Working GPU mutex

### M2: Ingestion Pipeline Complete (Week 3, Day 7)
**Criteria:**
- [x] Document parsing working (partial - file discovery not done)
- [ ] Embedding generation working
- [ ] Entity extraction working
- [ ] Dual-store write working
- [ ] Smoke test corpus processed

**Deliverables:**
- Complete ingestion pipeline
- Processed smoke test corpus

### M3: Knowledge Graph Complete (Week 5, Day 7)
**Criteria:**
- [ ] Neo4j schema implemented
- [ ] Named graphs working
- [ ] GDS algorithms working
- [ ] Provenance graph working

**Deliverables:**
- Complete knowledge graph layer
- Working GDS integration

### M4: Research Agent Complete (Week 8, Day 5)
**Criteria:**
- [ ] LangGraph orchestrator working
- [ ] SQLite checkpointing working
- [ ] All specialist agents working
- [ ] Model router working
- [ ] Investigation journal working

**Deliverables:**
- Complete research agent core
- Working investigation system

### M5: TUI Complete (Week 9, Day 7)
**Criteria:**
- [ ] Textual TUI working
- [ ] All panels working
- [ ] Command input working
- [ ] Real-time updates working

**Deliverables:**
- Complete TUI interface
- Working user interface

### M6: Visualization Complete (Week 10, Day 7)
**Criteria:**
- [ ] FastAPI server working
- [ ] 3d-force-graph working
- [ ] Knowledge graph view working
- [ ] Reasoning graph view working
- [ ] Cyberpunk aesthetic applied

**Deliverables:**
- Complete visualization engine
- Working graph visualization

### M7: Reports Complete (Week 11, Day 7)
**Criteria:**
- [ ] Report compiler working
- [ ] Report templates working
- [ ] Markdown export working
- [ ] PDF export working

**Deliverables:**
- Complete report generation
- Working export functionality

### M8: Testing Complete (Week 13, Day 7)
**Criteria:**
- [ ] Unit tests passing with >80% coverage
- [ ] Integration tests passing
- [ ] End-to-end tests passing
- [ ] Performance meeting requirements
- [ ] Validation approved

**Deliverables:**
- Complete test suite
- Performance benchmarks
- Validation report

### M9: Documentation Complete (Week 14, Day 7)
**Criteria:**
- [ ] All documentation updated
- [ ] User guide complete
- [ ] Developer guide complete
- [ ] API documentation complete

**Deliverables:**
- Complete documentation
- User guides
- Developer guides

---

## Next Steps

### Immediate Tasks (This Week)
1. Install Neo4j with GDS plugin
2. Install Qdrant
3. Verify CUDA installation
4. Install GLiNER2
5. Install infinity-emb with jina-embeddings-v5-text-small
6. Configure API keys
7. Test all models in isolation
8. Implement file discovery worker
9. Test document parsing with various file types

### Short-term Tasks (Next 2 Weeks)
1. Implement semantic chunking
2. Implement embedding generation
3. Implement entity extraction
4. Implement pipeline orchestrator
5. Test end-to-end with smoke test corpus

### Medium-term Tasks (Next 1-2 Months)
1. Implement Neo4j schema
2. Implement named graph management
3. Implement GDS algorithm integration
4. Implement provenance graph
5. Implement LangGraph orchestrator
6. Implement specialist sub-agents

### Long-term Tasks (Next 3-4 Months)
1. Implement TUI interface
2. Implement visualization engine
3. Implement report generation
4. Complete testing and validation
5. Complete documentation

---

## Notes

- **Testing is critical** - do not skip testing
- **Test thoroughly at each step** - it will be hell to debug later
- **Integration tests are essential** - test all component interactions
- **Performance tests are important** - verify requirements are met
- **Security tests are mandatory** - validate the system is secure
- **User acceptance testing is crucial** - ensure the system meets user needs
- **Documentation is part of the product** - keep it up to date
- **Code reviews are important** - review all code before merging
- **Continuous integration is helpful** - automate testing and deployment
- **Monitoring is essential** - track system health and performance

---

**Last Updated:** 2026-05-03
**Next Review:** 2026-05-10
**Current Phase:** Phase 0 (Infrastructure Setup) - In Progress
