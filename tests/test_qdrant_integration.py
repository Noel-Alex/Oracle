#!/usr/bin/env python3
"""
Test Qdrant integration for vector storage.
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from oracle.ingestion.embedding import EmbeddingWorker


async def test_qdrant_integration():
    """Test Qdrant integration."""
    print("=" * 80)
    print("Qdrant Integration Test")
    print("=" * 80)
    
    # Create embedding worker
    print("\n🔧 Initializing embedding worker...")
    worker = EmbeddingWorker(
        model_name="Qwen/Qwen3-Embedding-0.6B",
        embedding_dim=1024,
        batch_size=32,
        tei_url="http://localhost:7997",
        qdrant_url="http://localhost:16333",
        qdrant_collection="oracle_embeddings",
    )
    
    print(f"✅ Embedding worker initialized")
    print(f"   Model: {worker.model_name}")
    print(f"   TEI URL: {worker.tei_url}")
    print(f"   TEI Available: {worker._tei_available}")
    print(f"   Qdrant URL: {worker.qdrant_url}")
    print(f"   Qdrant Collection: {worker.qdrant_collection}")
    print(f"   Qdrant Available: {worker._qdrant_available}")
    
    if not worker._tei_available:
        print("❌ TEI server not available")
        return False
    
    if not worker._qdrant_available:
        print("❌ Qdrant server not available")
        return False
    
    # Test embedding generation and Qdrant storage
    print("\n🧪 Testing embedding generation and Qdrant storage...")
    test_text = "This is a test sentence for embedding generation and Qdrant storage."
    
    try:
        result = await worker.embed(
            text=test_text,
            chunk_id="test_chunk_1",
            metadata={
                "source": "test",
                "text_length": len(test_text),
            },
        )
        
        if result.success:
            print(f"✅ Embedding generated and stored successfully")
            print(f"   Chunk ID: {result.chunk_id}")
            print(f"   Embedding dimension: {len(result.embedding)}")
            print(f"   Time: {result.embedding_time_seconds:.4f}s")
            
            # Verify embedding dimension
            if len(result.embedding) == worker.embedding_dim:
                print(f"✅ Embedding dimension matches expected ({worker.embedding_dim})")
            else:
                print(f"❌ Embedding dimension mismatch: expected {worker.embedding_dim}, got {len(result.embedding)}")
                return False
            
            # Get stats
            stats = worker.get_stats()
            print(f"\n📊 Statistics:")
            print(f"   Total chunks: {stats.total_chunks}")
            print(f"   Chunks embedded: {stats.chunks_embedded}")
            print(f"   Chunks failed: {stats.chunks_failed}")
            print(f"   Total embeddings: {stats.total_embeddings}")
            print(f"   Total time: {stats.total_time_seconds:.4f}s")
            print(f"   Qdrant time: {stats.qdrant_time_seconds:.4f}s")
            
            # Verify Qdrant storage
            print(f"\n🔍 Verifying Qdrant storage...")
            import httpx
            # Add a small delay to allow Qdrant to index the point
            await asyncio.sleep(0.5)
            response = httpx.get(
                f"{worker.qdrant_url}/collections/{worker.qdrant_collection}",
                timeout=5.0,
            )
            response.raise_for_status()
            collection_info = response.json()
            
            points_count = collection_info["result"]["points_count"]
            print(f"   Points in collection: {points_count}")
            
            if points_count > 0:
                print(f"✅ Qdrant storage verified")
            else:
                print(f"❌ No points found in Qdrant collection")
                return False
            
            return True
        else:
            print(f"❌ Embedding generation failed: {result.error}")
            return False
            
    except Exception as e:
        print(f"❌ Error during Qdrant test: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    success = asyncio.run(test_qdrant_integration())
    
    print("\n" + "=" * 80)
    if success:
        print("✅ Qdrant integration test PASSED")
    else:
        print("❌ Qdrant integration test FAILED")
    print("=" * 80)
    
    sys.exit(0 if success else 1)
