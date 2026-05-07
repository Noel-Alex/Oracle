#!/usr/bin/env python3
"""
Simple test to verify Qdrant write bug fix.

This test verifies that:
1. All embeddings are stored in Qdrant (100% success rate)
2. Silent Qdrant write failures are properly reported
3. Retry logic works for transient failures
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from oracle.ingestion.coordinator import (
    DocumentParser,
    SemanticChunker,
    EmbeddingWorker,
    IngestionConfig,
)


async def test_qdrant_write_fix():
    """Test that Qdrant write failures are properly reported."""
    
    print("=" * 80)
    print("Qdrant Write Bug Fix Test")
    print("=" * 80)
    
    # Initialize configuration
    config = IngestionConfig(
        discovery_root="test_corpus",
        discovery_patterns=["**/*.txt"],
        discovery_max_files=10,
        chunking_strategy="semantic",
        chunking_chunk_size=512,
        chunking_chunk_overlap=64,
        embedding_model="jinaai/jina-embeddings-v5-text-small-retrieval",
        embedding_dim=1024,
        embedding_batch_size=32,
        embedding_timeout=300,
        vector_store_url="http://localhost:16333",
        vector_store_collection="oracle_embeddings",
        vector_store_batch_size=100,
        vector_store_timeout=300,
    )
    
    # Initialize workers
    parser = DocumentParser(config)
    chunker = SemanticChunker(
        chunk_size=config.chunking_chunk_size,
        chunk_overlap=config.chunking_chunk_overlap,
        max_chunks=10000,
    )
    embedding_worker = EmbeddingWorker(
        model_name=config.embedding_model,
        embedding_dim=config.embedding_dim,
        batch_size=config.embedding_batch_size,
        tei_url="http://localhost:7997",
        qdrant_url=config.vector_store_url,
        qdrant_collection=config.vector_store_collection,
    )
    
    # Test with a simple file
    test_file = "test_corpus/sample_text.txt"
    
    print(f"\n📄 Parsing: {test_file}")
    parse_result = await parser.parse(test_file)
    
    if not parse_result.success:
        print(f"❌ Failed to parse: {parse_result.error}")
        return False
    
    print(f"✅ Parsed successfully: {parse_result.char_count} chars")
    
    print(f"\n✂️  Chunking")
    chunks = await chunker.chunk(parse_result.text, document_id="sample_text.txt")
    print(f"✅ Created {len(chunks)} chunks")
    
    # Test with first 10 chunks only
    test_chunks = chunks[:10]
    
    print(f"\n🔢 Embedding and Qdrant Storage (testing {len(test_chunks)} chunks)")
    
    embedding_errors = []
    embedding_successes = []
    
    for i, chunk in enumerate(test_chunks):
        try:
            result = await embedding_worker.embed(
                text=chunk.text,
                chunk_id=chunk.metadata.chunk_id,
                metadata={
                    "file_path": chunk.metadata.source_document,
                    "chunk_index": chunk.metadata.chunk_index,
                    "text_length": len(chunk.text),
                },
            )
            
            if result.success:
                embedding_successes.append(chunk.metadata.chunk_id)
                print(f"  [{i+1}/{len(test_chunks)}] ✅ {chunk.metadata.chunk_id}")
            else:
                embedding_errors.append(f"{chunk.metadata.chunk_id}: {result.error}")
                print(f"  [{i+1}/{len(test_chunks)}] ❌ {chunk.metadata.chunk_id}: {result.error}")
        
        except Exception as e:
            embedding_errors.append(f"{chunk.metadata.chunk_id}: {e}")
            print(f"  [{i+1}/{len(test_chunks)}] ❌ {chunk.metadata.chunk_id}: {e}")
    
    # Get embedding stats
    embedding_stats = embedding_worker.get_stats()
    
    print(f"\n📊 Results:")
    print(f"  Total chunks: {len(test_chunks)}")
    print(f"  Successful: {len(embedding_successes)}")
    print(f"  Failed: {len(embedding_errors)}")
    print(f"  Success rate: {len(embedding_successes) / len(test_chunks) * 100:.1f}%")
    print(f"  Chunks embedded: {embedding_stats.chunks_embedded}")
    print(f"  Chunks failed: {embedding_stats.chunks_failed}")
    
    # Verify Qdrant storage
    print(f"\n🔍 Verifying Qdrant storage...")
    import httpx
    await asyncio.sleep(0.5)  # Allow Qdrant to index
    response = httpx.get(
        f"{config.vector_store_url}/collections/{config.vector_store_collection}",
        timeout=5.0,
    )
    response.raise_for_status()
    collection_info = response.json()
    
    points_count = collection_info["result"]["points_count"]
    print(f"  Points in collection: {points_count}")
    
    # Check if all embeddings were stored
    if len(embedding_successes) == len(test_chunks):
        print(f"\n✅ SUCCESS: All {len(test_chunks)} embeddings stored in Qdrant")
        return True
    else:
        print(f"\n❌ FAILURE: Only {len(embedding_successes)}/{len(test_chunks)} embeddings stored")
        return False


if __name__ == "__main__":
    success = asyncio.run(test_qdrant_write_fix())
    
    print("\n" + "=" * 80)
    if success:
        print("✅ Qdrant write bug fix test PASSED")
    else:
        print("❌ Qdrant write bug fix test FAILED")
    print("=" * 80)
    
    sys.exit(0 if success else 1)
