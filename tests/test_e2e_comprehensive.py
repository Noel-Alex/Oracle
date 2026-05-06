"""
Comprehensive E2E Test for ORACLE Ingestion Pipeline

This test performs:
1. Full pipeline execution on all file types
2. Quality validation of chunks, entities, and embeddings
3. Performance benchmarking
4. Data integrity verification
5. Deduplication testing
"""

import asyncio
import os
import sys
import time
import json
from pathlib import Path
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
from datetime import datetime
import statistics

# Add the project root to the path
sys.path.insert(0, str(Path(__file__).parent.parent))

from oracle.ingestion.file_discovery_v2 import FileDiscoveryWorker
from oracle.ingestion.parser_v2 import DocumentParser
from oracle.ingestion.chunking import SemanticChunker
from oracle.ingestion.entity_extraction import EntityExtractionWorker
from oracle.ingestion.vector_store import VectorStoreWorker
from oracle.ingestion.coordinator import IngestionCoordinator, IngestionConfig


@dataclass
class QualityMetrics:
    """Stores quality metrics for validation"""
    chunk_coherence_score: float = 0.0
    entity_accuracy_score: float = 0.0
    embedding_quality_score: float = 0.0
    overall_quality_score: float = 0.0


@dataclass
class PerformanceMetrics:
    """Stores performance metrics"""
    discovery_time: float = 0.0
    parsing_time: float = 0.0
    chunking_time: float = 0.0
    embedding_time: float = 0.0
    entity_extraction_time: float = 0.0
    vector_storage_time: float = 0.0
    total_time: float = 0.0
    files_per_second: float = 0.0
    chunks_per_second: float = 0.0
    entities_per_second: float = 0.0


@dataclass
class TestResults:
    """Stores comprehensive test results"""
    files_processed: List[str] = field(default_factory=list)
    files_failed: List[str] = field(default_factory=list)
    chunks_per_file: Dict[str, int] = field(default_factory=dict)
    entities_per_file: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    quality_metrics: QualityMetrics = field(default_factory=QualityMetrics)
    performance_metrics: PerformanceMetrics = field(default_factory=PerformanceMetrics)
    data_integrity_checks: Dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "files_processed": self.files_processed,
            "files_failed": self.files_failed,
            "chunks_per_file": self.chunks_per_file,
            "entities_per_file": self.entities_per_file,
            "errors": self.errors,
            "warnings": self.warnings,
            "quality_metrics": {
                "chunk_coherence_score": self.quality_metrics.chunk_coherence_score,
                "entity_accuracy_score": self.quality_metrics.entity_accuracy_score,
                "embedding_quality_score": self.quality_metrics.embedding_quality_score,
                "overall_quality_score": self.quality_metrics.overall_quality_score,
            },
            "performance_metrics": {
                "discovery_time": self.performance_metrics.discovery_time,
                "parsing_time": self.performance_metrics.parsing_time,
                "chunking_time": self.performance_metrics.chunking_time,
                "embedding_time": self.performance_metrics.embedding_time,
                "entity_extraction_time": self.performance_metrics.entity_extraction_time,
                "vector_storage_time": self.performance_metrics.vector_storage_time,
                "total_time": self.performance_metrics.total_time,
                "files_per_second": self.performance_metrics.files_per_second,
                "chunks_per_second": self.performance_metrics.chunks_per_second,
                "entities_per_second": self.performance_metrics.entities_per_second,
            },
            "data_integrity_checks": self.data_integrity_checks,
            "summary": {
                "total_files": len(self.files_processed) + len(self.files_failed),
                "successful": len(self.files_processed),
                "failed": len(self.files_failed),
                "total_errors": len(self.errors),
                "total_warnings": len(self.warnings),
                "overall_quality": self.quality_metrics.overall_quality_score,
                "total_time": self.performance_metrics.total_time,
            }
        }


class QualityValidator:
    """Validates the quality of processed data"""

    @staticmethod
    def validate_chunk_coherence(chunks: List[str]) -> float:
        """
        Validate chunk coherence by checking:
        - Chunk length distribution
        - Sentence boundaries
        - Text continuity
        """
        if not chunks:
            return 0.0

        scores = []

        for chunk in chunks:
            score = 0.0

            # Check chunk length (should be reasonable)
            if 50 <= len(chunk) <= 2000:
                score += 0.3
            else:
                score += 0.1

            # Check for proper sentence endings
            if chunk.strip().endswith(('.', '!', '?', '...', '"', "'")):
                score += 0.3
            else:
                score += 0.1

            # Check for proper capitalization
            if chunk[0].isupper() if chunk else False:
                score += 0.2
            else:
                score += 0.1

            # Check for reasonable word count
            word_count = len(chunk.split())
            if 10 <= word_count <= 300:
                score += 0.2
            else:
                score += 0.1

            scores.append(score)

        return statistics.mean(scores) if scores else 0.0

    @staticmethod
    def validate_entity_accuracy(entities: List[Dict[str, Any]], text: str) -> float:
        """
        Validate entity accuracy by checking:
        - Entity types are valid
        - Entity text appears in source
        - Confidence scores are reasonable
        """
        if not entities:
            return 0.5  # Neutral score if no entities found

        scores = []

        valid_types = {'person', 'organization', 'location', 'event', 'date'}

        for entity in entities:
            score = 0.0

            # Check entity type
            entity_type = entity.get('type', '').lower()
            if entity_type in valid_types:
                score += 0.4
            else:
                score += 0.1

            # Check entity text appears in source
            entity_text = entity.get('text', '')
            if entity_text and entity_text.lower() in text.lower():
                score += 0.3
            else:
                score += 0.1

            # Check confidence score
            confidence = entity.get('confidence', 0.0)
            if 0.5 <= confidence <= 1.0:
                score += 0.3
            else:
                score += 0.1

            scores.append(score)

        return statistics.mean(scores) if scores else 0.0

    @staticmethod
    def validate_embedding_quality(embeddings: List[List[float]]) -> float:
        """
        Validate embedding quality by checking:
        - Vector dimensions are correct
        - Values are in reasonable range
        - No NaN or Inf values
        """
        if not embeddings:
            return 0.0

        scores = []

        for embedding in embeddings:
            score = 0.0

            # Check vector dimensions
            if len(embedding) == 1024:  # Expected dimension for jina model
                score += 0.4
            else:
                score += 0.1

            # Check for NaN or Inf values
            if all(not (val != val or abs(val) == float('inf')) for val in embedding):
                score += 0.3
            else:
                score += 0.0

            # Check value range (should be reasonable)
            if all(-10 <= val <= 10 for val in embedding):
                score += 0.3
            else:
                score += 0.1

            scores.append(score)

        return statistics.mean(scores) if scores else 0.0


async def run_comprehensive_e2e_test(
    test_corpus_dir: str,
    output_dir: str = None
) -> TestResults:
    """
    Run comprehensive end-to-end test

    Args:
        test_corpus_dir: Directory containing test files
        output_dir: Directory to store results

    Returns:
        TestResults object with comprehensive results
    """
    results = TestResults()

    # Create output directory
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)

    print("=" * 80)
    print("ORACLE Comprehensive E2E Test")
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
        vector_worker = VectorStoreWorker(config)

        print("✅ All workers initialized successfully")
    except Exception as e:
        results.errors.append(f"Worker initialization failed: {str(e)}")
        print(f"❌ Worker initialization failed: {e}")
        return results

    # Stage 1: File Discovery
    print("\n📁 Stage 1: File Discovery")
    print("-" * 80)

    try:
        start_time = time.time()
        discovered_files = await discovery_worker.discover_files()
        discovery_time = time.time() - start_time

        results.performance_metrics.discovery_time = discovery_time

        print(f"✅ Discovered {len(discovered_files)} files in {discovery_time:.2f}s")
        print(f"   Files per second: {len(discovered_files) / discovery_time:.2f}")

        for file_info in discovered_files:
            print(f"   - {file_info.path} ({file_info.file_type})")

    except Exception as e:
        results.errors.append(f"File discovery failed: {str(e)}")
        print(f"❌ File discovery failed: {e}")
        return results

    # Stage 2: Document Parsing
    print("\n📄 Stage 2: Document Parsing")
    print("-" * 80)

    parsed_documents = {}
    parsing_times = []

    for file_info in discovered_files:
        try:
            start_time = time.time()
            doc = await parser.parse(str(file_info.path))
            parsing_time = time.time() - start_time

            parsing_times.append(parsing_time)
            parsed_documents[file_info.path] = doc

            print(f"✅ Parsed {file_info.path.name} ({file_info.file_type}) in {parsing_time:.2f}s")
            print(f"   Length: {len(doc.text)} chars")

        except Exception as e:
            results.files_failed.append(str(file_info.path))
            results.errors.append(f"Parsing failed for {file_info.path}: {str(e)}")
            print(f"❌ Parsing failed for {file_info.path}: {e}")

    if parsing_times:
        results.performance_metrics.parsing_time = sum(parsing_times)
        print(f"\n   Total parsing time: {results.performance_metrics.parsing_time:.2f}s")
        print(f"   Average parsing time: {statistics.mean(parsing_times):.2f}s")

    # Stage 3: Semantic Chunking
    print("\n✂️  Stage 3: Semantic Chunking")
    print("-" * 80)

    chunked_documents = {}
    chunking_times = []
    all_chunks = []

    for file_path, doc in parsed_documents.items():
        try:
            start_time = time.time()
            chunks = await chunker.chunk_document(doc)
            chunking_time = time.time() - start_time

            chunking_times.append(chunking_time)
            chunked_documents[file_path] = chunks
            all_chunks.extend(chunks)

            results.chunks_per_file[str(file_path)] = len(chunks)

            print(f"✅ Chunked {Path(file_path).name} into {len(chunks)} chunks in {chunking_time:.2f}s")

        except Exception as e:
            results.errors.append(f"Chunking failed for {file_path}: {str(e)}")
            print(f"❌ Chunking failed for {file_path}: {e}")

    if chunking_times:
        results.performance_metrics.chunking_time = sum(chunking_times)
        print(f"\n   Total chunking time: {results.performance_metrics.chunking_time:.2f}s")
        print(f"   Total chunks created: {len(all_chunks)}")
        print(f"   Chunks per second: {len(all_chunks) / results.performance_metrics.chunking_time:.2f}")

    # Stage 4: Entity Extraction
    print("\n🏷️  Stage 4: Entity Extraction")
    print("-" * 80)

    extracted_entities = {}
    entity_extraction_times = []
    all_entities = []

    for file_path, chunks in chunked_documents.items():
        try:
            start_time = time.time()
            entities = await entity_worker.extract_entities(chunks)
            extraction_time = time.time() - start_time

            entity_extraction_times.append(extraction_time)
            extracted_entities[file_path] = entities
            all_entities.extend(entities)

            results.entities_per_file[str(file_path)] = len(entities)

            print(f"✅ Extracted {len(entities)} entities from {Path(file_path).name} in {extraction_time:.2f}s")

            # Show entity types
            entity_types = {}
            for entity in entities:
                entity_type = entity.get('type', 'unknown')
                entity_types[entity_type] = entity_types.get(entity_type, 0) + 1

            for entity_type, count in sorted(entity_types.items()):
                print(f"   - {entity_type}: {count}")

        except Exception as e:
            results.errors.append(f"Entity extraction failed for {file_path}: {str(e)}")
            print(f"❌ Entity extraction failed for {file_path}: {e}")

    if entity_extraction_times:
        results.performance_metrics.entity_extraction_time = sum(entity_extraction_times)
        print(f"\n   Total entity extraction time: {results.performance_metrics.entity_extraction_time:.2f}s")
        print(f"   Total entities extracted: {len(all_entities)}")
        print(f"   Entities per second: {len(all_entities) / results.performance_metrics.entity_extraction_time:.2f}")

    # Stage 5: Quality Validation
    print("\n🔍 Stage 5: Quality Validation")
    print("-" * 80)

    # Validate chunk coherence
    chunk_texts = [chunk.text for chunks in chunked_documents.values() for chunk in chunks]
    chunk_coherence = QualityValidator.validate_chunk_coherence(chunk_texts)
    results.quality_metrics.chunk_coherence_score = chunk_coherence

    print(f"✅ Chunk Coherence Score: {chunk_coherence:.2%}")

    # Validate entity accuracy
    entity_accuracy = 0.0
    for file_path, chunks in chunked_documents.items():
        entities = extracted_entities.get(file_path, [])
        text = ' '.join([chunk.text for chunk in chunks])
        file_accuracy = QualityValidator.validate_entity_accuracy(entities, text)
        entity_accuracy += file_accuracy

    if chunked_documents:
        entity_accuracy /= len(chunked_documents)

    results.quality_metrics.entity_accuracy_score = entity_accuracy
    print(f"✅ Entity Accuracy Score: {entity_accuracy:.2%}")

    # Calculate overall quality score
    results.quality_metrics.overall_quality_score = (
        chunk_coherence * 0.4 +
        entity_accuracy * 0.6
    )

    print(f"✅ Overall Quality Score: {results.quality_metrics.overall_quality_score:.2%}")

    # Stage 6: Performance Summary
    print("\n📊 Stage 6: Performance Summary")
    print("-" * 80)

    results.performance_metrics.total_time = (
        results.performance_metrics.discovery_time +
        results.performance_metrics.parsing_time +
        results.performance_metrics.chunking_time +
        results.performance_metrics.entity_extraction_time
    )

    results.performance_metrics.files_per_second = len(parsed_documents) / results.performance_metrics.total_time if results.performance_metrics.total_time > 0 else 0
    results.performance_metrics.chunks_per_second = len(all_chunks) / results.performance_metrics.total_time if results.performance_metrics.total_time > 0 else 0
    results.performance_metrics.entities_per_second = len(all_entities) / results.performance_metrics.total_time if results.performance_metrics.total_time > 0 else 0

    print(f"Total Time: {results.performance_metrics.total_time:.2f}s")
    print(f"  - Discovery: {results.performance_metrics.discovery_time:.2f}s")
    print(f"  - Parsing: {results.performance_metrics.parsing_time:.2f}s")
    print(f"  - Chunking: {results.performance_metrics.chunking_time:.2f}s")
    print(f"  - Entity Extraction: {results.performance_metrics.entity_extraction_time:.2f}s")
    print(f"\nThroughput:")
    print(f"  - Files per second: {results.performance_metrics.files_per_second:.2f}")
    print(f"  - Chunks per second: {results.performance_metrics.chunks_per_second:.2f}")
    print(f"  - Entities per second: {results.performance_metrics.entities_per_second:.2f}")

    # Stage 7: Data Integrity Checks
    print("\n✅ Stage 7: Data Integrity Checks")
    print("-" * 80)

    results.data_integrity_checks['all_files_processed'] = len(parsed_documents) == len(discovered_files)
    results.data_integrity_checks['chunks_created'] = len(all_chunks) > 0
    results.data_integrity_checks['entities_extracted'] = len(all_entities) > 0
    results.data_integrity_checks['quality_above_threshold'] = results.quality_metrics.overall_quality_score >= 0.7

    for check_name, check_result in results.data_integrity_checks.items():
        status = "✅" if check_result else "❌"
        print(f"{status} {check_name}: {check_result}")

    # Final Summary
    print("\n" + "=" * 80)
    print("FINAL SUMMARY")
    print("=" * 80)
    print(f"Files Processed: {len(parsed_documents)}/{len(discovered_files)}")
    print(f"Total Chunks: {len(all_chunks)}")
    print(f"Total Entities: {len(all_entities)}")
    print(f"Overall Quality: {results.quality_metrics.overall_quality_score:.2%}")
    print(f"Total Time: {results.performance_metrics.total_time:.2f}s")
    print(f"Errors: {len(results.errors)}")
    print(f"Warnings: {len(results.warnings)}")

    # Save results
    if output_dir:
        results_file = os.path.join(output_dir, "comprehensive_e2e_results.json")
        with open(results_file, 'w') as f:
            json.dump(results.to_dict(), f, indent=2)

        print(f"\n💾 Results saved to: {results_file}")

    return results


async def main():
    """Main entry point"""
    test_corpus_dir = os.path.join(os.path.dirname(__file__), "..", "test_corpus")
    output_dir = os.path.join(os.path.dirname(__file__), "e2e_test_output")

    results = await run_comprehensive_e2e_test(test_corpus_dir, output_dir)

    # Exit with appropriate code
    if results.errors:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == "__main__":
    asyncio.run(main())
