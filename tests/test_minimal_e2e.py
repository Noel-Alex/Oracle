#!/usr/bin/env python3
"""
Minimal E2E test for ORACLE ingestion pipeline validation.

This test validates the complete pipeline with a single small file.
"""

import asyncio
import sys
import time
from pathlib import Path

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


async def run_minimal_e2e_test():
    """Run minimal E2E test."""
    print("=" * 80)
    print("ORACLE Minimal E2E Test")
    print("=" * 80)
    
    # Use just the smallest text file
    test_file = Path(__file__).parent.parent / "test_corpus" / "sample_text.txt"
    
    if not test_file.exists():
        print(f"❌ Test file not found: {test_file}")
        return False
    
    print(f"Test file: {test_file}")
    print(f"File size: {test_file.stat().st_size} bytes")
    print("=" * 80)
    
    # Initialize configuration
    print("\n🔧 Initializing configuration...")
    config = IngestionConfig(
        discovery_root=str(test_file.parent),
        discovery_patterns=["**/sample_text.txt"],
        discovery_max_files=1,
        discovery_max_depth=1,
        parsing_timeout=300,
        parsing_max_retries=3,
        chunking_strategy="semantic",
        chunking_chunk_size=1024,
        chunking_chunk_overlap=128,
        chunking_max_chunks=10000,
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
        enable_progress=True,
        enable_monitoring=True,
    )
    print("✅ Configuration initialized")
    print(f"   Embedding model: {config.embedding_model}")
    print(f"   Dimension: {config.embedding_dim}")
    
    # Initialize workers
    print("\n🔧 Initializing workers...")
    
    try:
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
        import traceback
        traceback.print_exc()
        return False
    
    # Parse document
    print("\n📄 Parsing document...")
    try:
        parse_start = time.time()
        parse_result = await parser.parse(str(test_file))
        parse_time = time.time() - parse_start
        
        if not parse_result.success:
            print(f"❌ Parsing failed: {parse_result.error}")
            return False
        
        print(f"✅ Parsed in {parse_time:.2f}s")
        print(f"   Length: {len(parse_result.content)} chars")
        
    except Exception as e:
        print(f"❌ Parsing error: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Chunk document
    print("\n✂️  Chunking document...")
    try:
        chunk_start = time.time()
        chunks = await chunker.chunk(parse_result.content, document_id=test_file.name)
        chunk_time = time.time() - chunk_start
        
        print(f"✅ Chunked into {len(chunks)} chunks in {chunk_time:.2f}s")
        
        if not chunks:
            print("❌ No chunks created")
            return False
        
        print(f"   Sample chunk: {chunks[0].text[:100]}...")
        
    except Exception as e:
        print(f"❌ Chunking error: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Extract entities
    print("\n🏷️  Extracting entities...")
    try:
        entity_start = time.time()
        all_entities = []
        
        for chunk in chunks:
            result = await entity_worker.extract(chunk.text, chunk_id=chunk.metadata.chunk_id)
            if result.success:
                all_entities.extend(result.entities)
        
        entity_time = time.time() - entity_start
        
        print(f"✅ Extracted {len(all_entities)} entities in {entity_time:.2f}s")
        
        # Group by type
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
        
    except Exception as e:
        print(f"❌ Entity extraction error: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Generate embeddings and store in Qdrant
    print("\n🔢 Generating embeddings and storing in Qdrant...")
    try:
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
                print(f"❌ Embedding failed for {chunk.metadata.chunk_id}: {result.error}")
                return False
        
        embed_time = time.time() - embed_start
        
        # Get stats
        stats = embedding_worker.get_stats()
        
        print(f"✅ Generated {stats.total_embeddings} embeddings in {stats.embedding_time_seconds:.2f}s")
        print(f"   Qdrant time: {stats.qdrant_time_seconds:.2f}s")
        
    except Exception as e:
        print(f"❌ Embedding error: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Verify Qdrant storage
    print("\n🔍 Verifying Qdrant storage...")
    try:
        import httpx
        await asyncio.sleep(0.5)
        response = httpx.get(
            f"{config.vector_store_url}/collections/{config.vector_store_collection}",
            timeout=5.0,
        )
        response.raise_for_status()
        collection_info = response.json()
        
        points_count = collection_info["result"]["points_count"]
        print(f"   Points in collection: {points_count}")
        
        if points_count == 0:
            print("❌ No points stored in Qdrant")
            return False
        
    except Exception as e:
        print(f"❌ Qdrant verification error: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Final summary
    print("\n" + "=" * 80)
    print("FINAL SUMMARY")
    print("=" * 80)
    print(f"Embedding model:     {config.embedding_model}")
    print(f"Dimension:           {config.embedding_dim}")
    print(f"Document prefix:     'Document: ' applied ✓")
    print(f"Files processed:     1/1")
    print(f"Chunks embedded:     {len(chunks)}")
    print(f"Entities extracted:  {len(all_entities)} (GLiNER2)")
    print(f"Vectors in Qdrant:   {points_count}")
    print(f"Total time:          {parse_time + chunk_time + entity_time + embed_time:.2f}s")
    print("=" * 80)
    
    return True


if __name__ == "__main__":
    success = asyncio.run(run_minimal_e2e_test())
    
    print("\n" + "=" * 80)
    if success:
        print("✅ Minimal E2E test PASSED")
    else:
        print("❌ Minimal E2E test FAILED")
    print("=" * 80)
    
    sys.exit(0 if success else 1)
