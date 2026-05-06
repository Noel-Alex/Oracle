"""
Quick E2E Test for ORACLE Ingestion Pipeline (Text Files Only)

This test focuses on text files to validate the core pipeline without
waiting for PDF parsing which requires model downloads.
"""

import asyncio
import os
import sys
import time
import json
from pathlib import Path
from typing import Dict, List, Any
from dataclasses import dataclass, field
from datetime import datetime

# Add the project root to the path
sys.path.insert(0, str(Path(__file__).parent.parent))

from oracle.ingestion.file_discovery_v2 import FileDiscoveryWorker
from oracle.ingestion.parser_v2 import DocumentParser
from oracle.ingestion.chunking import SemanticChunker
from oracle.ingestion.entity_extraction import EntityExtractionWorker
from oracle.ingestion.coordinator import IngestionConfig


@dataclass
class QuickTestResults:
    """Stores quick test results"""
    files_processed: List[str] = field(default_factory=list)
    files_failed: List[str] = field(default_factory=list)
    chunks_per_file: Dict[str, int] = field(default_factory=dict)
    entities_per_file: Dict[str, int] = field(default_factory=dict)
    total_chunks: int = 0
    total_entities: int = 0
    total_time: float = 0.0
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "files_processed": self.files_processed,
            "files_failed": self.files_failed,
            "chunks_per_file": self.chunks_per_file,
            "entities_per_file": self.entities_per_file,
            "total_chunks": self.total_chunks,
            "total_entities": self.total_entities,
            "total_time": self.total_time,
            "errors": self.errors,
            "summary": {
                "total_files": len(self.files_processed) + len(self.files_failed),
                "successful": len(self.files_processed),
                "failed": len(self.files_failed),
                "chunks_per_file_avg": self.total_chunks / len(self.files_processed) if self.files_processed else 0,
                "entities_per_file_avg": self.total_entities / len(self.files_processed) if self.files_processed else 0,
            }
        }


async def run_quick_e2e_test(
    test_corpus_dir: str,
    output_dir: str = None
) -> QuickTestResults:
    """
    Run quick end-to-end test on text files only

    Args:
        test_corpus_dir: Directory containing test files
        output_dir: Directory to store results

    Returns:
        QuickTestResults object with test results
    """
    results = QuickTestResults()

    # Create output directory
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    print("=" * 80)
    print("ORACLE Quick E2E Test (Text Files Only)")
    print("=" * 80)
    print(f"Test Corpus: {test_corpus_dir}")
    print(f"Output Directory: {output_dir}")
    print(f"Start Time: {datetime.now().isoformat()}")
    print("=" * 80)

    # Configure the pipeline
    config = IngestionConfig(
        discovery_root=test_corpus_dir,
        chunking_chunk_size=512,
        chunking_chunk_overlap=64,
        embedding_batch_size=32,
        max_workers=4,
    )

    # Initialize workers
    print("\n🔧 Initializing workers...")

    try:
        discovery_worker = FileDiscoveryWorker(
            corpus_path=Path(test_corpus_dir),
            max_depth=config.discovery_max_depth,
            max_files=config.discovery_max_files,
        )
        parser = DocumentParser(config)
        chunker = SemanticChunker(config)
        entity_worker = EntityExtractionWorker(config)

        print("✅ All workers initialized successfully")
    except Exception as e:
        results.errors.append(f"Worker initialization failed: {str(e)}")
        print(f"❌ Worker initialization failed: {e}")
        return results

    start_time = time.time()

    # Stage 1: File Discovery
    print("\n📁 Stage 1: File Discovery")
    print("-" * 80)

    try:
        discovered_files = await discovery_worker.discover_files()

        print(f"✅ Discovered {len(discovered_files)} files")

        # Filter to text files only
        text_files = [f for f in discovered_files if f.file_type.name in ['TEXT', 'MARKDOWN']]
        print(f"   Text files: {len(text_files)}")

        for file_info in text_files:
            print(f"   - {file_info.path.name} ({file_info.file_type.name})")

    except Exception as e:
        results.errors.append(f"File discovery failed: {str(e)}")
        print(f"❌ File discovery failed: {e}")
        return results

    # Stage 2: Document Parsing
    print("\n📄 Stage 2: Document Parsing")
    print("-" * 80)

    parsed_documents = {}
    parsing_times = []

    for file_info in text_files:
        try:
            parse_start = time.time()
            doc = await parser.parse(str(file_info.path))
            parse_time = time.time() - parse_start

            parsing_times.append(parse_time)
            parsed_documents[file_info.path] = doc

            print(f"✅ Parsed {file_info.path.name} in {parse_time:.2f}s")
            print(f"   Length: {len(doc.text)} chars")

        except Exception as e:
            results.files_failed.append(str(file_info.path))
            results.errors.append(f"Parsing failed for {file_info.path}: {str(e)}")
            print(f"❌ Parsing failed for {file_info.path}: {e}")

    if parsing_times:
        print(f"\n   Total parsing time: {sum(parsing_times):.2f}s")
        print(f"   Average parsing time: {sum(parsing_times) / len(parsing_times):.2f}s")

    # Stage 3: Semantic Chunking
    print("\n✂️  Stage 3: Semantic Chunking")
    print("-" * 80)

    chunked_documents = {}
    chunking_times = []
    all_chunks = []

    for file_path, doc in parsed_documents.items():
        try:
            chunk_start = time.time()
            chunks = await chunker.chunk_document(doc)
            chunk_time = time.time() - chunk_start

            chunking_times.append(chunk_time)
            chunked_documents[file_path] = chunks
            all_chunks.extend(chunks)

            results.chunks_per_file[str(file_path)] = len(chunks)

            print(f"✅ Chunked {Path(file_path).name} into {len(chunks)} chunks in {chunk_time:.2f}s")

            # Show sample chunk
            if chunks:
                sample_chunk = chunks[0]
                print(f"   Sample chunk: {sample_chunk.text[:100]}...")

        except Exception as e:
            results.errors.append(f"Chunking failed for {file_path}: {str(e)}")
            print(f"❌ Chunking failed for {file_path}: {e}")

    results.total_chunks = len(all_chunks)

    if chunking_times:
        print(f"\n   Total chunking time: {sum(chunking_times):.2f}s")
        print(f"   Total chunks created: {len(all_chunks)}")
        print(f"   Average chunks per file: {len(all_chunks) / len(chunked_documents):.1f}")

    # Stage 4: Entity Extraction
    print("\n🏷️  Stage 4: Entity Extraction")
    print("-" * 80)

    extracted_entities = {}
    entity_extraction_times = []
    all_entities = []

    for file_path, chunks in chunked_documents.items():
        try:
            entity_start = time.time()
            entities = await entity_worker.extract_entities(chunks)
            entity_time = time.time() - entity_start

            entity_extraction_times.append(entity_time)
            extracted_entities[file_path] = entities
            all_entities.extend(entities)

            results.entities_per_file[str(file_path)] = len(entities)

            print(f"✅ Extracted {len(entities)} entities from {Path(file_path).name} in {entity_time:.2f}s")

            # Show entity types
            entity_types = {}
            for entity in entities:
                entity_type = entity.get('type', 'unknown')
                entity_types[entity_type] = entity_types.get(entity_type, 0) + 1

            for entity_type, count in sorted(entity_types.items()):
                print(f"   - {entity_type}: {count}")

            # Show sample entities
            if entities:
                print(f"   Sample entities:")
                for entity in entities[:3]:
                    print(f"     - {entity.get('text', 'N/A')} ({entity.get('type', 'N/A')})")

        except Exception as e:
            results.errors.append(f"Entity extraction failed for {file_path}: {str(e)}")
            print(f"❌ Entity extraction failed for {file_path}: {e}")

    results.total_entities = len(all_entities)

    if entity_extraction_times:
        print(f"\n   Total entity extraction time: {sum(entity_extraction_times):.2f}s")
        print(f"   Total entities extracted: {len(all_entities)}")
        print(f"   Average entities per file: {len(all_entities) / len(extracted_entities):.1f}")

    # Calculate total time
    results.total_time = time.time() - start_time

    # Final Summary
    print("\n" + "=" * 80)
    print("FINAL SUMMARY")
    print("=" * 80)
    print(f"Files Processed: {len(parsed_documents)}/{len(text_files)}")
    print(f"Total Chunks: {results.total_chunks}")
    print(f"Total Entities: {results.total_entities}")
    print(f"Total Time: {results.total_time:.2f}s")
    print(f"Errors: {len(results.errors)}")

    if parsed_documents:
        print(f"\nAverage per file:")
        print(f"  - Chunks: {results.total_chunks / len(parsed_documents):.1f}")
        print(f"  - Entities: {results.total_entities / len(parsed_documents):.1f}")
        print(f"  - Time: {results.total_time / len(parsed_documents):.2f}s")

    # Save results
    if output_dir:
        results_file = os.path.join(output_dir, "quick_e2e_results.json")
        with open(results_file, 'w') as f:
            json.dump(results.to_dict(), f, indent=2)

        print(f"\n💾 Results saved to: {results_file}")

    return results


async def main():
    """Main entry point"""
    test_corpus_dir = os.path.join(os.path.dirname(__file__), "..", "test_corpus")
    output_dir = os.path.join(os.path.dirname(__file__), "e2e_test_output")

    results = await run_quick_e2e_test(test_corpus_dir, output_dir)

    # Exit with appropriate code
    if results.errors:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == "__main__":
    asyncio.run(main())
