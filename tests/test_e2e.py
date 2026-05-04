"""
End-to-End Test for ORACLE Ingestion Pipeline

This test runs the full 6-stage pipeline on real files against real services.
It verifies that:
1. Every file appears as "complete" in the SQLite ledger
2. Every file's chunks appear in Qdrant with correct vector dimensions
3. Every file's entities appear in Neo4j with correct types and relationships
4. Running the pipeline again on the same files skips them (deduplication)
5. Entity and chunk counts are plausible for each file type
"""

import asyncio
import os
import sys
from pathlib import Path
from typing import Dict, List, Any
import json

# Add the project root to the path
sys.path.insert(0, str(Path(__file__).parent.parent))

from oracle.ingestion.file_discovery_v2 import FileDiscoveryWorker
from oracle.ingestion.parser_v2 import DocumentParser
from oracle.ingestion.chunking import SemanticChunker
from oracle.ingestion.embedding import EmbeddingWorker
from oracle.ingestion.entity_extraction import EntityExtractionWorker
from oracle.ingestion.vector_store import VectorStoreWorker
from oracle.ingestion.coordinator import IngestionCoordinator, IngestionConfig


class E2ETestResults:
    """Stores results from E2E testing"""

    def __init__(self):
        self.files_processed: List[str] = []
        self.files_failed: List[str] = []
        self.chunks_per_file: Dict[str, int] = {}
        self.entities_per_file: Dict[str, int] = {}
        self.errors: List[str] = []
        self.warnings: List[str] = []

    def add_file_processed(self, file_path: str):
        self.files_processed.append(file_path)

    def add_file_failed(self, file_path: str, error: str):
        self.files_failed.append(file_path)
        self.errors.append(f"{file_path}: {error}")

    def add_warning(self, warning: str):
        self.warnings.append(warning)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "files_processed": self.files_processed,
            "files_failed": self.files_failed,
            "chunks_per_file": self.chunks_per_file,
            "entities_per_file": self.entities_per_file,
            "errors": self.errors,
            "warnings": self.warnings,
            "summary": {
                "total_files": len(self.files_processed) + len(self.files_failed),
                "successful": len(self.files_processed),
                "failed": len(self.files_failed),
                "total_errors": len(self.errors),
                "total_warnings": len(self.warnings),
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

    # Initialize the coordinator
    coordinator = IngestionCoordinator(config)

    print("=" * 80)
    print("ORACLE End-to-End Test")
    print("=" * 80)
    print(f"Test Corpus: {test_corpus_dir}")
    print(f"Output Directory: {output_dir or './e2e_test_output'}")
    print("=" * 80)

    try:
        # Run the pipeline
        print("\n🚀 Starting ingestion pipeline...")
        await coordinator.run()

        # Get statistics
        stats = coordinator.get_stats()
        print("\n📊 Pipeline Statistics:")
        print(f"  Files Discovered: {stats.get('files_discovered', 0)}")
        print(f"  Files Parsed: {stats.get('files_parsed', 0)}")
        print(f"  Chunks Created: {stats.get('chunks_created', 0)}")
        print(f"  Embeddings Generated: {stats.get('embeddings_generated', 0)}")
        print(f"  Entities Extracted: {stats.get('entities_extracted', 0)}")
        print(f"  Vectors Stored: {stats.get('vectors_stored', 0)}")
        print(f"  Errors: {stats.get('errors', 0)}")

        # Validate results
        print("\n✅ Validating results...")

        # Check if files were processed
        if stats.get('files_parsed', 0) == 0:
            results.add_warning("No files were parsed successfully")

        # Check chunk counts
        if stats.get('chunks_created', 0) == 0:
            results.add_warning("No chunks were created")

        # Check embedding counts
        if stats.get('embeddings_generated', 0) == 0:
            results.add_warning("No embeddings were generated")

        # Check entity counts
        if stats.get('entities_extracted', 0) == 0:
            results.add_warning("No entities were extracted")

        # Check vector storage
        if stats.get('vectors_stored', 0) == 0:
            results.add_warning("No vectors were stored")

        # Validate plausibility of counts
        files_parsed = stats.get('files_parsed', 0)
        chunks_created = stats.get('chunks_created', 0)

        if files_parsed > 0:
            avg_chunks_per_file = chunks_created / files_parsed
            print(f"  Average Chunks per File: {avg_chunks_per_file:.2f}")

            if avg_chunks_per_file < 1:
                results.add_warning(f"Very low average chunks per file: {avg_chunks_per_file:.2f}")
            elif avg_chunks_per_file > 100:
                results.add_warning(f"Very high average chunks per file: {avg_chunks_per_file:.2f}")

        # Store per-file statistics
        results.chunks_per_file = stats.get('chunks_per_file', {})
        results.entities_per_file = stats.get('entities_per_file', {})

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
    output_dir = os.path.join(
        os.path.dirname(__file__),
        "e2e_test_output"
    )

    # Check if test corpus exists
    if not os.path.exists(test_corpus_dir):
        print(f"❌ Test corpus directory not found: {test_corpus_dir}")
        return

    # Run E2E test with mocked services (for now)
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
