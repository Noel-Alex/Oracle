#!/usr/bin/env python3
"""
Comprehensive E2E test for ORACLE ingestion pipeline with all file types.

This test covers:
- File discovery
- Document parsing (text, markdown, PDF, DOCX)
- Semantic chunking
- Entity extraction
- Embedding generation
- Qdrant storage
"""

import asyncio
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Any, Optional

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


@dataclass
class TestResults:
    """Results of the E2E test."""
    total_files: int = 0
    files_processed: int = 0
    files_failed: int = 0
    total_chunks: int = 0
    total_entities: int = 0
    total_embeddings: int = 0
    total_time_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    file_stats: Dict[str, Dict[str, Any]] = field(default_factory=dict)


async def run_full_pipeline_test(
    test_corpus_dir: str,
    output_dir: str,
) -> TestResults:
    """
    Run the full pipeline E2E test.
    
    Args:
        test_corpus_dir: Directory containing test files
        output_dir: Directory for output files
        
    Returns:
        Test results
    """
    results = TestResults()
    start_time = time.time()
    
    print("=" * 80)
    print("ORACLE Full Pipeline E2E Test")
    print("=" * 80)
    print(f"Test Corpus: {test_corpus_dir}")
    print(f"Output Directory: {output_dir}")
    print(f"Start Time: {time.strftime('%Y-%m-%dT%H:%M:%S')}")
    print("=" * 80)
    
    # Create output directory
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    
    # Initialize configuration
    print("\n🔧 Initializing configuration...")
    config = IngestionConfig(
        discovery_root=test_corpus_dir,
        discovery_patterns=["**/*"],
        discovery_max_files=1000,
        discovery_max_depth=10,
        parsing_timeout=300,
        parsing_max_retries=3,
        chunking_strategy="semantic",
        chunking_chunk_size=1024,  # Increased for agent investigation
        chunking_chunk_overlap=128,  # Increased overlap for better context
        chunking_max_chunks=10000,
        embedding_model="Qwen/Qwen3-Embedding-0.6B",
        embedding_dim=1024,
        embedding_batch_size=32,
        embedding_timeout=300,
        entity_extraction_model="urchade/gliner_multi-v2.1",
        entity_extraction_types=["person", "organization", "location", "event", "date"],
        entity_extraction_batch_size=32,
        entity_extraction_timeout=300,
        vector_store_url="http://localhost:16333",
        vector_store_collection="oracle_embeddings",
        vector_store_batch_size=100,
        vector_store_timeout=300,
        max_workers=4,
        enable_progress=True,
        enable_monitoring=True,
    )
    print("✅ Configuration initialized")
    
    # Initialize workers
    print("\n🔧 Initializing workers...")
    
    try:
        discovery_worker = FileDiscoveryWorker(
            corpus_path=Path(test_corpus_dir),
            max_depth=config.discovery_max_depth,
            max_files=config.discovery_max_files,
        )
        parser = DocumentParser(config)
        chunker = SemanticChunker(
            chunk_size=config.chunking_chunk_size,
            chunk_overlap=config.chunking_chunk_overlap,
            max_chunks=config.chunking_max_chunks,
        )
        entity_worker = EntityExtractionWorker(
            model_name=config.entity_extraction_model,
            min_confidence=0.5,
            batch_size=config.entity_extraction_batch_size,
            timeout_seconds=config.entity_extraction_timeout,
            entity_types=config.entity_extraction_types,
        )
        embedding_worker = EmbeddingWorker(
            model_name=config.embedding_model,
            embedding_dim=config.embedding_dim,
            batch_size=config.embedding_batch_size,
            tei_url="http://localhost:7997",
            qdrant_url=config.vector_store_url,
            qdrant_collection=config.vector_store_collection,
        )
        
        print("✅ All workers initialized successfully")
    except Exception as e:
        print(f"❌ Failed to initialize workers: {e}")
        results.errors.append(f"Worker initialization failed: {e}")
        return results
    
    # Stage 1: File Discovery
    print("\n📁 Stage 1: File Discovery")
    print("-" * 80)
    
    try:
        discovered_files = await discovery_worker.discover_files()
        results.total_files = len(discovered_files)
        
        print(f"✅ Discovered {len(discovered_files)} files")
        
        # Group by file type
        file_types = {}
        for file_info in discovered_files:
            file_type = file_info.file_type
            if file_type not in file_types:
                file_types[file_type] = []
            file_types[file_type].append(file_info.path)
        
        for file_type, files in file_types.items():
            print(f"   {file_type} files: {len(files)}")
            for file_path in files[:3]:  # Show first 3 files
                print(f"   - {Path(file_path).name} ({file_type})")
            if len(files) > 3:
                print(f"   ... and {len(files) - 3} more")
        
    except Exception as e:
        print(f"❌ File discovery failed: {e}")
        results.errors.append(f"File discovery failed: {e}")
        return results
    
    # Stage 2: Document Parsing
    print("\n📄 Stage 2: Document Parsing")
    print("-" * 80)
    
    parsed_documents = {}
    parsing_errors = []
    
    for file_info in discovered_files:
        file_path = file_info.path
        file_type = file_info.file_type
        
        try:
            parse_start = time.time()
            result = await parser.parse(file_path)
            parse_time = time.time() - parse_start
            
            if result.success:
                parsed_documents[file_path] = result
                print(f"✅ Parsed {Path(file_path).name} in {parse_time:.2f}s")
                print(f"   Length: {result.char_count} chars")
                if result.page_count:
                    print(f"   Pages: {result.page_count}")
            else:
                print(f"❌ Failed to parse {Path(file_path).name}: {result.error}")
                parsing_errors.append(f"{file_path}: {result.error}")
                
        except Exception as e:
            print(f"❌ Error parsing {Path(file_path).name}: {e}")
            parsing_errors.append(f"{file_path}: {e}")
    
    results.files_processed = len(parsed_documents)
    results.files_failed = len(parsing_errors)
    
    if parsing_errors:
        results.errors.extend(parsing_errors)
    
    print(f"\n   Total parsing time: {sum(r.parse_time for r in parsed_documents.values()):.2f}s")
    print(f"   Average parsing time: {sum(r.parse_time for r in parsed_documents.values()) / len(parsed_documents) if parsed_documents else 0:.2f}s")
    
    # Stage 3: Semantic Chunking
    print("\n✂️  Stage 3: Semantic Chunking")
    print("-" * 80)
    
    all_chunks = []
    chunking_errors = []
    
    for file_path, parse_result in parsed_documents.items():
        try:
            chunk_start = time.time()
            chunks = chunker.chunk(parse_result.text, file_id=Path(file_path).name)
            chunk_time = time.time() - chunk_start
            
            all_chunks.extend(chunks)
            print(f"✅ Chunked {Path(file_path).name} into {len(chunks)} chunks in {chunk_time:.2f}s")
            
            if chunks:
                print(f"   Sample chunk: {chunks[0].text[:100]}...")
            
        except Exception as e:
            print(f"❌ Error chunking {Path(file_path).name}: {e}")
            chunking_errors.append(f"{file_path}: {e}")
    
    results.total_chunks = len(all_chunks)
    
    if chunking_errors:
        results.errors.extend(chunking_errors)
    
    print(f"\n   Total chunking time: {sum(r.chunking_time for r in parsed_documents.values()):.2f}s")
    print(f"   Total chunks created: {len(all_chunks)}")
    print(f"   Average chunks per file: {len(all_chunks) / len(parsed_documents) if parsed_documents else 0:.1f}")
    
    # Stage 4: Entity Extraction
    print("\n🏷️  Stage 4: Entity Extraction")
    print("-" * 80)
    
    all_entities = []
    entity_extraction_errors = []
    
    for chunk in all_chunks:
        try:
            entity_start = time.time()
            result = entity_worker.extract_entities(chunk.text, chunk_id=chunk.chunk_id)
            entity_time = time.time() - entity_start
            
            if result.success:
                all_entities.extend(result.entities)
            else:
                entity_extraction_errors.append(f"{chunk.chunk_id}: {result.error}")
                
        except Exception as e:
            entity_extraction_errors.append(f"{chunk.chunk_id}: {e}")
    
    if entity_extraction_errors:
        results.errors.extend(entity_extraction_errors)
    
    print(f"\n   Total entity extraction time: {sum(r.extraction_time for r in parsed_documents.values()):.2f}s")
    print(f"   Total entities extracted: {len(all_entities)}")
    print(f"   Average entities per file: {len(all_entities) / len(parsed_documents) if parsed_documents else 0:.1f}")
    
    # Group entities by type
    entity_types = {}
    for entity in all_entities:
        entity_type = entity.entity_type.value
        if entity_type not in entity_types:
            entity_types[entity_type] = 0
        entity_types[entity_type] += 1
    
    if entity_types:
        print(f"   Entity types:")
        for entity_type, count in sorted(entity_types.items(), key=lambda x: -x[1]):
            print(f"   - {entity_type}: {count}")
    
    # Stage 5: Embedding Generation and Qdrant Storage
    print("\n🔢 Stage 5: Embedding Generation and Qdrant Storage")
    print("-" * 80)
    
    embedding_errors = []
    
    for chunk in all_chunks:
        try:
            embed_start = time.time()
            result = await embedding_worker.embed(
                text=chunk.text,
                chunk_id=chunk.chunk_id,
                metadata={
                    "file_path": chunk.file_id,
                    "chunk_index": chunk.chunk_index,
                    "text_length": len(chunk.text),
                },
            )
            embed_time = time.time() - embed_start
            
            if not result.success:
                embedding_errors.append(f"{chunk.chunk_id}: {result.error}")
                
        except Exception as e:
            embedding_errors.append(f"{chunk.chunk_id}: {e}")
    
    if embedding_errors:
        results.errors.extend(embedding_errors)
    
    # Get embedding stats
    embedding_stats = embedding_worker.get_stats()
    results.total_embeddings = embedding_stats.total_embeddings
    
    print(f"\n   Total embedding time: {embedding_stats.embedding_time_seconds:.2f}s")
    print(f"   Total Qdrant time: {embedding_stats.qdrant_time_seconds:.2f}s")
    print(f"   Total embeddings created: {embedding_stats.total_embeddings}")
    print(f"   Chunks embedded: {embedding_stats.chunks_embedded}")
    print(f"   Chunks failed: {embedding_stats.chunks_failed}")
    
    # Final summary
    results.total_time_seconds = time.time() - start_time
    
    print("\n" + "=" * 80)
    print("FINAL SUMMARY")
    print("=" * 80)
    print(f"Files Processed: {results.files_processed}/{results.total_files}")
    print(f"Total Chunks: {results.total_chunks}")
    print(f"Total Entities: {len(all_entities)}")
    print(f"Total Embeddings: {results.total_embeddings}")
    print(f"Total Time: {results.total_time_seconds:.2f}s")
    print(f"Errors: {len(results.errors)}")
    
    if results.files_processed > 0:
        print(f"\nAverage per file:")
        print(f"  - Chunks: {results.total_chunks / results.files_processed:.1f}")
        print(f"  - Entities: {len(all_entities) / results.files_processed:.1f}")
        print(f"  - Time: {results.total_time_seconds / results.files_processed:.2f}s")
    
    print(f"\nPerformance:")
    print(f"  - Files per second: {results.files_processed / results.total_time_seconds:.2f}")
    print(f"  - Chunks per second: {results.total_chunks / results.total_time_seconds:.2f}")
    print(f"  - Entities per second: {len(all_entities) / results.total_time_seconds:.2f}")
    print(f"  - Embeddings per second: {results.total_embeddings / results.total_time_seconds:.2f}")
    
    # Save results
    results_path = Path(output_dir) / "full_pipeline_results.json"
    with open(results_path, "w") as f:
        json.dump({
            "total_files": results.total_files,
            "files_processed": results.files_processed,
            "files_failed": results.files_failed,
            "total_chunks": results.total_chunks,
            "total_entities": len(all_entities),
            "total_embeddings": results.total_embeddings,
            "total_time_seconds": results.total_time_seconds,
            "errors": results.errors,
            "file_stats": results.file_stats,
        }, f, indent=2)
    
    print(f"\n💾 Results saved to: {results_path}")
    
    return results


if __name__ == "__main__":
    # Get paths
    test_corpus_dir = Path(__file__).parent.parent / "test_corpus"
    output_dir = Path(__file__).parent / "full_pipeline_test_output"
    
    # Run test
    results = asyncio.run(run_full_pipeline_test(
        str(test_corpus_dir),
        str(output_dir),
    ))
    
    # Exit with appropriate code
    success = results.files_processed > 0 and len(results.errors) == 0
    sys.exit(0 if success else 1)
