"""
ORACLE Cache Effectiveness Test

This test measures cache hit rates and effectiveness for the ORACLE pipeline
to optimize cache size and eviction policies.

Key Features:
- Cache hit rate measurement
- Cache effectiveness analysis
- Cache size optimization
- Eviction policy evaluation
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
from oracle.ingestion.cache_manager import get_cache_manager, init_cache_manager

logger = structlog.get_logger()


class CacheEffectivenessTest:
    """
    Cache effectiveness test for the ORACLE pipeline.
    
    Features:
    - Cache hit rate measurement
    - Cache effectiveness analysis
    - Cache size optimization
    - Eviction policy evaluation
    """
    
    def __init__(self, test_files: List[str]):
        """
        Initialize cache effectiveness test.
        
        Args:
            test_files: List of test files to process
        """
        self.test_files = test_files
        self.cache_manager = init_cache_manager(
            document_cache_size=10,
            document_cache_memory_mb=10,
            chunk_cache_size=100,
            chunk_cache_memory_mb=20,
            entity_cache_size=500,
            entity_cache_memory_mb=10,
        )
        self.results: Dict[str, Any] = {}
        
        logger.info("cache_effectiveness_test_initialized", num_files=len(test_files))
    
    async def test_cache_effectiveness(self, num_runs: int = 3) -> Dict[str, Any]:
        """
        Test cache effectiveness with multiple runs.
        
        Args:
            num_runs: Number of test runs
            
        Returns:
            Cache effectiveness results
        """
        logger.info("testing_cache_effectiveness", num_runs=num_runs)
        
        # Reset cache
        self.cache_manager.clear_all()
        
        # Initialize parser and chunker
        parser = DocumentParser(preload_models=True)
        chunker = SemanticChunker(
            strategy=ChunkingStrategy.SEMANTIC,
            chunk_size=512,
            chunk_overlap=64,
            max_chunks=10000,
        )
        
        run_results = []
        
        for run in range(num_runs):
            logger.info(f"cache_test_run_{run + 1}", run=run + 1, total=num_runs)
            
            # Clear cache for first run only
            if run == 0:
                self.cache_manager.clear_all()
            
            # Process files
            start_time = time.time()
            
            for file_path in self.test_files:
                # Check document cache
                cached_doc = self.cache_manager.get_document(file_path)
                if cached_doc:
                    logger.debug("document_cache_hit", file_path=file_path)
                    document = cached_doc
                else:
                    logger.debug("document_cache_miss", file_path=file_path)
                    document = await parser.parse(file_path)
                    if document.success:
                        self.cache_manager.cache_document(file_path, document)
                
                # Chunk document
                chunks = await chunker.chunk(document.content, file_path)
                
                # Cache chunks
                for i, chunk in enumerate(chunks):
                    self.cache_manager.cache_chunk(file_path, i, chunk)
            
            elapsed = time.time() - start_time
            
            # Get cache statistics
            cache_stats = self.cache_manager.get_stats()
            
            # Calculate overall cache hit rate
            total_hits = (
                cache_stats["document_cache"]["hits"] +
                cache_stats["chunk_cache"]["hits"] +
                cache_stats["entity_cache"]["hits"]
            )
            total_requests = (
                cache_stats["document_cache"]["hits"] +
                cache_stats["document_cache"]["misses"] +
                cache_stats["chunk_cache"]["hits"] +
                cache_stats["chunk_cache"]["misses"] +
                cache_stats["entity_cache"]["hits"] +
                cache_stats["entity_cache"]["misses"]
            )
            overall_hit_rate = total_hits / total_requests if total_requests > 0 else 0
            
            result = {
                "run_number": run + 1,
                "elapsed_time_seconds": elapsed,
                "cache_stats": cache_stats,
                "overall_hit_rate": overall_hit_rate,
            }
            
            run_results.append(result)
            
            logger.info(
                "cache_test_run_complete",
                run=run + 1,
                elapsed_time_seconds=elapsed,
                overall_hit_rate=overall_hit_rate,
            )
        
        # Aggregate results
        self.results = self._aggregate_results(run_results)
        
        # Print report
        self._print_report()
        
        return self.results
    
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
        avg_hit_rate = sum(r["overall_hit_rate"] for r in run_results) / num_runs
        
        # Aggregate cache statistics
        doc_cache_hits = sum(r["cache_stats"]["document_cache"]["hits"] for r in run_results)
        doc_cache_misses = sum(r["cache_stats"]["document_cache"]["misses"] for r in run_results)
        doc_cache_hit_rate = doc_cache_hits / (doc_cache_hits + doc_cache_misses) if (doc_cache_hits + doc_cache_misses) > 0 else 0
        
        chunk_cache_hits = sum(r["cache_stats"]["chunk_cache"]["hits"] for r in run_results)
        chunk_cache_misses = sum(r["cache_stats"]["chunk_cache"]["misses"] for r in run_results)
        chunk_cache_hit_rate = chunk_cache_hits / (chunk_cache_hits + chunk_cache_misses) if (chunk_cache_hits + chunk_cache_misses) > 0 else 0
        
        entity_cache_hits = sum(r["cache_stats"]["entity_cache"]["hits"] for r in run_results)
        entity_cache_misses = sum(r["cache_stats"]["entity_cache"]["misses"] for r in run_results)
        entity_cache_hit_rate = entity_cache_hits / (entity_cache_hits + entity_cache_misses) if (entity_cache_hits + entity_cache_misses) > 0 else 0
        
        return {
            "num_runs": num_runs,
            "avg_elapsed_time_seconds": avg_elapsed,
            "avg_overall_hit_rate": avg_hit_rate,
            "document_cache": {
                "avg_hit_rate": doc_cache_hit_rate,
                "total_hits": doc_cache_hits,
                "total_misses": doc_cache_misses,
            },
            "chunk_cache": {
                "avg_hit_rate": chunk_cache_hit_rate,
                "total_hits": chunk_cache_hits,
                "total_misses": chunk_cache_misses,
            },
            "entity_cache": {
                "avg_hit_rate": entity_cache_hit_rate,
                "total_hits": entity_cache_hits,
                "total_misses": entity_cache_misses,
            },
            "run_results": run_results,
        }
    
    def _print_report(self):
        """Print comprehensive cache effectiveness report."""
        print("\n" + "=" * 80)
        print("ORACLE CACHE EFFECTIVENESS REPORT")
        print("=" * 80)
        
        print(f"\nOverall Performance:")
        print(f"  Number of Runs: {self.results['num_runs']}")
        print(f"  Average Elapsed Time: {self.results['avg_elapsed_time_seconds']:.4f} seconds")
        print(f"  Average Overall Hit Rate: {self.results['avg_overall_hit_rate']:.1%}")
        
        print(f"\nDocument Cache:")
        print(f"  Average Hit Rate: {self.results['document_cache']['avg_hit_rate']:.1%}")
        print(f"  Total Hits: {self.results['document_cache']['total_hits']}")
        print(f"  Total Misses: {self.results['document_cache']['total_misses']}")
        
        print(f"\nChunk Cache:")
        print(f"  Average Hit Rate: {self.results['chunk_cache']['avg_hit_rate']:.1%}")
        print(f"  Total Hits: {self.results['chunk_cache']['total_hits']}")
        print(f"  Total Misses: {self.results['chunk_cache']['total_misses']}")
        
        print(f"\nEntity Cache:")
        print(f"  Average Hit Rate: {self.results['entity_cache']['avg_hit_rate']:.1%}")
        print(f"  Total Hits: {self.results['entity_cache']['total_hits']}")
        print(f"  Total Misses: {self.results['entity_cache']['total_misses']}")
        
        # Cache effectiveness analysis
        print(f"\nCache Effectiveness Analysis:")
        
        if self.results['avg_overall_hit_rate'] > 0.5:
            print(f"  ✅ EXCELLENT: Overall hit rate > 50%")
        elif self.results['avg_overall_hit_rate'] > 0.3:
            print(f"  ⚠️  GOOD: Overall hit rate > 30%")
        else:
            print(f"  🔴 POOR: Overall hit rate < 30%")
        
        # Recommendations
        print(f"\nRecommendations:")
        
        if self.results['document_cache']['avg_hit_rate'] < 0.5:
            print(f"  - Increase document cache size")
            print(f"  - Consider document cache warming")
        
        if self.results['chunk_cache']['avg_hit_rate'] < 0.5:
            print(f"  - Increase chunk cache size")
            print(f"  - Consider chunk cache warming")
        
        if self.results['entity_cache']['avg_hit_rate'] < 0.5:
            print(f"  - Increase entity cache size")
            print(f"  - Consider entity cache warming")
        
        print("=" * 80)


async def main():
    """Main entry point for cache effectiveness test."""
    import sys
    
    # Get test files
    test_corpus_dir = sys.argv[1] if len(sys.argv) > 1 else "test_corpus"
    test_files = list(Path(test_corpus_dir).glob("**/*.txt"))
    test_files = [str(f) for f in test_files[:10]]  # Limit to 10 files
    
    if not test_files:
        print(f"No test files found in {test_corpus_dir}")
        return
    
    # Run cache effectiveness test
    test = CacheEffectivenessTest(test_files)
    results = await test.test_cache_effectiveness(num_runs=3)
    
    # Save results
    import json
    output_file = "tests/cache_effectiveness_results.json"
    Path(output_file).parent.mkdir(exist_ok=True)
    
    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)
    
    print(f"\nCache effectiveness results saved to: {output_file}")
    
    return results


if __name__ == "__main__":
    asyncio.run(main())
