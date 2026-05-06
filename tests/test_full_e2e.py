#!/usr/bin/env python3
"""
Full E2E test for ORACLE ingestion pipeline validation.

This test validates the complete pipeline with all test files.
"""

import asyncio
import sys
import time
from pathlib import Path
from typing import Dict, List, Any

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from oracle.ingestion.file_discovery_v2 import FileDiscoveryWorker
from oracle.ingestion.parser_v2 import DocumentParser
from oracle.ingestion.chunking import SemanticChunker
from oracle.ingestion.entity_extraction import EntityExtractionWorker
from oracle.ingestion.embedding import EmbeddingWorker
from oracle.ingestion.vector_store import VectorStoreWorker
from oracle.ingestion.coordinator import IngestionConfig


class E2ETestResults:
    """Container for E2E test results."""
    
    def __init__(self):
        self.files_processed = 0
        self.total_chunks = 0
        self.total_entities = 0
        self.vectors_in_qdrant = 0
        self.entities_in_neo4j = 0
        self.ledger_complete = 0
        self.processing_time = 0.0
        self.errors = []
        self.warnings = []
    
    def add_error(self, error: str):
        self.errors.append(error)
    
    def add_warning(self, warning: str):
        self.warnings.append(warning)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "files_processed": self.files_processed,
            "total_chunks": self.total_chunks,
            "total_entities": self.total_entities,
            "vectors_in_qdrant": self.vectors_in_qdrant,
            "entities_in_neo4j": self.entities_in_neo4j,
            "ledger_complete": self.ledger_complete,
            "processing_time": self.processing_time,
            "errors": self.errors,
            "warnings": self.warnings,
        }


async def run_full_e2e_test():
    """Run full E2E test on all test files."""
    print("=" * 80)
    print("ORACLE Full E2E Test")
    print("=" * 80)
    
    results = E2ETestResults()
    test_corpus_dir = project_root / "test_corpus"
    
    print(f"\nTest corpus directory: {test_corpus_dir}")
    print(f"Test files available:")
    
    # List test files
    test_files = list(test_corpus_dir.glob("*"))
    for f in sorted(test_files):
        if f.is_file():
            size_kb = f.stat().st_size / 1024
            print(f"  - {f.name} ({size_kb:.1f} KB)")
    
    # Initialize configuration
    config = IngestionConfig(
        discovery_root=str(test_corpus_dir),
        discovery_patterns=["**/*.txt", "**/*.md", "**/*.pdf"],  # Include all file types
        chunking_chunk_size=1024,
        chunking_chunk_overlap=128,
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
        # File discovery - use simple glob for now
        print("\n📁 Discovering files...")
        discovered_files = []
        for pattern in config.discovery_patterns:
            pattern_path = pattern.replace("**/", "")
            for file_path in test_corpus_dir.glob(pattern_path):
                if file_path.is_file():
                    discovered_files.append(file_path)
        
        # Remove duplicates
        discovered_files = list(set(discovered_files))
        print(f"✅ Discovered {len(discovered_files)} files")
        results.files_processed = len(discovered_files)
        
        # Parser
        print("\n📄 Initializing parser...")
        parser = DocumentParser(
            timeout_seconds=config.parsing_timeout,
            retry_attempts=config.parsing_max_retries,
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
        
        # Vector store
        print("\n🗄️  Initializing vector store...")
        vector_store = VectorStoreWorker(
            qdrant_url=config.vector_store_url,
            collection_name=config.vector_store_collection,
            batch_size=config.vector_store_batch_size,
            timeout_seconds=config.vector_store_timeout,
        )
        print("✅ Vector store initialized")
        
    except Exception as e:
        print(f"\n❌ Failed to initialize workers: {e}")
        import traceback
        traceback.print_exc()
        results.add_error(f"Worker initialization failed: {e}")
        return results
    
    # Process files
    print(f"\n" + "=" * 80)
    print("Processing Files")
    print("=" * 80)
    
    start_time = time.time()
    total_chunks = 0
    total_entities = 0
    
    for i, file_path in enumerate(discovered_files, 1):
        print(f"\n[{i}/{len(discovered_files)}] Processing: {file_path.name}")
        
        try:
            # Parse
            parse_start = time.time()
            parse_result = await parser.parse(file_path)
            parse_time = time.time() - parse_start
            print(f"  ✅ Parsed in {parse_time:.2f}s ({len(parse_result.content)} chars)")
            
            # Chunk
            chunk_start = time.time()
            chunks = await chunker.chunk(parse_result.content, document_id=file_path.name)
            chunk_time = time.time() - chunk_start
            print(f"  ✅ Chunked into {len(chunks)} chunks in {chunk_time:.2f}s")
            total_chunks += len(chunks)
            
            # Extract entities
            entity_start = time.time()
            all_entities = []
            for chunk in chunks:
                result = await entity_worker.extract(chunk.text, chunk_id=chunk.metadata.chunk_id)
                if result.success:
                    all_entities.extend(result.entities)
            entity_time = time.time() - entity_start
            print(f"  ✅ Extracted {len(all_entities)} entities in {entity_time:.2f}s")
            total_entities += len(all_entities)
            
            # Embed and store
            embed_start = time.time()
            for chunk in chunks:
                result = await embedding_worker.embed(
                    text=chunk.text,
                    chunk_id=chunk.metadata.chunk_id,
                    metadata={
                        "file_path": chunk.metadata.source_document,
                        "chunk_index": chunk.metadata.chunk_index,
                        "text_length": len(chunk.text),
                    },
                )
                if not result.success:
                    print(f"  ❌ Embedding failed for {chunk.metadata.chunk_id}: {result.error}")
                    results.add_error(f"Embedding failed for {chunk.metadata.chunk_id}: {result.error}")
            embed_time = time.time() - embed_start
            print(f"  ✅ Embedded {len(chunks)} chunks in {embed_time:.2f}s")
            
        except Exception as e:
            print(f"  ❌ Failed to process {file_path.name}: {e}")
            import traceback
            traceback.print_exc()
            results.add_error(f"Failed to process {file_path.name}: {e}")
    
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
    
    # Calculate throughput
    if results.processing_time > 0:
        embedding_throughput = total_chunks / results.processing_time
        entity_throughput = total_entities / results.processing_time
    else:
        embedding_throughput = 0
        entity_throughput = 0
    
    # Print results
    print(f"\n" + "=" * 80)
    print("FINAL RESULTS")
    print("=" * 80)
    print(f"Files processed:      {results.files_processed}/{len(discovered_files)}")
    print(f"Total chunks:         {results.total_chunks}")
    print(f"Total entities:       {results.total_entities}")
    print(f"Vectors in Qdrant:    {results.vectors_in_qdrant}")
    print(f"Entities in Neo4j:    {results.entities_in_neo4j}")
    print(f"Ledger complete:      {results.ledger_complete} files marked done")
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
        print("❌ Full E2E test FAILED")
    else:
        print("✅ Full E2E test PASSED")
    print("=" * 80)
    
    return results


if __name__ == "__main__":
    results = asyncio.run(run_full_e2e_test())
    sys.exit(0 if not results.errors else 1)
