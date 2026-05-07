"""
ORACLE Stage Performance Test

This test measures performance for each pipeline stage individually
to establish baselines and identify bottlenecks.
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

from oracle.ingestion.parser_v2 import DocumentParser
from oracle.ingestion.chunking import SemanticChunker, ChunkingStrategy
from oracle.ingestion.embedding import EmbeddingWorker
from oracle.ingestion.entity_extraction import EntityExtractionWorker
from oracle.ingestion.vector_store import VectorStoreWorker
from oracle.ingestion.performance_profiler import get_profiler
from oracle.ingestion.cache_manager import get_cache_manager

logger = structlog.get_logger()


class StagePerformanceTest:
    """
    Performance test for individual pipeline stages.
    
    Features:
    - Stage-level timing metrics
    - Performance baseline establishment
    - Bottleneck identification
    - Cache effectiveness measurement
    """
    
    def __init__(self, test_file: str):
        """
        Initialize stage performance test.
        
        Args:
            test_file: Path to test file
        """
        self.test_file = test_file
        self.profiler = get_profiler()
        self.cache_manager = get_cache_manager()
        self.results: Dict[str, Any] = {}
        
        logger.info("stage_performance_test_initialized", test_file=test_file)
    
    async def test_parsing_performance(self, num_iterations: int = 10) -> Dict[str, Any]:
        """
        Test document parsing performance.
        
        Args:
            num_iterations: Number of test iterations
            
        Returns:
            Parsing performance results
        """
        logger.info("testing_parsing_performance", num_iterations=num_iterations)
        
        # Reset profiler
        self.profiler.reset()
        
        # Initialize parser with preloading
        parser = DocumentParser(
            timeout_seconds=300,
            retry_attempts=2,
            preload_models=True,
        )
        
        # Measure parsing time
        times = []
        for i in range(num_iterations):
            start_time = time.time()
            
            with self.profiler.profile_stage("parsing"):
                result = await parser.parse(self.test_file)
            
            elapsed = time.time() - start_time
            times.append(elapsed)
            
            logger.debug(
                "parsing_iteration_complete",
                iteration=i + 1,
                elapsed_seconds=elapsed,
                success=result.success,
            )
        
        # Calculate statistics
        avg_time = sum(times) / len(times)
        min_time = min(times)
        max_time = max(times)
        
        # Get profiler stats
        profiler_stats = self.profiler.get_stage_metrics("parsing")
        
        result = {
            "stage": "parsing",
            "num_iterations": num_iterations,
            "avg_time_seconds": avg_time,
            "min_time_seconds": min_time,
            "max_time_seconds": max_time,
            "throughput_files_per_second": 1 / avg_time if avg_time > 0 else 0,
            "profiler_stats": profiler_stats.to_dict() if profiler_stats else None,
        }
        
        logger.info(
            "parsing_performance_complete",
            avg_time_seconds=avg_time,
            throughput_files_per_second=result["throughput_files_per_second"],
        )
        
        return result
    
    async def test_chunking_performance(self, content: str, num_iterations: int = 10) -> Dict[str, Any]:
        """
        Test chunking performance.
        
        Args:
            content: Document content to chunk
            num_iterations: Number of test iterations
            
        Returns:
            Chunking performance results
        """
        logger.info("testing_chunking_performance", num_iterations=num_iterations)
        
        # Reset profiler
        self.profiler.reset()
        
        # Initialize chunker
        chunker = SemanticChunker(
            strategy=ChunkingStrategy.SEMANTIC,
            chunk_size=512,
            chunk_overlap=64,
            max_chunks=10000,
        )
        
        # Measure chunking time
        times = []
        chunk_counts = []
        
        for i in range(num_iterations):
            start_time = time.time()
            
            with self.profiler.profile_stage("chunking"):
                chunks = await chunker.chunk(content, "test_document")
            
            elapsed = time.time() - start_time
            times.append(elapsed)
            chunk_counts.append(len(chunks))
            
            logger.debug(
                "chunking_iteration_complete",
                iteration=i + 1,
                elapsed_seconds=elapsed,
                chunk_count=len(chunks),
            )
        
        # Calculate statistics
        avg_time = sum(times) / len(times)
        min_time = min(times)
        max_time = max(times)
        avg_chunks = sum(chunk_counts) / len(chunk_counts)
        
        # Get profiler stats
        profiler_stats = self.profiler.get_stage_metrics("chunking")
        
        result = {
            "stage": "chunking",
            "num_iterations": num_iterations,
            "avg_time_seconds": avg_time,
            "min_time_seconds": min_time,
            "max_time_seconds": max_time,
            "avg_chunks_per_document": avg_chunks,
            "throughput_documents_per_second": 1 / avg_time if avg_time > 0 else 0,
            "profiler_stats": profiler_stats.to_dict() if profiler_stats else None,
        }
        
        logger.info(
            "chunking_performance_complete",
            avg_time_seconds=avg_time,
            avg_chunks_per_document=avg_chunks,
            throughput_documents_per_second=result["throughput_documents_per_second"],
        )
        
        return result
    
    async def test_entity_extraction_performance(self, content: str, num_iterations: int = 5) -> Dict[str, Any]:
        """
        Test entity extraction performance.
        
        Args:
            content: Content to extract entities from
            num_iterations: Number of test iterations
            
        Returns:
            Entity extraction performance results
        """
        logger.info("testing_entity_extraction_performance", num_iterations=num_iterations)
        
        # Reset profiler
        self.profiler.reset()
        
        # Initialize entity extraction worker
        entity_worker = EntityExtractionWorker(
            model_name="urchade/gliner_multi-v2.1",
            batch_size=128,
            timeout_seconds=300,
            entity_types=["person", "organization", "location", "event", "date"],
        )
        
        # Measure entity extraction time
        times = []
        entity_counts = []
        
        for i in range(num_iterations):
            start_time = time.time()
            
            with self.profiler.profile_stage("entity_extraction"):
                result = await entity_worker.extract(content, "test_chunk")
            
            elapsed = time.time() - start_time
            times.append(elapsed)
            entity_counts.append(len(result.entities))
            
            logger.debug(
                "entity_extraction_iteration_complete",
                iteration=i + 1,
                elapsed_seconds=elapsed,
                entity_count=len(result.entities),
            )
        
        # Calculate statistics
        avg_time = sum(times) / len(times)
        min_time = min(times)
        max_time = max(times)
        avg_entities = sum(entity_counts) / len(entity_counts)
        
        # Get profiler stats
        profiler_stats = self.profiler.get_stage_metrics("entity_extraction")
        
        result = {
            "stage": "entity_extraction",
            "num_iterations": num_iterations,
            "avg_time_seconds": avg_time,
            "min_time_seconds": min_time,
            "max_time_seconds": max_time,
            "avg_entities_per_chunk": avg_entities,
            "throughput_chunks_per_second": 1 / avg_time if avg_time > 0 else 0,
            "profiler_stats": profiler_stats.to_dict() if profiler_stats else None,
        }
        
        logger.info(
            "entity_extraction_performance_complete",
            avg_time_seconds=avg_time,
            avg_entities_per_chunk=avg_entities,
            throughput_chunks_per_second=result["throughput_chunks_per_second"],
        )
        
        return result
    
    async def test_embedding_performance(self, content: str, num_iterations: int = 10) -> Dict[str, Any]:
        """
        Test embedding generation performance.
        
        Args:
            content: Content to generate embeddings for
            num_iterations: Number of test iterations
            
        Returns:
            Embedding performance results
        """
        logger.info("testing_embedding_performance", num_iterations=num_iterations)
        
        # Reset profiler
        self.profiler.reset()
        
        # Initialize embedding worker
        embedding_worker = EmbeddingWorker(
            model_name="jinaai/jina-embeddings-v5-text-small-retrieval",
            embedding_dim=1024,
            batch_size=128,
            timeout_seconds=300,
        )
        
        # Measure embedding time
        times = []
        
        for i in range(num_iterations):
            start_time = time.time()
            
            with self.profiler.profile_stage("embedding"):
                result = await embedding_worker.embed(content, "test_chunk")
            
            elapsed = time.time() - start_time
            times.append(elapsed)
            
            logger.debug(
                "embedding_iteration_complete",
                iteration=i + 1,
                elapsed_seconds=elapsed,
                success=result.success,
            )
        
        # Calculate statistics
        avg_time = sum(times) / len(times)
        min_time = min(times)
        max_time = max(times)
        
        # Get profiler stats
        profiler_stats = self.profiler.get_stage_metrics("embedding")
        
        result = {
            "stage": "embedding",
            "num_iterations": num_iterations,
            "avg_time_seconds": avg_time,
            "min_time_seconds": min_time,
            "max_time_seconds": max_time,
            "throughput_chunks_per_second": 1 / avg_time if avg_time > 0 else 0,
            "profiler_stats": profiler_stats.to_dict() if profiler_stats else None,
        }
        
        logger.info(
            "embedding_performance_complete",
            avg_time_seconds=avg_time,
            throughput_chunks_per_second=result["throughput_chunks_per_second"],
        )
        
        return result
    
    def print_report(self):
        """Print comprehensive performance report."""
        print("\n" + "=" * 80)
        print("ORACLE STAGE PERFORMANCE REPORT")
        print("=" * 80)
        
        for stage_name, result in self.results.items():
            print(f"\n{stage_name.upper()}:")
            print(f"  Iterations: {result['num_iterations']}")
            print(f"  Average Time: {result['avg_time_seconds']:.4f} seconds")
            print(f"  Min Time: {result['min_time_seconds']:.4f} seconds")
            print(f"  Max Time: {result['max_time_seconds']:.4f} seconds")
            
            if 'throughput_files_per_second' in result:
                print(f"  Throughput: {result['throughput_files_per_second']:.4f} files/second")
            elif 'throughput_documents_per_second' in result:
                print(f"  Throughput: {result['throughput_documents_per_second']:.4f} documents/second")
            elif 'throughput_chunks_per_second' in result:
                print(f"  Throughput: {result['throughput_chunks_per_second']:.4f} chunks/second")
            
            if 'avg_chunks_per_document' in result:
                print(f"  Average Chunks: {result['avg_chunks_per_document']:.2f}")
            
            if 'avg_entities_per_chunk' in result:
                print(f"  Average Entities: {result['avg_entities_per_chunk']:.2f}")
        
        # Identify bottlenecks
        print(f"\nBOTTLENECK ANALYSIS:")
        sorted_stages = sorted(
            self.results.items(),
            key=lambda x: x[1]['avg_time_seconds'],
            reverse=True
        )
        
        for stage_name, result in sorted_stages:
            status = "🔴 BOTTLENECK" if result['avg_time_seconds'] > 1.0 else "✅ OK"
            print(f"  {status} {stage_name}: {result['avg_time_seconds']:.4f}s avg")
        
        print("=" * 80)


async def main():
    """Main entry point for stage performance test."""
    import sys
    
    # Get test file
    test_file = sys.argv[1] if len(sys.argv) > 1 else "test_corpus/sample_text.txt"
    
    # Run performance test
    test = StagePerformanceTest(test_file)
    
    # Test parsing
    print("\n" + "=" * 80)
    print("Testing Parsing Performance...")
    print("=" * 80)
    parsing_result = await test.test_parsing_performance(num_iterations=10)
    test.results["parsing"] = parsing_result
    
    # Get content for other tests
    parser = DocumentParser(preload_models=True)
    parsed_doc = await parser.parse(test_file)
    content = parsed_doc.content
    
    # Test chunking
    print("\n" + "=" * 80)
    print("Testing Chunking Performance...")
    print("=" * 80)
    chunking_result = await test.test_chunking_performance(content, num_iterations=10)
    test.results["chunking"] = chunking_result
    
    # Test entity extraction
    print("\n" + "=" * 80)
    print("Testing Entity Extraction Performance...")
    print("=" * 80)
    entity_result = await test.test_entity_extraction_performance(content, num_iterations=5)
    test.results["entity_extraction"] = entity_result
    
    # Test embedding
    print("\n" + "=" * 80)
    print("Testing Embedding Performance...")
    print("=" * 80)
    embedding_result = await test.test_embedding_performance(content, num_iterations=10)
    test.results["embedding"] = embedding_result
    
    # Print report
    test.print_report()
    
    # Save results
    import json
    output_file = "tests/stage_performance_results.json"
    Path(output_file).parent.mkdir(exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(test.results, f, indent=2)
    
    print(f"\nPerformance results saved to: {output_file}")
    
    return test.results


if __name__ == "__main__":
    asyncio.run(main())
