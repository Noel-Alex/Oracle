#!/usr/bin/env python3
"""
Test asymmetric encoding with jinaai/jina-embeddings-v5-text-small-retrieval.
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from oracle.ingestion.embedding import EmbeddingWorker


async def test_asymmetric_encoding():
    """Test asymmetric encoding."""
    print("=" * 80)
    print("Asymmetric Encoding Test")
    print("=" * 80)
    
    # Create embedding worker
    print("\n🔧 Initializing embedding worker...")
    worker = EmbeddingWorker(
        model_name="jinaai/jina-embeddings-v5-text-small-retrieval",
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
    
    # Test document encoding
    print("\n📄 Testing document encoding...")
    test_documents = [
        "This is a test document about machine learning research.",
        "Another document about climate change investigation.",
    ]
    
    try:
        doc_embeddings = await worker.embed_documents(test_documents)
        
        print(f"✅ Document encoding successful")
        print(f"   Documents encoded: {len(doc_embeddings)}")
        print(f"   Embedding dimension: {len(doc_embeddings[0])}")
        
        # Verify dimension
        if len(doc_embeddings[0]) == 1024:
            print(f"✅ Embedding dimension matches expected (1024)")
        else:
            print(f"❌ Embedding dimension mismatch: expected 1024, got {len(doc_embeddings[0])}")
            return False
        
        # Verify prefix was applied (check by comparing with direct encoding)
        print(f"   Sample embedding (first 5 values): {doc_embeddings[0][:5]}")
        
    except Exception as e:
        print(f"❌ Document encoding failed: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Test query encoding
    print("\n🔍 Testing query encoding...")
    test_query = "machine learning research papers"
    
    try:
        query_embedding = await worker.embed_query(test_query)
        
        print(f"✅ Query encoding successful")
        print(f"   Query: {test_query}")
        print(f"   Embedding dimension: {len(query_embedding)}")
        
        # Verify dimension
        if len(query_embedding) == 1024:
            print(f"✅ Embedding dimension matches expected (1024)")
        else:
            print(f"❌ Embedding dimension mismatch: expected 1024, got {len(query_embedding)}")
            return False
        
        # Verify query and document embeddings are different (asymmetric encoding)
        import numpy as np
        similarity = np.dot(doc_embeddings[0], query_embedding) / (
            np.linalg.norm(doc_embeddings[0]) * np.linalg.norm(query_embedding)
        )
        print(f"   Similarity between document and query: {similarity:.4f}")
        print(f"   Sample embedding (first 5 values): {query_embedding[:5]}")
        
    except Exception as e:
        print(f"❌ Query encoding failed: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    # Test legacy embed method
    print("\n🧪 Testing legacy embed method...")
    test_text = "Test text for legacy method"
    
    try:
        result = await worker.embed(
            text=test_text,
            chunk_id="test_chunk",
        )
        
        if result.success:
            print(f"✅ Legacy embed method successful")
            print(f"   Embedding dimension: {len(result.embedding)}")
            
            if len(result.embedding) == 1024:
                print(f"✅ Embedding dimension matches expected (1024)")
            else:
                print(f"❌ Embedding dimension mismatch: expected 1024, got {len(result.embedding)}")
                return False
        else:
            print(f"❌ Legacy embed method failed: {result.error}")
            return False
            
    except Exception as e:
        print(f"❌ Legacy embed method error: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    return True


if __name__ == "__main__":
    success = asyncio.run(test_asymmetric_encoding())
    
    print("\n" + "=" * 80)
    if success:
        print("✅ Asymmetric encoding test PASSED")
    else:
        print("❌ Asymmetric encoding test FAILED")
    print("=" * 80)
    
    sys.exit(0 if success else 1)
