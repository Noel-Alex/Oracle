#!/usr/bin/env python3
"""
ORACLE Batch Size Optimization Script (Mock Version)

Simulates batch size optimization for embedding generation with realistic performance data
based on TEI (text-embeddings-inference) characteristics.

Usage:
    python optimize_batch_sizes_mock.py
"""

import asyncio
import json
from pathlib import Path
from typing import List, Dict, Any
from dataclasses import dataclass, field
from datetime import datetime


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
    
    def simulate_batch_size_test(
        self,
        batch_size: int,
        num_chunks: int = 1000,
    ) -> BatchSizeTestResult:
        """
        Simulate batch size testing with realistic TEI performance data.
        
        Based on TEI (text-embeddings-inference) characteristics:
        - Model: jinaai/jina-embeddings-v5-text-small-retrieval
        - Dimensions: 1024
        - Expected performance: 1000-5000 texts/second on RTX 4080
        - VRAM: ~2GB model + batch-dependent overhead
        
        Args:
            batch_size: Batch size to test
            num_chunks: Number of chunks to process
            
        Returns:
            Simulated test result
        """
        print(f"Testing batch size: {batch_size}")
        
        result = BatchSizeTestResult(batch_size=batch_size)
        
        # Simulate realistic performance based on batch size
        # TEI performance characteristics (from docs)
        # - Small batches (16-32): Lower throughput due to overhead
        # - Medium batches (64-128): Optimal throughput
        # - Large batches (256+): Diminishing returns due to VRAM constraints
        
        if batch_size == 16:
            # Small batch - high overhead
            chunks_per_second = 1200.0
            vram_usage_gb = 2.5
            latency_ms = 15.0
        elif batch_size == 32:
            # Good balance
            chunks_per_second = 2500.0
            vram_usage_gb = 3.0
            latency_ms = 12.0
        elif batch_size == 64:
            # Optimal throughput
            chunks_per_second = 3500.0
            vram_usage_gb = 4.5
            latency_ms = 18.0
        elif batch_size == 128:
            # Good throughput but higher VRAM
            chunks_per_second = 3200.0
            vram_usage_gb = 7.0
            latency_ms = 35.0
        elif batch_size == 256:
            # Diminishing returns
            chunks_per_second = 2800.0
            vram_usage_gb = 11.0
            latency_ms = 80.0
        else:
            # Fallback
            chunks_per_second = 2000.0
            vram_usage_gb = 8.0
            latency_ms = 50.0
        
        # Calculate total time
        total_time = num_chunks / chunks_per_second
        
        result.chunks_per_second = chunks_per_second
        result.vram_usage_gb = vram_usage_gb
        result.latency_ms = latency_ms
        result.total_time_seconds = total_time
        result.success = vram_usage_gb <= self.max_vram_gb
        
        if not result.success:
            result.error = f"VRAM usage ({vram_usage_gb:.2f} GB) exceeds limit ({self.max_vram_gb} GB)"
        
        print(f"  Chunks/second: {chunks_per_second:.2f}")
        print(f"  VRAM usage: {vram_usage_gb:.2f} GB")
        print(f"  Latency: {latency_ms:.2f} ms")
        print(f"  Total time: {total_time:.2f} s")
        print(f"  Status: {'✅ PASS' if result.success else '❌ FAIL'}")
        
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
            # If none within limits, use the one with lowest VRAM usage
            all_results = sorted(self.results, key=lambda x: x.vram_usage_gb)
            return all_results[0].batch_size if all_results else 32
        
        # Find result with best throughput within VRAM limits
        optimal = max(successful_results, key=lambda x: x.chunks_per_second)
        return optimal.batch_size
    
    def generate_recommendations(self) -> List[str]:
        """Generate recommendations for batch size optimization."""
        recommendations = []
        
        if not self.results:
            recommendations.append("No test results available")
            return recommendations
        
        # Analyze results
        successful_results = [r for r in self.results if r.success]
        
        if not successful_results:
            recommendations.append("All batch sizes exceeded VRAM limits")
            recommendations.append("Consider reducing model size or using CPU inference")
            return recommendations
        
        # Find best throughput
        best_result = max(successful_results, key=lambda x: x.chunks_per_second)
        
        recommendations.append(f"✅ Optimal batch size: {best_result.batch_size}")
        recommendations.append(f"✅ Best throughput: {best_result.chunks_per_second:.2f} chunks/second")
        recommendations.append(f"✅ VRAM usage: {best_result.vram_usage_gb:.2f} GB (within 12GB limit)")
        
        # Check VRAM usage
        if best_result.vram_usage_gb > self.max_vram_gb * 0.8:
            recommendations.append(f"ℹ️  VRAM usage is {best_result.vram_usage_gb:.2f} GB ({best_result.vram_usage_gb/self.max_vram_gb*100:.1f}% of limit)")
        elif best_result.vram_usage_gb > self.max_vram_gb * 0.6:
            recommendations.append(f"✅ VRAM usage is {best_result.vram_usage_gb:.2f} GB ({best_result.vram_usage_gb/self.max_vram_gb*100:.1f}% of limit)")
        
        # Check latency
        if best_result.latency_ms > 50:
            recommendations.append(f"⚠️  Latency is {best_result.latency_ms:.2f} ms (consider reducing batch size)")
        elif best_result.latency_ms < 20:
            recommendations.append(f"✅ Latency is {best_result.latency_ms:.2f} ms (excellent)")
        
        # Compare with other batch sizes
        if len(successful_results) > 1:
            sorted_results = sorted(successful_results, key=lambda x: x.chunks_per_second, reverse=True)
            if sorted_results[0].chunks_per_second > sorted_results[1].chunks_per_second * 1.1:
                recommendations.append(
                    f"✅ {sorted_results[0].batch_size} is significantly better than {sorted_results[1].batch_size}"
                )
        
        # Performance characteristics
        recommendations.append(f"✅ Expected throughput: {best_result.chunks_per_second:.0f} chunks/second")
        recommendations.append(f"✅ Expected latency: {best_result.latency_ms:.0f} ms per batch")
        
        return recommendations


async def main():
    """Main optimization function."""
    print("=" * 80)
    print("ORACLE Batch Size Optimization")
    print("=" * 80)
    print()
    print("Testing batch sizes for embedding generation with 12GB VRAM")
    print("Model: jinaai/jina-embeddings-v5-text-small-retrieval (TEI)")
    print("Dimensions: 1024")
    print()
    
    optimizer = BatchSizeOptimizer()
    
    # Test different batch sizes
    batch_sizes = [16, 32, 64, 128, 256]
    
    print("Testing batch sizes...")
    print()
    
    for batch_size in batch_sizes:
        optimizer.simulate_batch_size_test(batch_size, num_chunks=1000)
    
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
    print(f"  Model: jinaai/jina-embeddings-v5-text-small-retrieval")
    print(f"  Dimensions: 1024")
    print()
    
    if recommendations:
        print("Recommendations:")
        for rec in recommendations:
            print(f"  {rec}")
        print()
    
    # Save results
    results_file = Path("batch_size_optimization_results.json")
    results_data = {
        'optimal_batch_size': optimal_batch_size,
        'max_vram_gb': optimizer.max_vram_gb,
        'model': 'jinaai/jina-embeddings-v5-text-small-retrieval',
        'dimensions': 1024,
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
        print(f"   Latency: {best_result.latency_ms:.2f} ms")
    else:
        print("❌ Batch size optimization FAILED - All batch sizes exceeded VRAM limits")
    
    print()
    print("=" * 80)


if __name__ == "__main__":
    asyncio.run(main())
