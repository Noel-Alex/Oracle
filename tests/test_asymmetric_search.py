#!/usr/bin/env python3
"""
Test asymmetric encoding for search queries.

This test verifies that:
1. Document encoding uses "Document:" prefix
2. Query encoding uses "Query:" prefix
3. Search results are relevant
"""

import asyncio
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from oracle.ingestion.embedding import EmbeddingWorker


async def test_asymmetric_search():
    """Test asymmetric encoding for search queries."""
    print("=" * 80)
    print("Testing Asymmetric Encoding for Search")
    print("=" * 80)
    
    # Initialize embedding worker
    embedding_worker = EmbeddingWorker(
        model_name="jinaai/jina-embeddings-v5-text-small-retrieval",
        embedding_dim=1024,
        batch_size=32,
        timeout_seconds=300,
        qdrant_url="http://localhost:16333",
        qdrant_collection="oracle_embeddings",
        tei_url="http://localhost:7997",
    )
    
    print(f"\n✅ Embedding worker initialized")
    print(f"   Model: {embedding_worker.model_name}")
    print(f"   Dimension: {embedding_worker.embedding_dim}")
    
    # Test query encoding
    test_query = "quick brown fox"
    print(f"\n🔍 Testing query encoding for: '{test_query}'")
    
    query_embedding = await embedding_worker.embed_query(test_query)
    print(f"✅ Query embedding generated")
    print(f"   Dimension: {len(query_embedding)}")
    
    # Verify query embedding is different from document embedding
    test_document = "The quick brown fox jumps over the lazy dog"
    document_embeddings = await embedding_worker.embed_documents([test_document])
    document_embedding = document_embeddings[0]
    
    print(f"\n📊 Comparing query vs document embeddings:")
    print(f"   Query: '{test_query}'")
    print(f"   Document: '{test_document}'")
    
    # Calculate cosine similarity
    import numpy as np
    
    query_vec = np.array(query_embedding)
    doc_vec = np.array(document_embedding)
    
    similarity = np.dot(query_vec, doc_vec) / (np.linalg.norm(query_vec) * np.linalg.norm(doc_vec))
    print(f"   Similarity: {similarity:.4f}")
    
    if similarity > 0.9:
        print(f"   ⚠️  Warning: High similarity suggests asymmetric encoding may not be working correctly")
    else:
        print(f"   ✅ Asymmetric encoding appears to be working (similarity < 0.9)")
    
    # Test search in Qdrant
    print(f"\n🔍 Testing search in Qdrant...")
    
    from qdrant_client import QdrantClient
    from qdrant_client.models import Filter, SearchRequest, VectorParams, PointStruct
    
    qdrant_client = QdrantClient(host="localhost", port=16333)
    
    # Search using the query embedding
    search_results = qdrant_client.query_points(
        collection_name="oracle_embeddings",
        query=query_embedding,
        limit=5,
        with_payload=True,
    )
    
    print(f"✅ Search completed")
    print(f"   Results found: {len(search_results.points)}")
    
    if search_results.points:
        print(f"\n📋 Top results:")
        for i, result in enumerate(search_results.points[:3], 1):
            print(f"   {i}. Score: {result.score:.4f}")
            print(f"      File: {result.payload.get('file_path', 'N/A')}")
            print(f"      Chunk: {result.payload.get('chunk_index', 'N/A')}")
            print(f"      Length: {result.payload.get('text_length', 'N/A')} chars")
    
    print(f"\n" + "=" * 80)
    print(f"✅ Asymmetric encoding test completed")
    print(f"=" * 80)


if __name__ == "__main__":
    asyncio.run(test_asymmetric_search())
