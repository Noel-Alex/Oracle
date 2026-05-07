#!/usr/bin/env python3
"""
Test TEI integration for embedding generation.
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from oracle.ingestion.embedding import EmbeddingWorker


async def test_tei_integration():
    """Test TEI integration."""
    print("=" * 80)
    print("TEI Integration Test")
    print("=" * 80)
    
    # Create embedding worker
    print("\n🔧 Initializing embedding worker...")
    worker = EmbeddingWorker(
        model_name="Qwen/Qwen3-Embedding-0.6B",
        embedding_dim=1024,
        batch_size=32,
        tei_url="http://localhost:7997",
    )
    
    print(f"✅ Embedding worker initialized")
    print(f"   Model: {worker.model_name}")
    print(f"   TEI URL: {worker.tei_url}")
    print(f"   TEI Available: {worker._tei_available}")
    
    if not worker._tei_available:
        print("❌ TEI server not available")
        return False
    
    # Test embedding generation
    print("\n🧪 Testing embedding generation...")
    test_text = "This is a test sentence for embedding generation."
    
    try:
        result = await worker.embed(
            text=test_text,
            chunk_id="test_chunk_1",
        )
        
        if result.success:
            print(f"✅ Embedding generated successfully")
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
            
            return True
        else:
            print(f"❌ Embedding generation failed: {result.error}")
            return False
            
    except Exception as e:
        print(f"❌ Error during embedding test: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    success = asyncio.run(test_tei_integration())
    
    print("\n" + "=" * 80)
    if success:
        print("✅ TEI integration test PASSED")
    else:
        print("❌ TEI integration test FAILED")
    print("=" * 80)
    
    sys.exit(0 if success else 1)
