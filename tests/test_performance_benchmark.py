"""
ORACLE Performance Benchmark Test

This test validates the optimized coordinator and measures performance improvements
across all pipeline stages with real data.

Key Features:
- Comprehensive performance profiling
- Cache hit rate measurement
- Bottleneck identification
- Performance baseline establishment
- Throughput measurement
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

from oracle.ingestion.coordinator_optimized import IngestionCoordinatorOptimized, IngestionConfig
from oracle.ingestion.performance_profiler import get_profiler
from oracle.ingestion.cache_manager import get_cache_manager

logger = structlog.get_logger()


class PerformanceBenchmark:
    """
    Comprehensive performance benchmark for the ORACLE pipeline.
    
    Features:
    - Stage-level timing metrics
    - Cache hit rate measurement
    - Bottleneck identification
    - Performance baseline establishment
    - Throughput measurement
    """
    
    def __init__(self, test_corpus_dir: str):
        """
        Initialize performance benchmark.
        
        Args:
            test_corpus_dir: Directory containing test files
        """
        self.test_corpus_dir = test_corpus_dir
        self.profiler = get_profiler()
        self.cache_manager = get_cache_manager()
        self.results: Dict[str, Any] = {}
        
        logger.info("performance_benchmark_initialized", test_corpus_dir=test_corpus_dir)
    
    async def run_benchmark(self, num_runs: int = 3) -> Dict[str, Any]:
        """
        Run comprehensive performance benchmark.
        
        Args:
            num_runs: Number of benchmark runs
            
        Returns:
            Benchmark results
        """
        logger.info("starting_performance_benchmark", num_runs=num_runs)
        
        # Reset profiler and cache
        self.profiler.reset()
        self.cache_manager.clear_all()
        
        # Run benchmark multiple times
        run_results = []
        for run in range(num_runs):
            logger.info(f"benchmark_run_{run + 1}", run=run + 1, total=num_runs)
            
            # Clear cache for runs 2+ to measure cache effectiveness
            if run > 0:
                self.cache_manager.clear_all()
            
            # Run pipeline
            result = await self._run_single_run(run + 1)
            run_results.append(result)
        
        # Aggregate results
        self.results = self._aggregate_results(run_results)
        
        # Print comprehensive report
        self._print_report()
        
        return self.results
    
    async def _run_single_run(self, run_number: int) -> Dict[str, Any]:
        """
        Run a single benchmark run.
        
        Args:
            run_number: Run number
            
        Returns:
            Run results
        """
        start_time = time.time()
        
        # Initialize coordinator
        config = IngestionConfig(
            discovery_root=self.test_corpus_dir,
            discovery_patterns=["**/*.txt", "**/*.md", "**/*.pdf"],
            chunking_chunk_size=512,
            chunking_chunk_overlap=64,
            embedding_model="jinaai/jina-embeddings-v5-text-small-retrieval",
            embedding_dim=1024,
            embedding_batch_size=32,
            entity_extraction_model="urchade/gliner_multi-v2.1",
            entity_extraction_types=["person", "organization", "location", "event", "date"],
            entity_extraction_batch_size=32,
            vector_store_url="http://localhost:16333",
            vector_store_collection="oracle_embeddings",
            vector_store_batch_size=100,
            max_workers=4,
            enable_profiling=True,
            enable_caching=True,
        )
        
        coordinator = IngestionCoordinatorOptimized(config)
        
        # Run pipeline
        stats = await coordinator.run()
        
        elapsed = time.time() - start_time
        
        # Get cache statistics
        cache_stats = self.cache_manager.get_stats()
        
        # Get profiler statistics
        profiler_stats = self.profiler.get_performance_report()
        
        result = {
            "run_number": run_number,
            "elapsed_time_seconds": elapsed,
            "stats": stats.to_dict(),
            "cache_stats": cache_stats,
            "profiler_stats": profiler_stats,
        }
        
        logger.info(
            "benchmark_run_complete",
            run_number=run_number,
            elapsed_time_seconds=elapsed,
            files_processed=stats.files_parsed,
            chunks_embedded=stats.chunks_embedded,
            entities_extracted=stats.entities_extracted,
        )
        
        return result
    
    def _aggregate_results(self, run_results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Aggregate results from multiple runs.
        
        Args:
            run_results: List of run results
            
        Returns:
            Aggregated results
        """
        num_runs = len(run_results)
        
        # Calculate averages
        avg_elapsed = sum(r["elapsed_time_seconds"] for r in run_results) / num_runs
        avg_files_parsed = sum(r["stats"]["files_parsed"] for r in run_results) / num_runs
        avg_chunks_embedded = sum(r["stats"]["chunks_embedded"] for r in run_results) / num_runs
        avg_entities_extracted = sum(r["stats"]["entities_extracted"] for r in run_results) / num_runs
        
        # Calculate throughput
        throughput_files_per_second = avg_files_parsed / avg_elapsed if avg_elapsed > 0 else 0
        throughput_chunks_per_second = avg_chunks_embedded / avg_elapsed if avg_elapsed > 0 else 0
        
        # Aggregate cache statistics
        total_cache_hits = sum(
            r["cache_stats"]["document_cache"]["hits"] +
            r["cache_stats"]["chunk_cache"]["hits"] +
            r["cache_stats"]["entity_cache"]["hits"]
            for r in run_results
        )
        total_cache_misses = sum(
            r["cache_stats"]["document_cache"]["misses"] +
            r["cache_stats"]["chunk_cache"]["misses"] +
            r["cache_stats"]["entity_cache"]["misses"]
            for r in run_results
        )
        total_cache_requests = total_cache_hits + total_cache_misses
        cache_hit_rate = total_cache_hits / total_cache_requests if total_cache_requests > 0 else 0
        
        # Identify bottlenecks
        bottlenecks = run_results[-1]["profiler_stats"]["bottlenecks"]
        
        return {
            "num_runs": num_runs,
            "avg_elapsed_time_seconds": avg_elapsed,
            "avg_files_parsed": avg_files_parsed,
            "avg_chunks_embedded": avg_chunks_embedded,
            "avg_entities_extracted": avg_entities_extracted,
            "throughput_files_per_second": throughput_files_per_second,
            "throughput_chunks_per_second": throughput_chunks_per_second,
            "cache_hit_rate": cache_hit_rate,
            "bottlenecks": bottlenecks,
            "run_results": run_results,
        }
    
    def _print_report(self):
        """Print comprehensive performance report."""
        print("\n" + "=" * 80)
        print("ORACLE PERFORMANCE BENCHMARK REPORT")
        print("=" * 80)
        
        print(f"\nOverall Performance:")
        print(f"  Number of Runs: {self.results['num_runs']}")
        print(f"  Average Elapsed Time: {self.results['avg_elapsed_time_seconds']:.4f} seconds")
        print(f"  Average Files Parsed: {self.results['avg_files_parsed']:.2f}")
        print(f"  Average Chunks Embedded: {self.results['avg_chunks_embedded']:.2f}")
        print(f"  Average Entities Extracted: {self.results['avg_entities_extracted']:.2f}")
        
        print(f"\nThroughput:")
        print(f"  Files per Second: {self.results['throughput_files_per_second']:.4f}")
        print(f"  Chunks per Second: {self.results['throughput_chunks_per_second']:.4f}")
        
        print(f"\nCache Performance:")
        print(f"  Cache Hit Rate: {self.results['cache_hit_rate']:.1%}")
        
        # Print stage performance
        print(f"\nStage Performance:")
        profiler_stats = self.results['run_results'][-1]['profiler_stats']
        print(f"{'Stage':<30} {'Calls':>10} {'Avg (s)':>12} {'Min (s)':>12} {'Max (s)':>12} {'Errors':>10}")
        print("-" * 88)
        
        for stage_name, metrics in profiler_stats['stages'].items():
            print(
                f"{stage_name:<30} "
                f"{metrics['total_calls']:>10} "
                f"{metrics['avg_time_seconds']:>12.4f} "
                f"{metrics['min_time_seconds']:>12.4f} "
                f"{metrics['max_time_seconds']:>12.4f} "
                f"{metrics['errors']:>10}"
            )
        
        # Print bottlenecks
        if self.results['bottlenecks']:
            print(f"\nBottlenecks (avg > 1.0s):")
            for bottleneck in self.results['bottlenecks']:
                print(f"  - {bottleneck['stage_name']}: {bottleneck['avg_time_seconds']:.4f}s avg")
        else:
            print(f"\nNo bottlenecks detected!")
        
        # Print cache statistics
        print(f"\nCache Statistics:")
        cache_stats = self.results['run_results'][-1]['cache_stats']
        print(f"\nDocument Cache:")
        print(f"  Size: {cache_stats['document_cache']['size']}/{cache_stats['document_cache']['max_size']}")
        print(f"  Hits: {cache_stats['document_cache']['hits']}")
        print(f"  Misses: {cache_stats['document_cache']['misses']}")
        print(f"  Hit Rate: {cache_stats['document_cache']['hit_rate']:.1%}")
        
        print(f"\nChunk Cache:")
        print(f"  Size: {cache_stats['chunk_cache']['size']}/{cache_stats['chunk_cache']['max_size']}")
        print(f"  Hits: {cache_stats['chunk_cache']['hits']}")
        print(f"  Misses: {cache_stats['chunk_cache']['misses']}")
        print(f"  Hit Rate: {cache_stats['chunk_cache']['hit_rate']:.1%}")
        
        print(f"\nEntity Cache:")
        print(f"  Size: {cache_stats['entity_cache']['size']}/{cache_stats['entity_cache']['max_size']}")
        print(f"  Hits: {cache_stats['entity_cache']['hits']}")
        print(f"  Misses: {cache_stats['entity_cache']['misses']}")
        print(f"  Hit Rate: {cache_stats['entity_cache']['hit_rate']:.1%}")
        
        print("=" * 80)


async def main():
    """Main entry point for performance benchmark."""
    import sys
    
    # Get test corpus directory
    test_corpus_dir = sys.argv[1] if len(sys.argv) > 1 else "test_corpus"
    
    # Run benchmark
    benchmark = PerformanceBenchmark(test_corpus_dir)
    results = await benchmark.run_benchmark(num_runs=3)
    
    # Save results
    import json
    output_file = "tests/benchmark_results.json"
    Path(output_file).parent.mkdir(exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    print(f"\nBenchmark results saved to: {output_file}")
    
    return results


if __name__ == "__main__":
    asyncio.run(main())
