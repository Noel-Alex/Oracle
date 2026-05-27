"""
ORACLE Comprehensive Throughput Test

This test measures end-to-end throughput for the entire pipeline
with all files in test_corpus to establish a performance baseline.
"""

import asyncio
import time
import sys
from pathlib import Path
from typing import Dict, Any, List
import structlog

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from dotenv import load_dotenv
load_dotenv(project_root / ".env")

from oracle.ingestion.coordinator import IngestionCoordinator, IngestionConfig

logger = structlog.get_logger()


class ComprehensiveThroughputTest:
    """
    Comprehensive throughput test for the entire pipeline.

    Features:
    - End-to-end throughput measurement
    - Stage-level throughput measurement
    - Performance baseline establishment
    - Bottleneck identification
    """

    def __init__(self, test_corpus_dir: str):
        """
        Initialize comprehensive throughput test.

        Args:
            test_corpus_dir: Path to test corpus directory
        """
        self.test_corpus_dir = test_corpus_dir
        self.results = {}

    async def run_test(self) -> Dict[str, Any]:
        """
        Run comprehensive throughput test.

        Returns:
            Test results dictionary
        """
        logger.info(
            "starting_comprehensive_throughput_test",
            test_corpus_dir=self.test_corpus_dir,
        )

        # Create configuration
        config = IngestionConfig(
            discovery_root=self.test_corpus_dir,
            discovery_patterns=["**/*.txt", "**/*.md", "**/*.pdf", "**/*.docx"],
            discovery_exclude_patterns=["**/.git/**", "**/node_modules/**"],
            discovery_max_files=10000,
            discovery_max_depth=10,
            # Parsing config
            parsing_timeout=300,
            parsing_max_retries=3,
            # Chunking config
            chunking_strategy="semantic",
            chunking_chunk_size=512,
            chunking_chunk_overlap=64,
            chunking_max_chunks=1000,
            # Embedding config
            embedding_model="jinaai/jina-embeddings-v5-text-small-retrieval",
            embedding_dim=1024,
            embedding_batch_size=32,
            embedding_timeout=300,
            # Entity extraction config
            entity_extraction_model="knowledgator/gliner-bi-base-v2.0",
            entity_extraction_types=["person", "organization", "location", "event", "date"],
            entity_extraction_batch_size=32,
            entity_extraction_timeout=300,
            # Vector store config
            vector_store_url="http://localhost:16333",
            vector_store_collection="oracle_test_embeddings",
            vector_store_batch_size=100,
            vector_store_timeout=300,
            # Performance config
            max_workers=4,
            # Progress config
            enable_progress=True,
            enable_monitoring=True,
        )

        # Create coordinator
        coordinator = IngestionCoordinator(config)

        # Run ingestion
        start_time = time.time()

        try:
            stats = await coordinator.run()
        except Exception as e:
            logger.error("ingestion_failed", error=str(e))
            raise

        end_time = time.time()
        total_time = end_time - start_time

        # Calculate throughput
        results = {
            "test_corpus_dir": self.test_corpus_dir,
            "total_time_seconds": total_time,
            "total_files": stats.total_files,
            "files_per_second": stats.total_files / total_time if total_time > 0 else 0,
            "total_chunks": stats.chunks_embedded,
            "chunks_per_second": stats.chunks_embedded / total_time if total_time > 0 else 0,
            "total_entities": stats.entities_extracted,
            "entities_per_second": stats.entities_extracted / total_time if total_time > 0 else 0,
            "parsing": {
                "time_seconds": stats.parsing_time_seconds,
                "files_parsed": stats.files_parsed,
                "files_per_second": stats.files_parsed / stats.parsing_time_seconds if stats.parsing_time_seconds > 0 else 0,
            },
            "chunking": {
                "time_seconds": stats.chunking_time_seconds,
                "documents_chunked": stats.documents_chunked,
                "documents_per_second": stats.documents_chunked / stats.chunking_time_seconds if stats.chunking_time_seconds > 0 else 0,
            },
            "entity_extraction": {
                "time_seconds": stats.entity_extraction_time_seconds,
                "entities_extracted": stats.entities_extracted,
                "chunks_available": stats.chunks_created,
                "chunks_per_second": stats.chunks_created / stats.entity_extraction_time_seconds if stats.entity_extraction_time_seconds > 0 else 0,
            },
            "embedding": {
                "time_seconds": stats.embedding_time_seconds,
                "chunks_embedded": stats.chunks_embedded,
                "chunks_per_second": stats.chunks_embedded / stats.embedding_time_seconds if stats.embedding_time_seconds > 0 else 0,
            },
            "vector_storage": {
                "time_seconds": stats.vector_storage_time_seconds,
                "vectors_stored": stats.vectors_stored,
                "vectors_per_second": stats.vectors_stored / stats.vector_storage_time_seconds if stats.vector_storage_time_seconds > 0 else 0,
            },
            "errors": stats.errors,
        }

        self.results = results

        logger.info(
            "comprehensive_throughput_test_complete",
            total_time_seconds=total_time,
            files_per_second=results["files_per_second"],
            chunks_per_second=results["chunks_per_second"],
        )

        return results

    def print_results(self):
        """Print test results."""
        print("\n" + "=" * 80)
        print("ORACLE COMPREHENSIVE THROUGHPUT TEST RESULTS")
        print("=" * 80)
        print()

        print(f"Test Corpus: {self.results['test_corpus_dir']}")
        print(f"Total Time: {self.results['total_time_seconds']:.2f} seconds")
        print()

        print("OVERALL THROUGHPUT:")
        print(f"  Files: {self.results['total_files']} files")
        print(f"  Files/Second: {self.results['files_per_second']:.2f} files/second")
        print(f"  Chunks: {self.results['total_chunks']} chunks")
        print(f"  Chunks/Second: {self.results['chunks_per_second']:.2f} chunks/second")
        print(f"  Entities: {self.results['total_entities']} entities")
        print(f"  Entities/Second: {self.results['entities_per_second']:.2f} entities/second")
        print()

        print("STAGE PERFORMANCE:")
        print()
        print("PARSING:")
        print(f"  Time: {self.results['parsing']['time_seconds']:.2f} seconds")
        print(f"  Files: {self.results['parsing']['files_parsed']} files")
        print(f"  Throughput: {self.results['parsing']['files_per_second']:.2f} files/second")
        print()

        print("CHUNKING:")
        print(f"  Time: {self.results['chunking']['time_seconds']:.2f} seconds")
        print(f"  Documents: {self.results['chunking']['documents_chunked']} documents")
        print(f"  Throughput: {self.results['chunking']['documents_per_second']:.2f} documents/second")
        print()

        print("ENTITY EXTRACTION:")
        print(f"  Time: {self.results['entity_extraction']['time_seconds']:.2f} seconds")
        print(f"  Chunks: {self.results['entity_extraction']['chunks_available']} chunks")
        print(f"  Entities: {self.results['entity_extraction']['entities_extracted']} entities")
        print(f"  Throughput: {self.results['entity_extraction']['chunks_per_second']:.2f} chunks/second")
        print()

        print("EMBEDDING:")
        print(f"  Time: {self.results['embedding']['time_seconds']:.2f} seconds")
        print(f"  Chunks: {self.results['embedding']['chunks_embedded']} chunks")
        print(f"  Throughput: {self.results['embedding']['chunks_per_second']:.2f} chunks/second")
        print()

        print("VECTOR STORAGE:")
        print(f"  Time: {self.results['vector_storage']['time_seconds']:.2f} seconds")
        print(f"  Vectors: {self.results['vector_storage']['vectors_stored']} vectors")
        print(f"  Throughput: {self.results['vector_storage']['vectors_per_second']:.2f} vectors/second")
        print()

        if self.results['errors']:
            print("ERRORS:")
            for error in self.results['errors'][:10]:
                print(f"  - {error}")
            print()

        print("=" * 80)
        print()

    def save_results(self, output_file: str):
        """
        Save test results to JSON file.

        Args:
            output_file: Path to output file
        """
        import json

        with open(output_file, 'w') as f:
            json.dump(self.results, f, indent=2)

        logger.info("results_saved", output_file=output_file)

        # -- Write to experiment registry --
        try:
            from oracle.benchmark_registry import BenchmarkRegistry
            registry = BenchmarkRegistry()
            registry.record_from_test(
                test_name="comprehensive_throughput",
                metrics={
                    "files_per_second": self.results.get("files_per_second", 0),
                    "chunks_per_second": self.results.get("chunks_per_second", 0),
                    "entities_per_second": self.results.get("entities_per_second", 0),
                },
                duration=self.results.get("total_time_seconds", 0),
                status="passed" if not self.results.get("errors") else "failed",
                error="; ".join(self.results.get("errors", [])[:5]) if self.results.get("errors") else None,
                timings={
                    "parsing": self.results.get("parsing", {}).get("time_seconds", 0),
                    "chunking": self.results.get("chunking", {}).get("time_seconds", 0),
                    "entity_extraction": self.results.get("entity_extraction", {}).get("time_seconds", 0),
                    "embedding": self.results.get("embedding", {}).get("time_seconds", 0),
                    "vector_storage": self.results.get("vector_storage", {}).get("time_seconds", 0),
                },
                corpus_path=self.results.get("test_corpus_dir", ""),
            )
        except Exception:
            pass  # Registry is non-blocking


async def main():
    """Main entry point."""
    if len(sys.argv) < 2:
        print("Usage: python test_comprehensive_throughput.py <test_corpus_dir>")
        sys.exit(1)

    test_corpus_dir = sys.argv[1]

    # Create test
    test = ComprehensiveThroughputTest(test_corpus_dir)

    # Run test
    results = await test.run_test()

    # Print results
    test.print_results()

    # Save results
    output_file = "tests/comprehensive_throughput_results.json"
    test.save_results(output_file)

    print(f"Results saved to: {output_file}")


if __name__ == "__main__":
    asyncio.run(main())
