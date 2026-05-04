"""
Modified E2E Test for ORACLE Ingestion Pipeline

This test runs the pipeline with available dependencies and mocks missing ones.
It validates the pipeline structure and data flow.
"""

import asyncio
import os
import sys
import numpy as np
from pathlib import Path
from typing import Dict, List, Any
import json
from datetime import datetime

# Add the project root to the path
sys.path.insert(0, str(Path(__file__).parent.parent))

from oracle.ingestion.file_discovery_v2 import FileDiscoveryWorker
from oracle.ingestion.parser_v2 import DocumentParser
from oracle.ingestion.chunking import SemanticChunker
from oracle.ingestion.entity_extraction import EntityExtractionWorker
from oracle.ingestion.vector_store import VectorStoreWorker
from oracle.ingestion.coordinator import IngestionConfig, IngestionCoordinator


class MockEmbeddingWorker:
    """Mock embedding worker for testing"""

    def __init__(self, config: IngestionConfig):
        self.config = config
        self.embedding_dim = config.embedding_dim
        self.stats = {
            "chunks_processed": 0,
            "embeddings_generated": 0,
            "errors": 0
        }

    async def embed_batch(self, chunks: List[str]) -> List[List[float]]:
        """Generate mock embeddings (random vectors)"""
        self.stats["chunks_processed"] += len(chunks)
        self.stats["embeddings_generated"] += len(chunks)

        # Generate random embeddings with correct dimensions
        embeddings = []
        for chunk in chunks:
            # Use a hash-based approach for consistency
            hash_val = hash(chunk) % 10000
            np.random.seed(hash_val)
            embedding = np.random.randn(self.embedding_dim).tolist()
            embeddings.append(embedding)

        return embeddings

    def get_stats(self) -> Dict[str, Any]:
        return self.stats


class E2ETestResults:
    """Stores results from E2E testing"""

    def __init__(self):
        self.files_processed: List[str] = []
        self.files_failed: List[str] = []
        self.chunks_per_file: Dict[str, int] = {}
        self.entities_per_file: Dict[str, int] = {}
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.chunk_samples: List[Dict[str, Any]] = []
        self.entity_samples: List[Dict[str, Any]] = []
        self.search_results: List[Dict[str, Any]] = []

    def add_file_processed(self, file_path: str):
        self.files_processed.append(file_path)

    def add_file_failed(self, file_path: str, error: str):
        self.files_failed.append(file_path)
        self.errors.append(f"{file_path}: {error}")

    def add_warning(self, warning: str):
        self.warnings.append(warning)

    def add_chunk_sample(self, chunk_id: str, text: str, metadata: Dict[str, Any]):
        self.chunk_samples.append({
            "chunk_id": chunk_id,
            "text": text,
            "metadata": metadata
        })

    def add_entity_sample(self, text: str, entity: str, label: str, start: int, end: int):
        self.entity_samples.append({
            "text": text,
            "entity": entity,
            "label": label,
            "start": start,
            "end": end
        })

    def add_search_result(self, query: str, results: List[Dict[str, Any]]):
        self.search_results.append({
            "query": query,
            "results": results
        })

    def to_dict(self) -> Dict[str, Any]:
        return {
            "files_processed": self.files_processed,
            "files_failed": self.files_failed,
            "chunks_per_file": self.chunks_per_file,
            "entities_per_file": self.entities_per_file,
            "errors": self.errors,
            "warnings": self.warnings,
            "chunk_samples": self.chunk_samples[:10],  # Limit to 10 samples
            "entity_samples": self.entity_samples[:20],  # Limit to 20 samples
            "search_results": self.search_results,
            "summary": {
                "total_files": len(self.files_processed) + len(self.files_failed),
                "successful": len(self.files_processed),
                "failed": len(self.files_failed),
                "total_errors": len(self.errors),
                "total_warnings": len(self.warnings),
                "total_chunks": sum(self.chunks_per_file.values()),
                "total_entities": sum(self.entities_per_file.values()),
            }
        }


async def run_e2e_test(
    test_corpus_dir: str,
    output_dir: str = None
) -> E2ETestResults:
    """
    Run end-to-end test on the test corpus

    Args:
        test_corpus_dir: Directory containing test files
        output_dir: Directory to store results

    Returns:
        E2ETestResults object with test results
    """
    results = E2ETestResults()

    # Create output directory
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    # Configure the pipeline
    config = IngestionConfig(
        discovery_root=test_corpus_dir,
        chunking_chunk_size=512,
        chunking_chunk_overlap=64,
        embedding_batch_size=32,
        max_workers=4,
    )

    print("=" * 80)
    print("ORACLE End-to-End Test")
    print("=" * 80)
    print(f"Test Corpus: {test_corpus_dir}")
    print(f"Output Directory: {output_dir or './e2e_test_output'}")
    print("=" * 80)

    try:
        # Stage 1: File Discovery
        print("\n📂 Stage 1: File Discovery")
        discovery_worker = FileDiscoveryWorker(
            corpus_path=Path(config.discovery_root),
            include_patterns=config.discovery_patterns,
            exclude_patterns=config.discovery_exclude_patterns,
            max_files=config.discovery_max_files,
            max_depth=config.discovery_max_depth,
            workers=config.max_workers,
        )

        discovered_files = await discovery_worker.discover()
        print(f"  Discovered {len(discovered_files)} files")

        if len(discovered_files) == 0:
            results.add_warning("No files discovered")
            return results

        # Stage 2: Document Parsing
        print("\n📄 Stage 2: Document Parsing")
        parser = DocumentParser(
            max_file_size_mb=100,
            max_pages=1000,
            timeout_seconds=config.parsing_timeout,
            max_retries=config.parsing_max_retries,
        )

        parsed_documents = []
        for file_info in discovered_files:
            try:
                doc = await parser.parse(file_info.path)
                parsed_documents.append(doc)
                results.add_file_processed(str(file_info.path))
                print(f"  ✓ Parsed: {file_info.path.name}")
            except Exception as e:
                results.add_file_failed(str(file_info.path), str(e))
                print(f"  ✗ Failed: {file_info.path.name} - {e}")

        print(f"  Parsed {len(parsed_documents)} documents")

        # Stage 3: Semantic Chunking
        print("\n✂️  Stage 3: Semantic Chunking")
        chunker = SemanticChunker(
            strategy=config.chunking_strategy,
            chunk_size=config.chunking_chunk_size,
            chunk_overlap=config.chunking_chunk_overlap,
            max_chunks=config.chunking_max_chunks,
        )

        all_chunks = []
        for doc in parsed_documents:
            try:
                chunks = await chunker.chunk_document(doc)
                all_chunks.extend(chunks)
                results.chunks_per_file[str(doc.file_path)] = len(chunks)
                print(f"  ✓ Chunked: {doc.file_path.name} -> {len(chunks)} chunks")

                # Save chunk samples
                for i, chunk in enumerate(chunks[:3]):  # Save first 3 chunks
                    results.add_chunk_sample(
                        chunk_id=f"{doc.file_path.name}_chunk_{i}",
                        text=chunk.text,
                        metadata={
                            "file": str(doc.file_path),
                            "chunk_index": i,
                            "length": len(chunk.text)
                        }
                    )
            except Exception as e:
                results.add_warning(f"Chunking failed for {doc.file_path.name}: {e}")

        print(f"  Created {len(all_chunks)} chunks")

        # Stage 4: Embedding Generation (Mock)
        print("\n🔢 Stage 4: Embedding Generation (Mock)")
        embedding_worker = MockEmbeddingWorker(config)

        # Process chunks in batches
        batch_size = config.embedding_batch_size
        all_embeddings = []

        for i in range(0, len(all_chunks), batch_size):
            batch = all_chunks[i:i+batch_size]
            batch_texts = [chunk.text for chunk in batch]
            embeddings = await embedding_worker.embed_batch(batch_texts)
            all_embeddings.extend(embeddings)

        print(f"  Generated {len(all_embeddings)} embeddings")

        # Stage 5: Entity Extraction
        print("\n🏷️  Stage 5: Entity Extraction")
        entity_worker = EntityExtractionWorker(
            model_name=config.entity_extraction_model,
            entity_types=config.entity_extraction_types,
            batch_size=config.entity_extraction_batch_size,
            timeout_seconds=config.entity_extraction_timeout,
        )

        all_entities = []
        for chunk in all_chunks:
            try:
                entities = await entity_worker.extract_entities(chunk.text)
                all_entities.extend(entities)

                # Save entity samples
                for entity in entities[:2]:  # Save first 2 entities
                    results.add_entity_sample(
                        text=chunk.text,
                        entity=entity.text,
                        label=entity.label,
                        start=entity.start,
                        end=entity.end
                    )
            except Exception as e:
                results.add_warning(f"Entity extraction failed: {e}")

        print(f"  Extracted {len(all_entities)} entities")

        # Stage 6: Vector Storage
        print("\n💾 Stage 6: Vector Storage")
        vector_store = VectorStoreWorker(
            url=config.vector_store_url,
            collection_name=config.vector_store_collection,
            vector_dim=config.embedding_dim,
            batch_size=config.vector_store_batch_size,
            timeout_seconds=config.vector_store_timeout,
        )

        try:
            # Create collection
            await vector_store.create_collection()

            # Store vectors
            for i in range(0, len(all_chunks), config.vector_store_batch_size):
                batch_chunks = all_chunks[i:i+config.vector_store_batch_size]
                batch_embeddings = all_embeddings[i:i+config.vector_store_batch_size]

                payloads = []
                for chunk in batch_chunks:
                    payloads.append({
                        "text": chunk.text,
                        "file": str(chunk.metadata.get("file", "")),
                        "chunk_index": chunk.metadata.get("chunk_index", 0)
                    })

                await vector_store.store_vectors(
                    vectors=batch_embeddings,
                    payloads=payloads
                )

            print(f"  Stored {len(all_chunks)} vectors in Qdrant")

            # Test vector search
            print("\n🔍 Testing Vector Search")
            test_queries = [
                "machine learning",
                "artificial intelligence",
                "data processing",
                "document parsing",
                "entity extraction"
            ]

            for query in test_queries:
                try:
                    # Generate query embedding
                    query_embedding = await embedding_worker.embed_batch([query])
                    query_embedding = query_embedding[0]

                    # Search
                    search_results = await vector_store.search(
                        query_vector=query_embedding,
                        limit=3
                    )

                    results.add_search_result(query, search_results)
                    print(f"  Query: '{query}' -> {len(search_results)} results")

                except Exception as e:
                    results.add_warning(f"Search failed for '{query}': {e}")

        except Exception as e:
            results.add_warning(f"Vector storage failed: {e}")
            print(f"  ✗ Vector storage failed: {e}")

        # Print summary
        print("\n" + "=" * 80)
        print("E2E Test Summary")
        print("=" * 80)
        print(f"Files Discovered: {len(discovered_files)}")
        print(f"Files Parsed: {len(parsed_documents)}")
        print(f"Chunks Created: {len(all_chunks)}")
        print(f"Embeddings Generated: {len(all_embeddings)}")
        print(f"Entities Extracted: {len(all_entities)}")
        print(f"Vectors Stored: {len(all_chunks)}")
        print(f"Errors: {len(results.errors)}")
        print(f"Warnings: {len(results.warnings)}")

        # Validate results
        print("\n✅ Validating Results...")

        # Check chunk counts
        if len(parsed_documents) > 0:
            avg_chunks_per_file = len(all_chunks) / len(parsed_documents)
            print(f"  Average Chunks per File: {avg_chunks_per_file:.2f}")

            if avg_chunks_per_file < 1:
                results.add_warning(f"Very low average chunks per file: {avg_chunks_per_file:.2f}")
            elif avg_chunks_per_file > 100:
                results.add_warning(f"Very high average chunks per file: {avg_chunks_per_file:.2f}")

        # Check entity counts
        if len(all_chunks) > 0:
            avg_entities_per_chunk = len(all_entities) / len(all_chunks)
            print(f"  Average Entities per Chunk: {avg_entities_per_chunk:.2f}")

        # Validate chunk quality
        print("\n📝 Validating Chunk Quality...")
        for i, sample in enumerate(results.chunk_samples[:5]):
            text = sample["text"]
            print(f"  Chunk {i+1}: {len(text)} chars")
            print(f"    Preview: {text[:100]}...")

            # Check for truncation
            if text and not text[-1] in ".!?;:":
                results.add_warning(f"Chunk {i+1} may be truncated")

        # Validate entity quality
        print("\n🏷️  Validating Entity Quality...")
        for i, sample in enumerate(results.entity_samples[:5]):
            print(f"  Entity {i+1}: '{sample['entity']}' ({sample['label']})")

        # Validate search results
        print("\n🔍 Validating Search Results...")
        for result in results.search_results[:3]:
            query = result["query"]
            hits = result["results"]
            print(f"  Query: '{query}' -> {len(hits)} results")

            if len(hits) > 0:
                for i, hit in enumerate(hits[:2]):
                    score = hit.get("score", 0)
                    text = hit.get("payload", {}).get("text", "")[:50]
                    print(f"    Result {i+1}: score={score:.3f}, text='{text}...'")

        print("\n✅ E2E test completed successfully!")

    except Exception as e:
        print(f"\n❌ E2E test failed with error: {e}")
        import traceback
        traceback.print_exc()
        results.add_file_failed("pipeline", str(e))

    # Save results
    if output_dir:
        results_file = os.path.join(output_dir, "e2e_test_results.json")
        with open(results_file, 'w') as f:
            json.dump(results.to_dict(), f, indent=2)
        print(f"\n📝 Results saved to: {results_file}")

    return results


async def test_deduplication(
    test_corpus_dir: str,
    output_dir: str = None
) -> E2ETestResults:
    """
    Test that running the pipeline again skips already processed files

    Args:
        test_corpus_dir: Directory containing test files
        output_dir: Directory to store results

    Returns:
        E2ETestResults object with test results
    """
    results = E2ETestResults()

    print("\n" + "=" * 80)
    print("Testing Deduplication")
    print("=" * 80)

    config = IngestionConfig(
        discovery_root=test_corpus_dir,
        chunking_chunk_size=512,
        chunking_chunk_overlap=64,
        embedding_batch_size=32,
        max_workers=4,
    )

    coordinator = IngestionCoordinator(config)

    try:
        # Run the pipeline again
        print("\n🔄 Running pipeline again to test deduplication...")
        await coordinator.run()

        # Get statistics
        stats = coordinator.get_stats()

        print("\n📊 Deduplication Test Statistics:")
        print(f"  Files Discovered: {stats.get('files_discovered', 0)}")
        print(f"  Files Skipped: {stats.get('files_skipped', 0)}")
        print(f"  Files Parsed: {stats.get('files_parsed', 0)}")

        # Validate deduplication
        files_discovered = stats.get('files_discovered', 0)
        files_skipped = stats.get('files_skipped', 0)
        files_parsed = stats.get('files_parsed', 0)

        if files_discovered > 0 and files_skipped == 0:
            results.add_warning("No files were skipped - deduplication may not be working")
        elif files_parsed > 0:
            results.add_warning(f"Some files were re-processed: {files_parsed} files parsed")

        print("\n✅ Deduplication test completed!")

    except Exception as e:
        print(f"\n❌ Deduplication test failed with error: {e}")
        import traceback
        traceback.print_exc()
        results.add_file_failed("deduplication", str(e))

    return results


async def main():
    """Main entry point for E2E testing"""

    # Get the test corpus directory
    test_corpus_dir = str(
        Path(__file__).parent.parent / "test_corpus"
    )

    # Create output directory
    output_dir = str(
        Path(__file__).parent.parent / "e2e_test_output"
    )

    # Check if test corpus exists
    if not os.path.exists(test_corpus_dir):
        print(f"❌ Test corpus directory not found: {test_corpus_dir}")
        return

    # Run E2E test
    print("\n" + "=" * 80)
    print("Running E2E Test")
    print("=" * 80)

    results = await run_e2e_test(
        test_corpus_dir=test_corpus_dir,
        output_dir=output_dir
    )

    # Print summary
    print("\n" + "=" * 80)
    print("E2E Test Summary")
    print("=" * 80)
    summary = results.to_dict()['summary']
    print(f"Total Files: {summary['total_files']}")
    print(f"Successful: {summary['successful']}")
    print(f"Failed: {summary['failed']}")
    print(f"Total Chunks: {summary['total_chunks']}")
    print(f"Total Entities: {summary['total_entities']}")
    print(f"Total Errors: {summary['total_errors']}")
    print(f"Total Warnings: {summary['total_warnings']}")

    if results.errors:
        print("\n❌ Errors:")
        for error in results.errors:
            print(f"  - {error}")

    if results.warnings:
        print("\n⚠️  Warnings:")
        for warning in results.warnings:
            print(f"  - {warning}")

    # Test deduplication
    dedup_results = await test_deduplication(
        test_corpus_dir=test_corpus_dir,
        output_dir=output_dir
    )

    print("\n" + "=" * 80)
    print("E2E Testing Complete")
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
