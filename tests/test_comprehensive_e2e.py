#!/usr/bin/env python3
"""
Comprehensive End-to-End Test for ORACLE Ingestion Pipeline

This test performs a thorough evaluation of the entire system:
- Service health checks
- File discovery
- Document parsing
- Chunking
- Entity extraction (GLiNER on GPU)
- Embedding generation (TEI)
- Qdrant storage
- Throughput measurement
- Data quality validation
"""

import asyncio
import sys
import time
from pathlib import Path
from typing import Dict, List, Any
import json

# Force reload of modules to get latest changes
if 'oracle.ingestion.file_discovery' in sys.modules:
    del sys.modules['oracle.ingestion.file_discovery']

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from oracle.ingestion.coordinator import (
    FileDiscoveryWorker,
    DocumentParser,
    SemanticChunker,
    EntityExtractionWorker,
    EmbeddingWorker,
    IngestionConfig,
)
from oracle.ingestion.file_discovery import FileFilter
from oracle.ingestion.entity_extraction import AsyncEntityExtractionPool
from oracle.ingestion.embedding import AsyncEmbeddingPool


class ComprehensiveTestResults:
    """Store comprehensive test results."""
    
    def __init__(self):
        self.service_health = {}
        self.file_discovery = {}
        self.document_parsing = {}
        self.chunking = {}
        self.entity_extraction = {}
        self.embedding_generation = {}
        self.qdrant_storage = {}
        self.throughput = {}
        self.data_quality = {}
        self.errors = []
        self.warnings = []
        
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "service_health": self.service_health,
            "file_discovery": self.file_discovery,
            "document_parsing": self.document_parsing,
            "chunking": self.chunking,
            "entity_extraction": self.entity_extraction,
            "embedding_generation": self.embedding_generation,
            "qdrant_storage": self.qdrant_storage,
            "throughput": self.throughput,
            "data_quality": self.data_quality,
            "errors": self.errors,
            "warnings": self.warnings,
        }


async def check_service_health(results: ComprehensiveTestResults) -> bool:
    """Check health of all services."""
    print("\n" + "=" * 80)
    print("SERVICE HEALTH CHECKS")
    print("=" * 80)
    
    import httpx
    
    services = {
        "GLiNER": "http://localhost:8001/health",
        "TEI": "http://localhost:7997/embed",
        "Qdrant": "http://localhost:16333/",
        "Neo4j": "http://localhost:17474",
    }
    
    all_healthy = True
    
    for service_name, url in services.items():
        try:
            if service_name == "TEI":
                # TEI doesn't have a health endpoint, test with embed
                response = httpx.post(
                    url,
                    json={"inputs": "test"},
                    timeout=5.0,
                )
                if response.status_code == 200:
                    results.service_health[service_name] = {
                        "status": "healthy",
                        "response_time": response.elapsed.total_seconds(),
                    }
                    print(f"✅ {service_name}: HEALTHY")
                else:
                    results.service_health[service_name] = {
                        "status": "unhealthy",
                        "error": f"Status code: {response.status_code}",
                    }
                    print(f"❌ {service_name}: UNHEALTHY")
                    all_healthy = False
            else:
                response = httpx.get(url, timeout=5.0)
                if response.status_code == 200:
                    results.service_health[service_name] = {
                        "status": "healthy",
                        "response_time": response.elapsed.total_seconds(),
                    }
                    print(f"✅ {service_name}: HEALTHY")
                else:
                    results.service_health[service_name] = {
                        "status": "unhealthy",
                        "error": f"Status code: {response.status_code}",
                    }
                    print(f"❌ {service_name}: UNHEALTHY")
                    all_healthy = False
        except Exception as e:
            results.service_health[service_name] = {
                "status": "unhealthy",
                "error": str(e),
            }
            print(f"❌ {service_name}: ERROR - {e}")
            all_healthy = False
    
    return all_healthy


async def test_file_discovery(
    config: IngestionConfig,
    results: ComprehensiveTestResults,
) -> List[str]:
    """Test file discovery."""
    print("\n" + "=" * 80)
    print("FILE DISCOVERY")
    print("=" * 80)
    
    start_time = time.time()
    
    try:
        discovery_worker = FileDiscoveryWorker(
            corpus_path=Path(config.discovery_root),
            file_filter=FileFilter.ALL,
            max_depth=config.discovery_max_depth,
            max_size_mb=100,
            include_patterns=config.discovery_patterns,
        )
        
        print(f"   Corpus path: {config.discovery_root}")
        print(f"   Patterns: {config.discovery_patterns}")
        print(f"   Max depth: {config.discovery_max_depth}")
        
        files = await discovery_worker.discover_files()
        
        discovery_time = time.time() - start_time
        
        results.file_discovery = {
            "files_found": len(files),
            "discovery_time_seconds": discovery_time,
            "files_per_second": len(files) / discovery_time if discovery_time > 0 else 0,
            "sample_files": files[:5],
        }
        
        print(f"✅ Found {len(files)} files in {discovery_time:.2f}s")
        print(f"   Throughput: {len(files) / discovery_time:.1f} files/sec")
        
        return files
    
    except Exception as e:
        results.file_discovery = {
            "error": str(e),
        }
        print(f"❌ File discovery failed: {e}")
        results.errors.append(f"File discovery: {e}")
        return []


async def test_document_parsing(
    files: List[str],
    config: IngestionConfig,
    results: ComprehensiveTestResults,
) -> List[Any]:
    """Test document parsing."""
    print("\n" + "=" * 80)
    print("DOCUMENT PARSING")
    print("=" * 80)
    
    start_time = time.time()
    
    try:
        parser = DocumentParser(config)
        
        parsed_documents = []
        parsing_errors = []
        
        for file_path in files:
            try:
                result = await parser.parse(file_path)
                if result.success:
                    parsed_documents.append(result)
                    print(f"✅ Parsed: {Path(file_path).name} ({result.char_count} chars)")
                else:
                    parsing_errors.append(f"{file_path}: {result.error}")
                    print(f"❌ Failed: {Path(file_path).name} - {result.error}")
            except Exception as e:
                parsing_errors.append(f"{file_path}: {e}")
                print(f"❌ Error: {Path(file_path).name} - {e}")
        
        parsing_time = time.time() - start_time
        
        results.document_parsing = {
            "total_files": len(files),
            "successful": len(parsed_documents),
            "failed": len(parsing_errors),
            "success_rate": len(parsed_documents) / len(files) if files else 0,
            "parsing_time_seconds": parsing_time,
            "files_per_second": len(parsed_documents) / parsing_time if parsing_time > 0 else 0,
            "errors": parsing_errors[:10],
        }
        
        print(f"\n📊 Results:")
        print(f"   Total files: {len(files)}")
        print(f"   Successful: {len(parsed_documents)}")
        print(f"   Failed: {len(parsing_errors)}")
        print(f"   Success rate: {len(parsed_documents) / len(files) * 100:.1f}%")
        print(f"   Throughput: {len(parsed_documents) / parsing_time:.1f} files/sec")
        
        if parsing_errors:
            print(f"\n⚠️  Errors: {len(parsing_errors)}")
            for error in parsing_errors[:5]:
                print(f"   - {error}")
        
        return parsed_documents
    
    except Exception as e:
        results.document_parsing = {
            "error": str(e),
        }
        print(f"❌ Document parsing failed: {e}")
        results.errors.append(f"Document parsing: {e}")
        return []


async def test_chunking(
    parsed_documents: List[Any],
    config: IngestionConfig,
    results: ComprehensiveTestResults,
) -> List[Any]:
    """Test chunking."""
    print("\n" + "=" * 80)
    print("CHUNKING")
    print("=" * 80)
    
    start_time = time.time()
    
    try:
        chunker = SemanticChunker(
            chunk_size=config.chunking_chunk_size,
            chunk_overlap=config.chunking_chunk_overlap,
            max_chunks=config.chunking_max_chunks,
        )
        
        all_chunks = []
        chunking_errors = []
        
        for doc in parsed_documents:
            try:
                chunks = await chunker.chunk(doc.text, document_id=doc.file_path)
                all_chunks.extend(chunks)
                print(f"✅ Chunked: {Path(doc.file_path).name} ({len(chunks)} chunks)")
            except Exception as e:
                chunking_errors.append(f"{doc.file_path}: {e}")
                print(f"❌ Error: {Path(doc.file_path).name} - {e}")
        
        chunking_time = time.time() - start_time
        
        results.chunking = {
            "total_documents": len(parsed_documents),
            "total_chunks": len(all_chunks),
            "chunks_per_document": len(all_chunks) / len(parsed_documents) if parsed_documents else 0,
            "chunking_time_seconds": chunking_time,
            "chunks_per_second": len(all_chunks) / chunking_time if chunking_time > 0 else 0,
            "errors": chunking_errors,
        }
        
        print(f"\n📊 Results:")
        print(f"   Total documents: {len(parsed_documents)}")
        print(f"   Total chunks: {len(all_chunks)}")
        print(f"   Chunks per document: {len(all_chunks) / len(parsed_documents):.1f}")
        print(f"   Throughput: {len(all_chunks) / chunking_time:.1f} chunks/sec")
        
        if chunking_errors:
            print(f"\n⚠️  Errors: {len(chunking_errors)}")
            for error in chunking_errors[:5]:
                print(f"   - {error}")
        
        return all_chunks
    
    except Exception as e:
        results.chunking = {
            "error": str(e),
        }
        print(f"❌ Chunking failed: {e}")
        results.errors.append(f"Chunking: {e}")
        return []


async def test_entity_extraction(
    chunks: List[Any],
    config: IngestionConfig,
    results: ComprehensiveTestResults,
) -> List[Any]:
    """Test entity extraction."""
    print("\n" + "=" * 80)
    print("ENTITY EXTRACTION (GLiNER on GPU)")
    print("=" * 80)
    
    start_time = time.time()
    
    try:
        entity_pool = AsyncEntityExtractionPool(
            max_workers=4,
            worker_config={
                "model_name": config.entity_extraction_model,
                "min_confidence": 0.5,
                "batch_size": config.entity_extraction_batch_size,
                "timeout_seconds": config.entity_extraction_timeout,
                "entity_types": config.entity_extraction_types,
            },
        )
        
        # Prepare chunks for batch processing
        chunk_texts = [(chunk.text, chunk.metadata.chunk_id) for chunk in chunks]
        
        # Use batch processing
        batch_results = await entity_pool.extract_batch(chunk_texts)
        
        all_entities = []
        extraction_errors = []
        
        for result in batch_results:
            if result.success:
                all_entities.extend(result.entities)
            else:
                extraction_errors.append(f"{result.chunk_id}: {result.error}")
        
        extraction_time = time.time() - start_time
        
        # Get entity stats
        entity_stats = entity_pool.worker.get_stats()
        
        results.entity_extraction = {
            "total_chunks": len(chunks),
            "total_entities": len(all_entities),
            "entities_per_chunk": len(all_entities) / len(chunks) if chunks else 0,
            "extraction_time_seconds": extraction_time,
            "chunks_per_second": len(chunks) / extraction_time if extraction_time > 0 else 0,
            "chunks_processed": entity_stats.chunks_processed,
            "chunks_failed": entity_stats.chunks_failed,
            "errors": extraction_errors[:10],
        }
        
        print(f"\n📊 Results:")
        print(f"   Total chunks: {len(chunks)}")
        print(f"   Total entities: {len(all_entities)}")
        print(f"   Entities per chunk: {len(all_entities) / len(chunks):.1f}")
        print(f"   Throughput: {len(chunks) / extraction_time:.1f} chunks/sec")
        print(f"   Chunks processed: {entity_stats.chunks_processed}")
        print(f"   Chunks failed: {entity_stats.chunks_failed}")
        
        # Group entities by type
        entity_types = {}
        for entity in all_entities:
            entity_type = entity.entity_type.value
            if entity_type not in entity_types:
                entity_types[entity_type] = 0
            entity_types[entity_type] += 1
        
        if entity_types:
            print(f"\n   Entity types:")
            for entity_type, count in sorted(entity_types.items(), key=lambda x: -x[1]):
                print(f"   - {entity_type}: {count}")
        
        if extraction_errors:
            print(f"\n⚠️  Errors: {len(extraction_errors)}")
            for error in extraction_errors[:5]:
                print(f"   - {error}")
        
        return all_entities
    
    except Exception as e:
        results.entity_extraction = {
            "error": str(e),
        }
        print(f"❌ Entity extraction failed: {e}")
        results.errors.append(f"Entity extraction: {e}")
        import traceback
        traceback.print_exc()
        return []


async def test_embedding_generation(
    chunks: List[Any],
    config: IngestionConfig,
    results: ComprehensiveTestResults,
) -> List[Any]:
    """Test embedding generation."""
    print("\n" + "=" * 80)
    print("EMBEDDING GENERATION (TEI)")
    print("=" * 80)
    
    start_time = time.time()
    
    try:
        embedding_pool = AsyncEmbeddingPool(
            max_workers=4,
            worker_config={
                "model_name": config.embedding_model,
                "embedding_dim": config.embedding_dim,
                "batch_size": config.embedding_batch_size,
                "tei_url": "http://localhost:7997",
                "qdrant_url": config.vector_store_url,
                "qdrant_collection": config.vector_store_collection,
            },
        )
        
        # Prepare chunks for batch processing
        chunk_data = [
            (chunk.text, chunk.metadata.chunk_id, {
                "file_path": chunk.metadata.source_document,
                "chunk_index": chunk.metadata.chunk_index,
                "text_length": len(chunk.text),
            })
            for chunk in chunks
        ]
        
        # Use batch processing
        batch_results = await embedding_pool.embed_batch(chunk_data)
        
        all_embeddings = []
        embedding_errors = []
        
        for result in batch_results:
            if result.success:
                all_embeddings.append(result)
            else:
                embedding_errors.append(f"{result.chunk_id}: {result.error}")
        
        embedding_time = time.time() - start_time
        
        # Get embedding stats
        embedding_stats = embedding_pool.worker.get_stats()
        
        results.embedding_generation = {
            "total_chunks": len(chunks),
            "successful_embeddings": len(all_embeddings),
            "failed_embeddings": len(embedding_errors),
            "success_rate": len(all_embeddings) / len(chunks) if chunks else 0,
            "embedding_time_seconds": embedding_time,
            "chunks_per_second": len(chunks) / embedding_time if embedding_time > 0 else 0,
            "chunks_embedded": embedding_stats.chunks_embedded,
            "chunks_failed": embedding_stats.chunks_failed,
            "errors": embedding_errors[:10],
        }
        
        print(f"\n📊 Results:")
        print(f"   Total chunks: {len(chunks)}")
        print(f"   Successful embeddings: {len(all_embeddings)}")
        print(f"   Failed embeddings: {len(embedding_errors)}")
        print(f"   Success rate: {len(all_embeddings) / len(chunks) * 100:.1f}%")
        print(f"   Throughput: {len(chunks) / embedding_time:.1f} chunks/sec")
        print(f"   Chunks embedded: {embedding_stats.chunks_embedded}")
        print(f"   Chunks failed: {embedding_stats.chunks_failed}")
        
        if embedding_errors:
            print(f"\n⚠️  Errors: {len(embedding_errors)}")
            for error in embedding_errors[:5]:
                print(f"   - {error}")
        
        return all_embeddings
    
    except Exception as e:
        results.embedding_generation = {
            "error": str(e),
        }
        print(f"❌ Embedding generation failed: {e}")
        results.errors.append(f"Embedding generation: {e}")
        import traceback
        traceback.print_exc()
        return []


async def test_qdrant_storage(
    config: IngestionConfig,
    results: ComprehensiveTestResults,
) -> bool:
    """Test Qdrant storage."""
    print("\n" + "=" * 80)
    print("QDRANT STORAGE VERIFICATION")
    print("=" * 80)
    
    try:
        import httpx
        
        # Get collection info
        response = httpx.get(
            f"{config.vector_store_url}/collections/{config.vector_store_collection}",
            timeout=5.0,
        )
        response.raise_for_status()
        collection_info = response.json()
        
        points_count = collection_info["result"]["points_count"]
        
        results.qdrant_storage = {
            "collection_name": config.vector_store_collection,
            "points_count": points_count,
            "status": "healthy",
        }
        
        print(f"✅ Collection: {config.vector_store_collection}")
        print(f"   Points in collection: {points_count}")
        
        return True
    
    except Exception as e:
        results.qdrant_storage = {
            "error": str(e),
        }
        print(f"❌ Qdrant storage verification failed: {e}")
        results.errors.append(f"Qdrant storage: {e}")
        return False


async def calculate_throughput(
    results: ComprehensiveTestResults,
) -> None:
    """Calculate overall throughput metrics."""
    print("\n" + "=" * 80)
    print("THROUGHPUT ANALYSIS")
    print("=" * 80)
    
    total_time = 0
    total_chunks = results.chunking.get("total_chunks", 0)
    
    if "parsing_time_seconds" in results.document_parsing:
        total_time += results.document_parsing["parsing_time_seconds"]
    if "chunking_time_seconds" in results.chunking:
        total_time += results.chunking["chunking_time_seconds"]
    if "extraction_time_seconds" in results.entity_extraction:
        total_time += results.entity_extraction["extraction_time_seconds"]
    if "embedding_time_seconds" in results.embedding_generation:
        total_time += results.embedding_generation["embedding_time_seconds"]
    
    results.throughput = {
        "total_time_seconds": total_time,
        "total_chunks": total_chunks,
        "overall_chunks_per_second": total_chunks / total_time if total_time > 0 else 0,
        "entity_extraction_chunks_per_second": results.entity_extraction.get("chunks_per_second", 0),
        "embedding_generation_chunks_per_second": results.embedding_generation.get("chunks_per_second", 0),
    }
    
    print(f"\n📊 Overall Throughput:")
    print(f"   Total time: {total_time:.2f}s")
    print(f"   Total chunks: {total_chunks}")
    print(f"   Overall throughput: {total_chunks / total_time:.1f} chunks/sec")
    print(f"   Entity extraction: {results.entity_extraction.get('chunks_per_second', 0):.1f} chunks/sec")
    print(f"   Embedding generation: {results.embedding_generation.get('chunks_per_second', 0):.1f} chunks/sec")


async def validate_data_quality(
    results: ComprehensiveTestResults,
) -> None:
    """Validate data quality."""
    print("\n" + "=" * 80)
    print("DATA QUALITY VALIDATION")
    print("=" * 80)
    
    # Check success rates
    parsing_success_rate = results.document_parsing.get("success_rate", 0)
    embedding_success_rate = results.embedding_generation.get("success_rate", 0)
    
    results.data_quality = {
        "parsing_success_rate": parsing_success_rate,
        "embedding_success_rate": embedding_success_rate,
        "entity_extraction_success_rate": 1.0 - (results.entity_extraction.get("chunks_failed", 0) / results.entity_extraction.get("total_chunks", 1)),
        "total_errors": len(results.errors),
        "total_warnings": len(results.warnings),
    }
    
    print(f"\n📊 Data Quality:")
    print(f"   Parsing success rate: {parsing_success_rate * 100:.1f}%")
    print(f"   Embedding success rate: {embedding_success_rate * 100:.1f}%")
    print(f"   Entity extraction success rate: {results.data_quality['entity_extraction_success_rate'] * 100:.1f}%")
    print(f"   Total errors: {len(results.errors)}")
    print(f"   Total warnings: {len(results.warnings)}")
    
    # Check if all success rates are above 95%
    all_above_95 = all([
        parsing_success_rate >= 0.95,
        embedding_success_rate >= 0.95,
        results.data_quality['entity_extraction_success_rate'] >= 0.95,
    ])
    
    if all_above_95:
        print(f"\n✅ All success rates above 95% - DATA QUALITY EXCELLENT")
    else:
        print(f"\n⚠️  Some success rates below 95% - DATA QUALITY NEEDS IMPROVEMENT")


async def run_comprehensive_test():
    """Run comprehensive end-to-end test."""
    print("=" * 80)
    print("COMPREHENSIVE END-TO-END TEST")
    print("ORACLE Ingestion Pipeline")
    print("=" * 80)
    
    results = ComprehensiveTestResults()
    
    # Initialize configuration
    config = IngestionConfig(
        discovery_root="test_corpus",
        discovery_patterns=["**/*.txt", "**/*.pdf", "**/*.md"],
        discovery_max_files=100,
        discovery_max_depth=10,
        chunking_strategy="semantic",
        chunking_chunk_size=512,
        chunking_chunk_overlap=64,
        chunking_max_chunks=10000,
        embedding_model="jinaai/jina-embeddings-v5-text-small-retrieval",
        embedding_dim=1024,
        embedding_batch_size=32,
        embedding_timeout=300,
        entity_extraction_model="urchade/gliner_multi-v2.1",
        entity_extraction_types=["person", "organization", "location", "event", "date"],
        entity_extraction_batch_size=128,
        entity_extraction_timeout=300,
        vector_store_url="http://localhost:16333",
        vector_store_collection="oracle_embeddings",
        vector_store_batch_size=100,
        vector_store_timeout=300,
    )
    
    # Step 1: Check service health
    services_healthy = await check_service_health(results)
    
    if not services_healthy:
        print("\n❌ Some services are unhealthy - aborting test")
        return False, results
    
    # Step 2: File discovery
    files = await test_file_discovery(config, results)
    
    if not files:
        print("\n❌ No files found - aborting test")
        return False, results
    
    # Step 3: Document parsing
    parsed_documents = await test_document_parsing(files, config, results)
    
    if not parsed_documents:
        print("\n❌ No documents parsed - aborting test")
        return False, results
    
    # Step 4: Chunking
    chunks = await test_chunking(parsed_documents, config, results)
    
    if not chunks:
        print("\n❌ No chunks created - aborting test")
        return False, results
    
    # Step 5: Entity extraction
    entities = await test_entity_extraction(chunks, config, results)
    
    # Step 6: Embedding generation
    embeddings = await test_embedding_generation(chunks, config, results)
    
    # Step 7: Qdrant storage verification
    qdrant_ok = await test_qdrant_storage(config, results)
    
    # Step 8: Calculate throughput
    await calculate_throughput(results)
    
    # Step 9: Validate data quality
    await validate_data_quality(results)
    
    # Final summary
    print("\n" + "=" * 80)
    print("FINAL SUMMARY")
    print("=" * 80)
    
    print(f"\n✅ Services Healthy: {services_healthy}")
    print(f"✅ Files Found: {len(files)}")
    print(f"✅ Documents Parsed: {len(parsed_documents)}")
    print(f"✅ Chunks Created: {len(chunks)}")
    print(f"✅ Entities Extracted: {len(entities)}")
    print(f"✅ Embeddings Generated: {len(embeddings)}")
    print(f"✅ Qdrant Storage: {qdrant_ok}")
    print(f"✅ Total Errors: {len(results.errors)}")
    
    # Determine overall success
    overall_success = (
        services_healthy and
        len(parsed_documents) > 0 and
        len(chunks) > 0 and
        len(embeddings) > 0 and
        qdrant_ok and
        len(results.errors) == 0
    )
    
    print(f"\n{'=' * 80}")
    if overall_success:
        print("✅ COMPREHENSIVE TEST PASSED")
    else:
        print("❌ COMPREHENSIVE TEST FAILED")
    print(f"{'=' * 80}")
    
    return overall_success, results


if __name__ == "__main__":
    success, results = asyncio.run(run_comprehensive_test())
    
    # Save results to JSON
    output_path = Path(__file__).parent / "comprehensive_test_results.json"
    with open(output_path, "w") as f:
        json.dump(results.to_dict(), f, indent=2)
    
    print(f"\n💾 Results saved to: {output_path}")
    
    sys.exit(0 if success else 1)
