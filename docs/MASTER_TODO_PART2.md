# ORACLE Master TODO - Part 2: Detailed Task Breakdown

**Version:** 1.0  
**Date:** 2026-05-03  
**Status:** Active  
**Part:** 2 of 2

---

## Detailed Task Breakdown

### Phase 0: Infrastructure Setup - Detailed Tasks

#### Service Installation
- [ ] **Docker Installation**
  - [ ] Install Docker Engine
  - [ ] Install Docker Compose
  - [ ] Add user to docker group
  - [ ] Test Docker installation with `docker run hello-world`
  - [ ] Test Docker Compose with sample compose file

- [ ] **Neo4j Installation**
  - [ ] Pull Neo4j Docker image
  - [ ] Create docker-compose.yml for Neo4j
  - [ ] Configure Neo4j with GDS plugin
  - [ ] Set up Neo4j authentication
  - [ ] Test Neo4j connection with cypher-shell
  - [ ] Verify GDS plugin is loaded

- [ ] **Qdrant Installation**
  - [ ] Pull Qdrant Docker image
  - [ ] Create docker-compose.yml for Qdrant
  - [ ] Configure Qdrant storage
  - [ ] Test Qdrant connection
  - [ ] Verify Qdrant API is accessible

- [ ] **Python Environment**
  - [ ] Verify Python 3.12+ is installed
  - [ ] Install uv package manager
  - [ ] Create Python virtual environment with uv
  - [ ] Test Python environment

- [ ] **CUDA Verification**
  - [ ] Verify NVIDIA drivers are installed
  - [ ] Verify CUDA toolkit is installed
  - [ ] Test GPU access with `nvidia-smi`
  - [ ] Test CUDA with sample program

**Testing:** Run comprehensive service health checks. Verify all services start correctly, all services are accessible, all services persist data correctly, and all services can be restarted without data loss.

#### Model Stack Setup
- [ ] **GLiNER2 Installation**
  - [ ] Install GLiNER2 via pip
  - [ ] Download GLiNER2 model
  - [ ] Test GLiNER2 with sample text
  - [ ] Verify entity extraction accuracy
  - [ ] Benchmark GLiNER2 performance

- [ ] **infinity-emb Installation**
  - [ ] Install infinity-emb via pip
  - [ ] Download jina-embeddings-v5-text-small model
  - [ ] Test infinity-emb with sample text
  - [ ] Verify embedding dimensions (1024)
  - [ ] Benchmark infinity-emb throughput

- [ ] **API Configuration**
  - [ ] Configure Groq API key
  - [ ] Configure Gemini API key
  - [ ] Configure OpenRouter API key
  - [ ] Test Groq API connection
  - [ ] Test Gemini API connection
  - [ ] Test OpenRouter API connection

- [ ] **Model Testing**
  - [ ] Test GLiNER2 with various entity types
  - [ ] Test infinity-emb with various text lengths
  - [ ] Test API providers with various prompts
  - [ ] Verify model outputs are consistent
  - [ ] Verify model error handling

**Testing:** Thoroughly test each model independently. Run comprehensive test suites for each model. Verify models work correctly with various inputs. Verify models handle errors gracefully. Verify models meet performance requirements.

#### GPU Mutex Implementation
- [ ] **GPU Mutex Core**
  - [ ] Implement asyncio.Lock wrapper (already done)
  - [ ] Implement priority queue (already done)
  - [ ] Implement GPU context manager (already done)
  - [ ] Implement GPU request class (already done)
  - [ ] Implement GPU priority enum (already done)

- [ ] **GPU Mutex Configuration**
  - [ ] Configure priority levels (already done)
  - [ ] Configure timeout values
  - [ ] Configure VRAM limits
  - [ ] Configure queue size limits

- [ ] **GPU Mutex Testing**
  - [ ] Test single GPU access (already done)
  - [ ] Test concurrent GPU access (already done)
  - [ ] Test priority ordering (already done)
  - [ ] Test timeout handling (already done)
  - [ ] Test VRAM usage monitoring
  - [ ] Test context manager usage (already done)
  - [ ] Test with_gpu helper (already done)

**Testing:** Run comprehensive concurrent access tests. Test with 10+ concurrent requests. Test with all priority levels. Test with timeout scenarios. Test with VRAM exhaustion scenarios. Verify no deadlocks occur. Verify no race conditions occur. Verify VRAM usage stays within limits.

#### Project Structure
- [ ] **Directory Structure**
  - [ ] Create oracle/ package directory (already done)
  - [ ] Create oracle/ingestion/ subdirectory (already done)
  - [ ] Create oracle/knowledge_graph/ subdirectory (already done)
  - [ ] Create oracle/agent/ subdirectory (already done)
  - [ ] Create oracle/tui/ subdirectory (already done)
  - [ ] Create oracle/visualization/ subdirectory (already done)
  - [ ] Create oracle/reporting/ subdirectory (already done)
  - [ ] Create oracle/tests/ subdirectory (already done)
  - [ ] Create docs/ directory (already done)
  - [ ] Create tests/ directory (already done)

- [ ] **Configuration Files**
  - [ ] Create pyproject.toml (already done)
  - [ ] Create oracle/config/defaults.yaml (already done)
  - [ ] Create oracle/config/dev.yaml
  - [ ] Create oracle/config/staging.yaml
  - [ ] Create oracle/config/production.yaml

- [ ] **Configuration Management**
  - [ ] Implement ConfigManager class (already done)
  - [ ] Implement configuration loading (already done)
  - [ ] Implement configuration validation (already done)
  - [ ] Implement configuration merging (already done)
  - [ ] Implement environment-specific configs (already done)

- [ ] **Initial Documentation**
  - [ ] Create README.md (already done)
  - [ ] Create docs/ directory structure (already done)
  - [ ] Create docs/IMPLEMENTATION_ROADMAP.md (already done)
  - [ ] Create docs/DECISION_LOG.md (already done)
  - [ ] Create docs/RISK_ASSESSMENT.md (already done)

**Testing:** Verify project structure matches specification. Verify all directories are created. Verify all configuration files are valid. Verify configuration management works correctly. Verify documentation is complete and accurate.

---

### Phase 1: Ingestion Pipeline - Detailed Tasks

#### Document Parsing
- [ ] **Docling Implementation**
  - [ ] Implement Docling wrapper class (already done)
  - [ ] Implement PDF parsing with Docling (already done)
  - [ ] Implement DOCX parsing with Docling (already done)
  - [ ] Implement image parsing with Docling
  - [ ] Implement video parsing with Docling
  - [ ] Implement audio parsing with Docling

- [ ] **LiteParse Fallback**
  - [ ] Implement LiteParse wrapper (already done)
  - [ ] Implement PDF parsing with LiteParse (already done)
  - [ ] Implement text file parsing (already done)
  - [ ] Implement fallback logic (already done)

- [ ] **Async Parser Pool**
  - [ ] Implement AsyncParserPool class (already done)
  - [ ] Implement pool size limiting (already done)
  - [ ] Implement concurrent parsing (already done)
  - [ ] Implement error handling (already done)
  - [ ] Implement result aggregation (already done)

- [ ] **File Discovery**
  - [ ] Implement file discovery worker
  - [ ] Implement directory walking
  - [ ] Implement file type detection
  - [ ] Implement file filtering
  - [ ] Implement progress tracking

- [ ] **Document Type Detection**
  - [ ] Implement DocumentType enum (already done)
  - [ ] Implement type detection logic (already done)
  - [ ] Implement type-specific routing (already done)

- [ ] **Document Metadata**
  - [ ] Implement DocumentMetadata class (already done)
  - [ ] Implement metadata extraction
  - [ ] Implement metadata validation
  - [ ] Implement metadata storage

- [ ] **Parsed Document**
  - [ ] Implement ParsedDocument class (already done)
  - [ ] Implement content extraction
  - [ ] Implement content validation
  - [ ] Implement content storage

**Testing:** Test with diverse corpus including:
- PDFs with various layouts
- DOCX files with various formatting
- Images with various formats
- Video files with various codecs
- Audio files with various formats
- Text files with various encodings

Verify all file types are parsed correctly. Verify fallback logic works. Verify parser pool handles concurrent requests. Verify file discovery walks directories correctly. Verify metadata is extracted accurately. Verify content is extracted completely.

#### Semantic Chunking
- [ ] **Semantic Chunker**
  - [ ] Implement semantic chunker class
  - [ ] Implement chunking strategies
  - [ ] Implement chunk size limits
  - [ ] Implement chunk overlap

- [ ] **Header-Based Splitting**
  - [ ] Implement header detection
  - [ ] Implement header hierarchy
  - [ ] Implement header-based chunking
  - [ ] Implement header metadata

- [ ] **Paragraph-Based Splitting**
  - [ ] Implement paragraph detection
  - [ ] Implement paragraph-based chunking
  - [ ] Implement paragraph metadata

- [ ] **Sentence-Based Splitting**
  - [ ] Implement sentence detection
  - [ ] Implement sentence-based chunking
  - [ ] Implement sentence metadata

- [ ] **Chunk Lineage**
  - [ ] Implement source tracking
  - [ ] Implement section tracking
  - [ ] Implement page tracking
  - [ ] Implement position tracking

**Testing:** Test with various document structures. Test with documents with complex hierarchies. Test with documents with mixed content. Verify chunks respect document structure. Verify chunks are ~512 tokens with 64-token overlap. Verify chunks carry full lineage. Verify no chunks exceed token limit.

#### Embedding Generation
- [ ] **infinity-emb Client**
  - [ ] Implement infinity-emb client class
  - [ ] Implement connection management
  - [ ] Implement error handling
  - [ ] Implement retry logic

- [ ] **Async Batching**
  - [ ] Implement batch collection
  - [ ] Implement batch size optimization
  - [ ] Implement async batch processing
  - [ ] Implement result aggregation

- [ ] **GPU Mutex Integration**
  - [ ] Integrate GPU mutex with embedding generation
  - [ ] Implement priority-based GPU access
  - [ ] Implement timeout handling
  - [ ] Implement VRAM monitoring

- [ ] **Qdrant Writer**
  - [ ] Implement Qdrant client
  - [ ] Implement collection creation
  - [ ] Implement point insertion
  - [ ] Implement metadata storage
  - [ ] Implement batch writing

- [ ] **Embedding Validation**
  - [ ] Verify embedding dimensions (1024)
  - [ ] Verify embedding quality
  - [ ] Verify embedding consistency
  - [ ] Verify embedding storage

**Testing:** Test with various batch sizes. Test with concurrent requests. Test with GPU mutex integration. Verify infinity-emb generates 1024-dim embeddings. Verify batching achieves 10-50x throughput improvement. Verify GPU mutex prevents VRAM exhaustion. Verify Qdrant writes succeed with metadata.

#### Entity Extraction
- [ ] **GLiNER2 Wrapper**
  - [ ] Implement GLiNER2 client class
  - [ ] Implement model loading
  - [ ] Implement entity extraction
  - [ ] Implement error handling

- [ ] **Entity Type Definitions**
  - [ ] Define PERSON entity type
  - [ ] Define ORGANIZATION entity type
  - [ ] Define LOCATION entity type
  - [ ] Define EVENT entity type
  - [ ] Define CONCEPT entity type
  - [ ] Define custom entity types

- [ ] **Relationship Type Definitions**
  - [ ] Define KNOWS relationship type
  - [ ] Define EMPLOYED_BY relationship type
  - [ ] Define LOCATED_IN relationship type
  - [ ] Define PARTICIPATED_IN relationship type
  - [ ] Define RELATED_TO relationship type
  - [ ] Define custom relationship types

- [ ] **Neo4j Writer**
  - [ ] Implement Neo4j client
  - [ ] Implement node creation
  - [ ] Implement relationship creation
  - [ ] Implement batch writing
  - [ ] Implement constraint enforcement

- [ ] **Entity Validation**
  - [ ] Verify entity extraction accuracy
  - [ ] Verify entity typing accuracy
  - [ ] Verify relationship extraction accuracy
  - [ ] Verify relationship typing accuracy

**Testing:** Test with various entity types. Test with various relationship types. Test with complex sentences. Test with ambiguous entities. Verify GLiNER2 extracts entities correctly. Verify entities are typed correctly. Verify relationships are typed correctly. Verify Neo4j writes succeed with proper schema.

#### Pipeline Integration
- [ ] **Pipeline Orchestrator**
  - [ ] Implement pipeline orchestrator class
  - [ ] Implement pipeline stages
  - [ ] Implement stage coordination
  - [ ] Implement error handling
  - [ ] Implement retry logic

- [ ] **SQLite Ingestion Ledger**
  - [ ] Implement SQLite database
  - [ ] Implement file tracking
  - [ ] Implement status tracking
  - [ ] Implement metadata storage
  - [ ] Implement query interface

- [ ] **Fault Tolerance**
  - [ ] Implement error detection
  - [ ] Implement error recovery
  - [ ] Implement checkpointing
  - [ ] Implement resume capability

- [ ] **Progress Tracking**
  - [ ] Implement progress reporting
  - [ ] Implement status updates
  - [ ] Implement progress display
  - [ ] Implement completion notification

- [ ] **End-to-End Testing**
  - [ ] Create smoke test corpus
  - [ ] Test pipeline with smoke test corpus
  - [ ] Verify all files processed
  - [ ] Verify all data stored correctly
  - [ ] Verify ledger updated correctly

**Testing:** Run comprehensive end-to-end tests. Test with smoke test corpus. Test with large corpus. Test with various file types. Verify pipeline processes files end-to-end. Verify SQLite ledger tracks all files. Verify fault tolerance handles failures gracefully. Verify progress tracking shows real-time status.

---

### Phase 2: Knowledge Graph Layer - Detailed Tasks

#### Neo4j Schema
- [ ] **Node Type Definitions**
  - [ ] Define Entity node type
  - [ ] Define Chunk node type
  - [ ] Define Document node type
  - [ ] Define Claim node type
  - [ ] Define Inference node type
  - [ ] Define Source node type

- [ ] **Relationship Type Definitions**
  - [ ] Define MENTIONED_IN relationship
  - [ ] Define RELATES relationship
  - [ ] Define SUPPORTED_BY relationship
  - [ ] Define CONTRADICTS relationship
  - [ ] Define DERIVED_FROM relationship
  - [ ] Define custom relationships

- [ ] **Constraints**
  - [ ] Implement uniqueness constraints
  - [ ] Implement existence constraints
  - [ ] Implement property constraints
  - [ ] Test constraint enforcement

- [ ] **Indexes**
  - [ ] Create property indexes
  - [ ] Create full-text search indexes
  - [ ] Create composite indexes
  - [ ] Test index performance

- [ ] **Schema Testing**
  - [ ] Test with sample data
  - [ ] Verify constraints work
  - [ ] Verify indexes improve performance
  - [ ] Verify full-text search works

**Testing:** Test schema with sample data. Verify all node types defined with constraints. Verify all relationship types defined. Verify indexes improve query performance. Verify full-text search works correctly.

#### Named Graph Management
- [ ] **Graph Manager**
  - [ ] Implement graph manager class
  - [ ] Implement graph creation
  - [ ] Implement graph deletion
  - [ ] Implement graph querying
  - [ ] Implement graph metadata

- [ ] **Graph Type Definitions**
  - [ ] Define temporal graph type
  - [ ] Define associate_network graph type
  - [ ] Define knowledge_graph graph type
  - [ ] Define provenance_graph graph type
  - [ ] Define custom graph types

- [ ] **Graph Creation API**
  - [ ] Implement create_graph method
  - [ ] Implement graph type validation
  - [ ] Implement graph metadata storage
  - [ ] Test graph creation

- [ ] **Graph Deletion API**
  - [ ] Implement delete_graph method
  - [ ] Implement cascade deletion
  - [ ] Implement deletion confirmation
  - [ ] Test graph deletion

- [ ] **Graph Testing**
  - [ ] Test with sample graphs
  - [ ] Verify named graphs created successfully
  - [ ] Verify graph types match specification
  - [ ] Verify graph metadata persisted

**Testing:** Test with sample graphs. Verify named graphs created successfully. Verify graph types match specification. Verify graph metadata persisted to Neo4j. Verify graph deletion works correctly.

#### GDS Algorithm Integration
- [ ] **PageRank Algorithm**
  - [ ] Implement PageRank wrapper
  - [ ] Implement PageRank execution
  - [ ] Implement PageRank result storage
  - [ ] Test PageRank with sample graphs

- [ ] **Louvain Algorithm**
  - [ ] Implement Louvain wrapper
  - [ ] Implement Louvain execution
  - [ ] Implement Louvain result storage
  - [ ] Test Louvain with sample graphs

- [ ] **Algorithm Result Storage**
  - [ ] Implement result storage on nodes
  - [ ] Implement result storage on graphs
  - [ ] Implement result querying
  - [ ] Test result storage

- [ ] **Algorithm Scheduling**
  - [ ] Implement algorithm scheduler
  - [ ] Implement algorithm queue
  - [ ] Implement algorithm priority
  - [ ] Test algorithm scheduling

- [ ] **Algorithm Testing**
  - [ ] Test with sample graphs
  - [ ] Verify PageRank runs successfully
  - [ ] Verify Louvain detects communities correctly
  - [ ] Verify results stored correctly

**Testing:** Test with sample graphs. Verify PageRank runs successfully on named graphs. Verify Louvain detects communities correctly. Verify results stored on nodes. Verify algorithm scheduling works correctly.

#### Provenance Graph
- [ ] **Provenance Schema**
  - [ ] Define Claim node type
  - [ ] Define Inference node type
  - [ ] Define Source node type
  - [ ] Define SUPPORTED_BY relationship
  - [ ] Define CONTRADICTS relationship

- [ ] **Claim Creation**
  - [ ] Implement claim creation API
  - [ ] Implement claim validation
  - [ ] Implement claim storage
  - [ ] Test claim creation

- [ ] **Inference Tracking**
  - [ ] Implement inference creation API
  - [ ] Implement source linking
  - [ ] Implement inference storage
  - [ ] Test inference tracking

- [ ] **Contradiction Detection**
  - [ ] Implement contradiction detection
  - [ ] Implement contradiction reporting
  - [ ] Test contradiction detection

- [ ] **Provenance Testing**
  - [ ] Test with sample investigation
  - [ ] Verify claims created with proper provenance
  - [ ] Verify inferences tracked with source links
  - [ ] Verify contradictions detected automatically

**Testing:** Test with sample investigation. Verify claims created with proper provenance. Verify inferences tracked with source links. Verify contradictions detected automatically. Verify provenance queries work correctly.

#### Graph Query Optimization
- [ ] **Query Caching**
  - [ ] Implement query cache
  - [ ] Implement cache invalidation
  - [ ] Implement cache statistics
  - [ ] Test query caching

- [ ] **Query Optimization Hints**
  - [ ] Implement query hint system
  - [ ] Implement hint application
  - [ ] Test query hints

- [ ] **Query Profiling**
  - [ ] Implement query profiler
  - [ ] Implement performance metrics
  - [ ] Implement bottleneck identification
  - [ ] Test query profiling

- [ ] **Complex Query Testing**
  - [ ] Test with complex queries
  - [ ] Verify query caching improves performance
  - [ ] Verify optimization hints reduce query time
  - [ ] Verify profiling identifies bottlenecks

**Testing:** Test with complex queries. Verify query caching improves performance. Verify optimization hints reduce query time. Verify profiling identifies bottlenecks. Verify complex queries complete within acceptable time.

---

## Testing Strategy

### Unit Testing
- Write unit tests for all functions and classes
- Achieve 80%+ code coverage
- Use pytest as test framework
- Use pytest-cov for coverage reporting
- Use pytest-asyncio for async tests
- Use pytest-mock for mocking

### Integration Testing
- Write integration tests for all component interactions
- Test all critical paths
- Use test fixtures for setup
- Use test databases for isolation
- Use test services for external dependencies

### Performance Testing
- Write performance benchmarks for all critical operations
- Test with large corpora
- Test under load
- Use pytest-benchmark for benchmarking
- Use locust for load testing

### Security Testing
- Write security tests for all user inputs
- Test for common vulnerabilities
- Test input validation
- Test access controls
- Use bandit for security scanning

### End-to-End Testing
- Write end-to-end tests for all workflows
- Test with real-world scenarios
- Test with smoke test corpus
- Test with large corpus
- Test with various file types

### User Acceptance Testing
- Write UAT scenarios
- Test with real users
- Collect feedback
- Address issues

---

## Quality Gates

### Phase 0 Quality Gate
- All services running and healthy
- Model stack configured and tested
- GPU mutex working and tested
- Project structure complete
- Configuration system working

### Phase 1 Quality Gate
- Document parsing working and tested
- Semantic chunking working and tested
- Embedding generation working and tested
- Entity extraction working and tested
- Pipeline integrated and tested

### Phase 2 Quality Gate
- Neo4j schema defined and tested
- Named graphs working and tested
- GDS algorithms integrated and tested
- Provenance tracking working and tested
- Query optimization working and tested

### Phase 3 Quality Gate
- Agent architecture working and tested
- Tools implemented and tested
- Multi-model orchestration working and tested
- Investigation workflows working and tested
- Agent tested comprehensively

### Phase 4 Quality Gate
- TUI framework working and tested
- Agent interface working and tested
- Visualization preview working and tested

### Phase 5 Quality Gate
- Graph visualization working and tested
- Result visualization working and tested
- Export functionality working and tested

### Phase 6 Quality Gate
- Report templates working and tested
- Report content working and tested
- Report export working and tested

### Phase 7 Quality Gate
- Unit tests passing with 80%+ coverage
- Integration tests passing
- Performance meeting requirements
- Security validated
- UAT passed

### Phase 8 Quality Gate
- User documentation complete
- Developer documentation complete
- Deployment documentation complete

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
