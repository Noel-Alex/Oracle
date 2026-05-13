"""
ORACLE Vector Store Abstraction

Supports multiple backends:
- Qdrant (via qdrant-client SDK, not HTTP)
- ChromaDB (embedded, zero data loss)

Use ChromaDB: env ORACLE_VECTOR_STORE=chromadb
Use Qdrant:   env ORACLE_VECTOR_STORE=qdrant (default)
"""
import os, time, uuid, logging
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

# --- Backend detection ---
BACKEND = os.environ.get("ORACLE_VECTOR_STORE", "qdrant").lower()

if BACKEND == "chromadb":
    import chromadb
    CHROMA_AVAILABLE = True
else:
    from qdrant_client import QdrantClient
    from qdrant_client.models import PointStruct
    QDRANT_AVAILABLE = True


class VectorStore:
    """Abstract vector store supporting Qdrant and ChromaDB."""
    
    def __init__(
        self,
        url: str = "http://localhost:16333",
        collection_name: str = "oracle_embeddings",
        persist_dir: Optional[str] = None,
        embedding_dim: int = 256,
    ):
        self.collection_name = collection_name
        self.embedding_dim = embedding_dim
        self.backend = BACKEND
        
        if BACKEND == "chromadb":
            self._init_chroma(persist_dir)
        else:
            self._init_qdrant(url)
    
    def _init_qdrant(self, url: str):
        """Initialize Qdrant via SDK."""
        self.client = QdrantClient(url=url, timeout=60.0, check_compatibility=False)
        try:
            self.client.delete_collection(self.collection_name)
        except:
            pass
        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config={"size": self.embedding_dim, "distance": "Cosine"}
        )
        logger.info("qdrant_store_initialized", url=url)
    
    def _init_chroma(self, persist_dir: Optional[str]):
        """Initialize ChromaDB embedded store."""
        if persist_dir is None:
            persist_dir = os.path.join(os.path.dirname(__file__), "oracle_data", "chroma")
        self.persist_dir = persist_dir
        os.makedirs(persist_dir, exist_ok=True)
        
        self.client = chromadb.PersistentClient(path=persist_dir)
        try:
            self.client.delete_collection(self.collection_name)
        except:
            pass
        self.collection = self.client.create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"}
        )
        logger.info("chromadb_store_initialized", path=persist_dir)
    
    def upsert_batch(
        self,
        vectors: List[List[float]],
        ids: List[str],
        metadatas: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """Batch upsert vectors. Synchronous and atomic."""
        if not vectors:
            return True
        
        if self.backend == "chromadb":
            kwargs = {"ids": ids, "embeddings": vectors}
            if metadatas:
                kwargs["metadatas"] = metadatas
            self.collection.add(**kwargs)
        else:
            points = []
            for i in range(len(vectors)):
                meta = metadatas[i] if metadatas and i < len(metadatas) else {}
                points.append(PointStruct(
                    id=ids[i] if ids[i] else str(uuid.uuid4()),
                    vector=vectors[i],
                    payload=meta,
                ))
            self.client.upsert(
                collection_name=self.collection_name,
                points=points,
                wait=True,
            )
        return True
    
    def count(self) -> int:
        if self.backend == "chromadb":
            return self.collection.count()
        else:
            info = self.client.get_collection(self.collection_name)
            return info.points_count
    
    def query(self, query_embedding: List[float], n_results: int = 10) -> Dict[str, Any]:
        if self.backend == "chromadb":
            result = self.collection.query(
                query_embeddings=[query_embedding],
                n_results=n_results,
                include=["metadatas", "distances"],
            )
            return result
        else:
            result = self.client.query_points(
                collection_name=self.collection_name,
                query=query_embedding,
                limit=n_results,
                with_payload=True,
            )
            return result


def get_vector_store(**kwargs) -> VectorStore:
    """Factory: create vector store based on env var."""
    return VectorStore(**kwargs)


if __name__ == "__main__":
    import time, random, math
    
    store = get_vector_store()
    print(f"Backend: {store.backend}")
    
    N = 2948
    BATCH = 32
    
    start = time.time()
    vectors_batch = []
    ids_batch = []
    
    for i in range(N):
        v = [random.gauss(0, 1) for _ in range(256)]
        norm = math.sqrt(sum(x*x for x in v))
        v = [x/norm for x in v]
        vectors_batch.append(v)
        ids_batch.append(str(uuid.uuid5(uuid.NAMESPACE_DNS, f"test_doc_{i}")))
    
    store.upsert_batch(vectors_batch, ids_batch)
    count = store.count()
    elapsed = time.time() - start
    
    print(f"Wrote {N} vectors in {elapsed:.2f}s")
    print(f"Stored: {count}")
    print(f"Result: {'PASS' if count == N else 'FAIL - ' + str(N-count) + ' lost'}")
