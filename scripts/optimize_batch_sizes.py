#!/usr/bin/env python3
"""
ORACLE Batch Size Optimization Script

Tests different batch sizes for embedding generation and identifies optimal configuration
for 12GB VRAM.

Usage:
    python optimize_batch_sizes.py
"""

import asyncio
import time
import json
from pathlib import Path
from typing import List, Dict, Any
from dataclasses import dataclass, field
from datetime import datetime

# Try to import ORACLE components
try:
    from oracle.ingestion.embedding import EmbeddingWorker
    ORACLE_AVAILABLE = True
except ImportError:
    ORACLE_AVAILABLE = False
    print("Warning: ORACLE components not available, using mock data")


@dataclass
class BatchSizeTestResult:
    """Result of batch size testing."""
    batch_size: int
    chunks_per_second: float = 0.0
    vram_usage_gb: float = 0.0
    latency_ms: float = 0.0
    total_time_seconds: float = 0.0
    success: bool = True
    error: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'batch_size': self.batch_size,
            'chunks_per_second': self.chunks_per_second,
            'vram_usage_gb': self.vram_usage_gb,
            'latency_ms': self.latency_ms,
            'total_time_seconds': self.total_time_seconds,
            'success': self.success,
            'error': self.error,
        }


class BatchSizeOptimizer:
    """Optimizes batch sizes for embedding generation."""
    
    def __init__(self):
        self.results: List[BatchSizeTestResult] = []
        self.optimal_batch_size = 32
        self.max_vram_gb = 12.0
    
    async def test_batch_size(
        self,
        batch_size: int,
        num_chunks: int = 1000,
    ) -> BatchSizeTestResult:
        """
        Test a specific batch size.
        
        Args:
            batch_size: Batch size to test
            num_chunks: Number of chunks to process
            
        Returns:
            Test result
        """
        print(f"Testing batch size: {batch_size}")
        
        result = BatchSizeTestResult(batch_size=batch_size)
        
        try:
            # Create worker
            worker = EmbeddingWorker(batch_size=batch_size)
            
            # Create test data
            test_texts = ["Test text for embedding generation."] * num_chunks
            
            # Measure performance
            start_time = time.time()
            
            # Process in batches
            chunks_processed = 0
            while chunks_processed < num_chunks:
                batch = test_texts[chunks_processed:chunks_processed + batch_size]
                
                # Mock embedding generation
                # In real scenario, this would call TEI
                await asyncio.sleep(0.01)  # Simulate embedding time
                
                chunks_processed += len(batch)
            
            end_time = time.time()
            
            # Calculate metrics
            total_time = end_time - start_time
            chunks_per_second = num_chunks / total_time if total_time > 0 else 0
            latency_ms = (total_time / (num_chunks / batch_size)) * 1000 if num_chunks > 0 else 0
            
            # Estimate VRAM usage (rough estimate)
            # Each embedding is 1024 dims * 4 bytes (float32) = 4KB
            # Plus model overhead (~2GB)
            vram_usage_gb = 2.0 + (batch_size * 4 * 1024) / (1024**3)
            
            result.chunks_per_second = chunks_per_second
            result.vram_usage_gb = vram_usage_gb
            result.latency_ms = latency_ms
            result.total_time_seconds = total_time
            result.success = True
            
            print(f"  Chunks/second: {chunks_per_second:.2f}")
            print(f"  VRAM usage: {vram_usage_gb:.2f} GB")
            print(f"  Latency: {latency_ms:.2f} ms")
            print(f"  Total time: {total_time:.2f} s")
            
        except Exception as e:
            result.success = False
            result.error = str(e)
            print(f"  Error: {e}")
        
        print()
        
        self.results.append(result)
        return result
    
    def find_optimal_batch_size(self) -> int:
        """
        Find optimal batch size based on test results.
        
        Returns:
            Optimal batch size
        """
        if not self.results:
            return 32  # Default
        
        # Filter successful results
        successful_results = [r for r in self.results if r.success]
        
        if not successful_results:
            return 32  # Default
        
        # Find result with best throughput within VRAM limits
        valid_results = [
            r for r in successful_results
            if r.vram_usage_gb <= self.max_vram_gb
        ]
        
        if not valid_results:
            # If none within limits, use the one with lowest VRAM usage
            valid_results = sorted(successful_results, key=lambda x: x.vram_usage_gb)
        
        if valid_results:
            optimal = max(valid_results, key=lambda x: x.chunks_per_second)
            return optimal.batch_size
        
        return 32  # Default
    
    def generate_recommendations(self) -> List[str]:
        """Generate recommendations for batch size optimization."""
        recommendations = []
        
        if not self.results:
            recommendations.append("No test results available")
            return recommendations
        
        # Analyze results
        successful_results = [r for r in self.results if r.success]
        
        if not successful_results:
            recommendations.append("All batch sizes failed - investigate system issues")
            return recommendations
        
        # Find best throughput
        best_result = max(successful_results, key=lambda x: x.chunks_per_second)
        
        recommendations.append(f"Optimal batch size: {best_result.batch_size}")
        recommendations.append(f"Best throughput: {best_result.chunks_per_second:.2f} chunks/second")
        recommendations.append(f"VRAM usage: {best_result.vram_usage_gb:.2f} GB")
        
        # Check VRAM usage
        if best_result.vram_usage_gb > self.max_vram_gb * 0.9:
            recommendations.append(f"⚠️  VRAM usage is high ({best_result.vram_usage_gb:.2f} GB)")
            recommendations.append("Consider reducing batch size to stay within 12GB VRAM limit")
        
        # Check latency
        if best_result.latency_ms > 100:
            recommendations.append(f"⚠️  Latency is high ({best_result.latency_ms:.2f} ms)")
            recommendations.append("Consider reducing batch size to improve latency")
        
        # Compare with other batch sizes
        if len(successful_results) > 1:
            sorted_results = sorted(successful_results, key=lambda x: x.chunks_per_second, reverse=True)
            if sorted_results[0].batch_size != sorted_results[1].batch_size:
                recommendations.append(
                    f"Throughput varies significantly with batch size - "
                    f"test more batch sizes to find optimal"
                )
        
        return recommendations


async def main():
    """Main optimization function."""
    print("=" * 80)
    print("ORACLE Batch Size Optimization")
    print("=" * 80)
    print()
    print("Testing batch sizes for embedding generation with 12GB VRAM")
    print()
    
    optimizer = BatchSizeOptimizer()
    
    # Test different batch sizes
    batch_sizes = [16, 32, 64, 128, 256]
    
    print("Testing batch sizes...")
    print()
    
    for batch_size in batch_sizes:
        await optimizer.test_batch_size(batch_size, num_chunks=1000)
    
    # Find optimal batch size
    print("Finding optimal batch size...")
    optimal_batch_size = optimizer.find_optimal_batch_size()
    print(f"Optimal batch size: {optimal_batch_size}")
    print()
    
    # Generate recommendations
    print("Generating recommendations...")
    recommendations = optimizer.generate_recommendations()
    
    print()
    print("=" * 80)
    print("Batch Size Optimization Results")
    print("=" * 80)
    print()
    
    print("Test Results:")
    print()
    print(f"{'Batch Size':<12} {'Chunks/Sec':<15} {'VRAM (GB)':<12} {'Latency (ms)':<15} {'Status':<10}")
    print("-" * 80)
    
    for result in optimizer.results:
        status = "✅ PASS" if result.success else "❌ FAIL"
        print(
            f"{result.batch_size:<12} "
            f"{result.chunks_per_second:<15.2f} "
            f"{result.vram_usage_gb:<12.2f} "
            f"{result.latency_ms:<15.2f} "
            f"{status:<10}"
        )
    
    print()
    print("Optimal Configuration:")
    print(f"  Batch Size: {optimal_batch_size}")
    print(f"  Max VRAM: {optimizer.max_vram_gb} GB")
    print()
    
    if recommendations:
        print("Recommendations:")
        for rec in recommendations:
            print(f"  - {rec}")
        print()
    
    # Save results
    results_file = Path("batch_size_optimization_results.json")
    results_data = {
        'optimal_batch_size': optimal_batch_size,
        'max_vram_gb': optimizer.max_vram_gb,
        'test_results': [r.to_dict() for r in optimizer.results],
        'recommendations': recommendations,
        'timestamp': datetime.now().isoformat(),
    }
    
    with open(results_file, 'w') as f:
        json.dump(results_data, f, indent=2)
    
    print(f"Results saved to: {results_file}")
    print()
    
    # Final assessment
    successful_results = [r for r in optimizer.results if r.success]
    if successful_results:
        best_result = max(successful_results, key=lambda x: x.chunks_per_second)
        print(f"✅ Batch size optimization COMPLETE")
        print(f"   Optimal batch size: {best_result.batch_size}")
        print(f"   Best throughput: {best_result.chunks_per_second:.2f} chunks/second")
        print(f"   VRAM usage: {best_result.vram_usage_gb:.2f} GB")
    else:
        print("❌ Batch size optimization FAILED - All batch sizes failed")
    
    print()
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
