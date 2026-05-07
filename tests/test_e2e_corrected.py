"""
Corrected E2E Test for ORACLE Ingestion Pipeline

This test uses the correct API for all workers.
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
class TestResults:
    """Stores test results"""
    files_processed: List[str] = field(default_factory=list)
    files_failed: List[str] = field(default_factory=list)
    chunks_per_file: Dict[str, int] = field(default_factory=dict)
    entities_per_file: Dict[str, int] = field(default_factory=dict)
    total_chunks: int = 0
    total_entities: int = 0
    total_time: float = 0.0
    errors: List[str] = field(default_factory=list)
    performance: Dict[str, float] = field(default_factory=dict)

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
            "performance": self.performance,
            "summary": {
                "total_files": len(self.files_processed) + len(self.files_failed),
                "successful": len(self.files_processed),
                "failed": len(self.files_failed),
                "chunks_per_file_avg": self.total_chunks / len(self.files_processed) if self.files_processed else 0,
                "entities_per_file_avg": self.total_entities / len(self.files_processed) if self.files_processed else 0,
            }
        }


async def run_e2e_test(
    test_corpus_dir: str,
    output_dir: str = None
) -> TestResults:
    """
    Run end-to-end test

    Args:
        test_corpus_dir: Directory containing test files
        output_dir: Directory to store results

    Returns:
        TestResults object with test results
    """
    results = TestResults()

    # Create output directory
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    print("=" * 80)
    print("ORACLE E2E Test")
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
        chunker = SemanticChunker(
            chunk_size=config.chunking_chunk_size,
            chunk_overlap=config.chunking_chunk_overlap,
            max_chunks=config.chunking_max_chunks,
        )
        entity_worker = EntityExtractionWorker(
            model_name=config.entity_extraction_model,
            min_confidence=0.5,
            batch_size=config.entity_extraction_batch_size,
            timeout_seconds=config.entity_extraction_timeout,
            entity_types=config.entity_extraction_types,
        )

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
        discovery_start = time.time()
        discovered_files = await discovery_worker.discover_files()
        discovery_time = time.time() - discovery_start

        results.performance['discovery_time'] = discovery_time

        print(f"✅ Discovered {len(discovered_files)} files in {discovery_time:.2f}s")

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
            parsed_documents[str(file_info.path)] = doc

            print(f"✅ Parsed {file_info.path.name} in {parse_time:.2f}s")
            print(f"   Length: {len(doc.content)} chars")

        except Exception as e:
            results.files_failed.append(str(file_info.path))
            results.errors.append(f"Parsing failed for {file_info.path}: {str(e)}")
            print(f"❌ Parsing failed for {file_info.path}: {e}")

    if parsing_times:
        results.performance['parsing_time'] = sum(parsing_times)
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
            chunks = await chunker.chunk(
                text=doc.content,
                document_id=Path(file_path).name,
            )
            chunk_time = time.time() - chunk_start

            chunking_times.append(chunk_time)
            chunked_documents[file_path] = chunks
            all_chunks.extend(chunks)

            results.chunks_per_file[file_path] = len(chunks)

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
        results.performance['chunking_time'] = sum(chunking_times)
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

            # Extract entities from each chunk
            entity_results = []
            for chunk in chunks:
                result = await entity_worker.extract(chunk.text, chunk.metadata.chunk_id)
                entity_results.append(result)

            entity_time = time.time() - entity_start

            entity_extraction_times.append(entity_time)

            # Extract entities from results
            entities = []
            for result in entity_results:
                if result.success:
                    # Convert Entity objects to dicts
                    for entity in result.entities:
                        entities.append({
                            'text': entity.text,
                            'type': entity.entity_type.value,
                            'confidence': entity.confidence,
                            'start': entity.start_position,
                            'end': entity.end_position,
                        })
                else:
                    results.errors.append(f"Entity extraction error: {result.error}")

            extracted_entities[file_path] = entities
            all_entities.extend(entities)

            results.entities_per_file[file_path] = len(entities)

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
        results.performance['entity_extraction_time'] = sum(entity_extraction_times)
        print(f"\n   Total entity extraction time: {sum(entity_extraction_times):.2f}s")
        print(f"   Total entities extracted: {len(all_entities)}")
        print(f"   Average entities per file: {len(all_entities) / len(extracted_entities):.1f}")

    # Calculate total time
    results.total_time = time.time() - start_time
    results.performance['total_time'] = results.total_time

    # Calculate throughput
    if parsed_documents:
        results.performance['files_per_second'] = len(parsed_documents) / results.total_time
        results.performance['chunks_per_second'] = results.total_chunks / results.total_time
        results.performance['entities_per_second'] = results.total_entities / results.total_time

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

    print(f"\nPerformance:")
    print(f"  - Files per second: {results.performance.get('files_per_second', 0):.2f}")
    print(f"  - Chunks per second: {results.performance.get('chunks_per_second', 0):.2f}")
    print(f"  - Entities per second: {results.performance.get('entities_per_second', 0):.2f}")

    # Save results
    if output_dir:
        results_file = os.path.join(output_dir, "e2e_results.json")
        with open(results_file, 'w') as f:
            json.dump(results.to_dict(), f, indent=2)

        print(f"\n💾 Results saved to: {results_file}")

    return results


async def main():
    """Main entry point"""
    test_corpus_dir = os.path.join(os.path.dirname(__file__), "..", "test_corpus")
    output_dir = os.path.join(os.path.dirname(__file__), "e2e_test_output")

    results = await run_e2e_test(test_corpus_dir, output_dir)

    # Exit with appropriate code
    if results.errors:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == "__main__":
    asyncio.run(main())
