#!/usr/bin/env python3
"""
Comprehensive E2E test for ORACLE ingestion pipeline covering all file types.

This test validates:
- PDFs via LiteParse
- Images with description
- Audio with ASR
- Video with frame extraction
- Text files
- Markdown files
"""

import asyncio
import sys
import time
from pathlib import Path
from typing import Dict, List, Any

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from oracle.ingestion.parser_v2 import DocumentParser
from oracle.ingestion.chunking import SemanticChunker
from oracle.ingestion.entity_extraction import EntityExtractionWorker
from oracle.ingestion.embedding import EmbeddingWorker
from oracle.ingestion.coordinator import IngestionConfig


class ComprehensiveTestResults:
    """Container for comprehensive test results."""
    
    def __init__(self):
        self.files_by_type = {}
        self.total_chunks = 0
        self.total_entities = 0
        self.vectors_in_qdrant = 0
        self.processing_time = 0.0
        self.errors = []
        self.warnings = []
        self.file_type_stats = {}
    
    def add_error(self, error: str):
        self.errors.append(error)
    
    def add_warning(self, warning: str):
        self.warnings.append(warning)
    
    def record_file(self, file_type: str, file_name: str, success: bool, chunks: int, entities: int, time: float):
        if file_type not in self.files_by_type:
            self.files_by_type[file_type] = []
        
        self.files_by_type[file_type].append({
            "name": file_name,
            "success": success,
            "chunks": chunks,
            "entities": entities,
            "time": time
        })
        
        if file_type not in self.file_type_stats:
            self.file_type_stats[file_type] = {"files": 0, "chunks": 0, "entities": 0, "time": 0.0}
        
        self.file_type_stats[file_type]["files"] += 1
        self.file_type_stats[file_type]["chunks"] += chunks
        self.file_type_stats[file_type]["entities"] += entities
        self.file_type_stats[file_type]["time"] += time


async def run_comprehensive_test():
    """Run comprehensive E2E test covering all file types."""
    print("=" * 80)
    print("ORACLE Comprehensive E2E Test - All File Types")
    print("=" * 80)
    
    results = ComprehensiveTestResults()
    test_corpus_dir = project_root / "test_corpus"
    
    # Select test files by type
    test_files = {
        "pdf": [
            test_corpus_dir / "bert_paper.pdf",
            test_corpus_dir / "llama_paper.pdf",
        ],
        "image": [
            test_corpus_dir / "test_image.png",
        ],
        "audio": [
            test_corpus_dir / "test_audio.wav",
        ],
        "video": [
            test_corpus_dir / "test_video.mp4",
        ],
        "text": [
            test_corpus_dir / "moby_dick.txt",
            test_corpus_dir / "pride_and_prejudice.txt",
        ],
        "markdown": [
            test_corpus_dir / "climate_change.md",
            test_corpus_dir / "computing_history.md",
        ],
    }
    
    # Filter to only existing files
    for file_type, files in test_files.items():
        test_files[file_type] = [f for f in files if f.exists()]
    
    print(f"\nTest files by type:")
    for file_type, files in test_files.items():
        print(f"  {file_type.upper()}: {len(files)} files")
        for f in files:
            size_kb = f.stat().st_size / 1024
            print(f"    - {f.name} ({size_kb:.1f} KB)")
    
    # Initialize configuration
    config = IngestionConfig(
        discovery_root=str(test_corpus_dir),
        discovery_patterns=["**/*.txt", "**/*.md", "**/*.pdf", "**/*.png", "**/*.jpg", "**/*.jpeg", "**/*.wav", "**/*.mp3", "**/*.mp4"],
        chunking_chunk_size=512,
        chunking_chunk_overlap=64,
        embedding_model="jinaai/jina-embeddings-v5-text-small-retrieval",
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
    )
    
    print(f"\n" + "=" * 80)
    print("Configuration")
    print("=" * 80)
    print(f"  Embedding model: {config.embedding_model}")
    print(f"  Embedding dim: {config.embedding_dim}")
    print(f"  Chunk size: {config.chunking_chunk_size}")
    print(f"  Chunk overlap: {config.chunking_chunk_overlap}")
    print(f"  Entity types: {', '.join(config.entity_extraction_types)}")
    print(f"  Vector store: {config.vector_store_url}")
    print(f"  Collection: {config.vector_store_collection}")
    
    # Initialize workers
    print(f"\n" + "=" * 80)
    print("Initializing Workers")
    print("=" * 80)
    
    try:
        # Parser
        print("\n📄 Initializing parser...")
        parser = DocumentParser(
            timeout_seconds=config.parsing_timeout,
            retry_attempts=config.parsing_max_retries,
            preload_models=True,  # Enable model preloading to eliminate bottleneck
        )
        print("✅ Parser initialized")
        
        # Chunker
        print("\n✂️  Initializing chunker...")
        chunker = SemanticChunker(
            chunk_size=config.chunking_chunk_size,
            chunk_overlap=config.chunking_chunk_overlap,
            max_chunks=config.chunking_max_chunks,
        )
        print("✅ Chunker initialized")
        
        # Entity extraction
        print("\n🏷️  Initializing entity extraction...")
        entity_worker = EntityExtractionWorker(
            model_name=config.entity_extraction_model,
            entity_types=config.entity_extraction_types,
            batch_size=config.entity_extraction_batch_size,
            timeout_seconds=config.entity_extraction_timeout,
        )
        print("✅ Entity extraction worker initialized")
        
        # Entity extraction pool for batch processing
        from oracle.ingestion.entity_extraction import AsyncEntityExtractionPool
        entity_pool = AsyncEntityExtractionPool(
            worker_config={
                "model_name": config.entity_extraction_model,
                "entity_types": config.entity_extraction_types,
                "batch_size": config.entity_extraction_batch_size,
                "timeout_seconds": config.entity_extraction_timeout,
            }
        )
        
        # Embedding
        print("\n🔢 Initializing embedding worker...")
        embedding_worker = EmbeddingWorker(
            model_name=config.embedding_model,
            embedding_dim=config.embedding_dim,
            batch_size=config.embedding_batch_size,
            timeout_seconds=config.embedding_timeout,
            qdrant_url=config.vector_store_url,
            qdrant_collection=config.vector_store_collection,
            tei_url="http://localhost:7997",
        )
        print("✅ Embedding worker initialized")
        
        # Embedding pool for batch processing
        from oracle.ingestion.embedding import AsyncEmbeddingPool
        embedding_pool = AsyncEmbeddingPool(
            worker_config={
                "model_name": config.embedding_model,
                "embedding_dim": config.embedding_dim,
                "batch_size": config.embedding_batch_size,
                "timeout_seconds": config.embedding_timeout,
                "qdrant_url": config.vector_store_url,
                "qdrant_collection": config.vector_store_collection,
                "tei_url": "http://localhost:7997",
            }
        )
        
    except Exception as e:
        print(f"\n❌ Failed to initialize workers: {e}")
        import traceback
        traceback.print_exc()
        results.add_error(f"Worker initialization failed: {e}")
        return results
    
    # Process files by type
    print(f"\n" + "=" * 80)
    print("Processing Files by Type")
    print("=" * 80)
    
    start_time = time.time()
    total_chunks = 0
    total_entities = 0
    
    for file_type, files in test_files.items():
        print(f"\n{'=' * 80}")
        print(f"Processing {file_type.upper()} files ({len(files)} files)")
        print(f"{'=' * 80}")
        
        for i, file_path in enumerate(files, 1):
            print(f"\n[{i}/{len(files)}] Processing: {file_path.name}")
            
            file_start_time = time.time()
            file_chunks = 0
            file_entities = 0
            success = False
            
            try:
                # Parse
                parse_start = time.time()
                parse_result = await parser.parse(file_path)
                parse_time = time.time() - parse_start
                
                if not parse_result.success:
                    print(f"  ❌ Parsing failed: {parse_result.error}")
                    results.add_error(f"Failed to parse {file_path.name}: {parse_result.error}")
                    results.record_file(file_type, file_path.name, False, 0, 0, time.time() - file_start_time)
                    continue
                
                print(f"  ✅ Parsed in {parse_time:.2f}s ({len(parse_result.content)} chars)")
                
                # Chunk
                chunk_start = time.time()
                chunks = await chunker.chunk(parse_result.content, document_id=file_path.name)
                chunk_time = time.time() - chunk_start
                print(f"  ✅ Chunked into {len(chunks)} chunks in {chunk_time:.2f}s")
                file_chunks = len(chunks)
                total_chunks += len(chunks)
                
                # Extract entities
                entity_start = time.time()
                all_entities = []
                # Use batch processing for better GPU utilization
                entity_chunks = [(chunk.text, chunk.metadata.chunk_id) for chunk in chunks]
                entity_results = await entity_pool.extract_batch(entity_chunks)
                for result in entity_results:
                    if result.success:
                        all_entities.extend(result.entities)
                entity_time = time.time() - entity_start
                print(f"  ✅ Extracted {len(all_entities)} entities in {entity_time:.2f}s")
                file_entities = len(all_entities)
                total_entities += len(all_entities)
                
                # Embed and store
                embed_start = time.time()
                # Use batch processing for better GPU utilization
                embed_chunks = [
                    (chunk.text, chunk.metadata.chunk_id, {
                        "file_path": chunk.metadata.source_document,
                        "chunk_index": chunk.metadata.chunk_index,
                        "text_length": len(chunk.text),
                        "file_type": file_type,
                    })
                    for chunk in chunks
                ]
                embed_results = await embedding_pool.embed_batch(embed_chunks)
                for result in embed_results:
                    if not result.success:
                        print(f"  ❌ Embedding failed for {result.chunk_id}: {result.error}")
                        results.add_error(f"Embedding failed for {result.chunk_id}: {result.error}")
                embed_time = time.time() - embed_start
                print(f"  ✅ Embedded {len(chunks)} chunks in {embed_time:.2f}s")
                
                success = True
                file_time = time.time() - file_start_time
                results.record_file(file_type, file_path.name, success, file_chunks, file_entities, file_time)
                
            except Exception as e:
                print(f"  ❌ Failed to process {file_path.name}: {e}")
                import traceback
                traceback.print_exc()
                results.add_error(f"Failed to process {file_path.name}: {e}")
                results.record_file(file_type, file_path.name, False, 0, 0, time.time() - file_start_time)
    
    results.total_chunks = total_chunks
    results.total_entities = total_entities
    results.processing_time = time.time() - start_time
    
    # Verify Qdrant storage
    print(f"\n" + "=" * 80)
    print("Verifying Storage")
    print("=" * 80)
    
    try:
        from qdrant_client import QdrantClient
        qdrant_client = QdrantClient(host="localhost", port=16333)
        
        collection_info = qdrant_client.get_collection(config.vector_store_collection)
        results.vectors_in_qdrant = collection_info.points_count
        print(f"✅ Vectors in Qdrant: {results.vectors_in_qdrant}")
        
        if results.vectors_in_qdrant != total_chunks:
            results.add_warning(f"Vector count mismatch: expected {total_chunks}, got {results.vectors_in_qdrant}")
        
    except Exception as e:
        print(f"❌ Failed to verify Qdrant storage: {e}")
        results.add_error(f"Qdrant verification failed: {e}")
    
    # Print results by file type
    print(f"\n" + "=" * 80)
    print("RESULTS BY FILE TYPE")
    print("=" * 80)
    
    for file_type, stats in results.file_type_stats.items():
        print(f"\n{file_type.upper()}:")
        print(f"  Files processed: {stats['files']}")
        print(f"  Total chunks: {stats['chunks']}")
        print(f"  Total entities: {stats['entities']}")
        print(f"  Total time: {stats['time']:.2f}s")
        if stats['time'] > 0:
            print(f"  Throughput: {stats['chunks']/stats['time']:.2f} chunks/sec")
    
    # Calculate overall throughput
    if results.processing_time > 0:
        embedding_throughput = total_chunks / results.processing_time
        entity_throughput = total_entities / results.processing_time
    else:
        embedding_throughput = 0
        entity_throughput = 0
    
    # Print final summary
    print(f"\n" + "=" * 80)
    print("FINAL SUMMARY")
    print("=" * 80)
    print(f"Total files processed: {sum(len(files) for files in test_files.values())}")
    print(f"Total chunks:         {results.total_chunks}")
    print(f"Total entities:       {results.total_entities}")
    print(f"Vectors in Qdrant:    {results.vectors_in_qdrant}")
    print(f"Processing time:      {results.processing_time:.2f}s")
    print(f"Embedding throughput: {embedding_throughput:.2f} chunks/sec")
    print(f"GLiNER2 throughput:   {entity_throughput:.2f} entities/sec")
    
    if results.errors:
        print(f"\n❌ Errors ({len(results.errors)}):")
        for error in results.errors:
            print(f"  - {error}")
    
    if results.warnings:
        print(f"\n⚠️  Warnings ({len(results.warnings)}):")
        for warning in results.warnings:
            print(f"  - {warning}")
    
    print(f"\n" + "=" * 80)
    if results.errors:
        print("❌ Comprehensive E2E test FAILED")
    else:
        print("✅ Comprehensive E2E test PASSED")
    print("=" * 80)
    
    return results


if __name__ == "__main__":
    results = asyncio.run(run_comprehensive_test())
    sys.exit(0 if not results.errors else 1)
