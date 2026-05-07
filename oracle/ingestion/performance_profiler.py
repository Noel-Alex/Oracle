"""
ORACLE Performance Profiler (Production Grade)

This module provides comprehensive performance profiling for the ingestion pipeline,
allowing us to measure and optimize each stage.

Key Features:
- Timing metrics for each pipeline stage
- Performance comparison and benchmarking
- Bottleneck detection
- Resource usage tracking
- Performance reporting
"""

import time
import asyncio
from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional, Callable
from contextlib import contextmanager
from functools import wraps
import structlog
from collections import defaultdict
import threading

logger = structlog.get_logger()


@dataclass
class StageMetrics:
    """Metrics for a single pipeline stage."""
    stage_name: str
    total_calls: int = 0
    total_time_seconds: float = 0.0
    min_time_seconds: float = float('inf')
    max_time_seconds: float = 0.0
    errors: int = 0
    last_error: Optional[str] = None
    
    @property
    def avg_time_seconds(self) -> float:
        """Average time per call."""
        return self.total_time_seconds / self.total_calls if self.total_calls > 0 else 0.0
    
    @property
    def calls_per_second(self) -> float:
        """Calls per second."""
        return self.total_calls / self.total_time_seconds if self.total_time_seconds > 0 else 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "stage_name": self.stage_name,
            "total_calls": self.total_calls,
            "total_time_seconds": self.total_time_seconds,
            "avg_time_seconds": self.avg_time_seconds,
            "min_time_seconds": self.min_time_seconds if self.min_time_seconds != float('inf') else 0.0,
            "max_time_seconds": self.max_time_seconds,
            "calls_per_second": self.calls_per_second,
            "errors": self.errors,
            "error_rate": self.errors / self.total_calls if self.total_calls > 0 else 0.0,
            "last_error": self.last_error,
        }


class PerformanceProfiler:
    """
    Performance profiler for the ingestion pipeline.
    
    Features:
    - Stage-level timing metrics
    - Performance comparison
    - Bottleneck detection
    - Resource usage tracking
    - Performance reporting
    """
    
    def __init__(self):
        """Initialize performance profiler."""
        self._stage_metrics: Dict[str, StageMetrics] = {}
        self._stage_lock = threading.Lock()
        self._enabled = True
        
        logger.info("performance_profiler_initialized")
    
    def enable(self):
        """Enable profiling."""
        self._enabled = True
        logger.info("performance_profiler_enabled")
    
    def disable(self):
        """Disable profiling."""
        self._enabled = False
        logger.info("performance_profiler_disabled")
    
    def is_enabled(self) -> bool:
        """Check if profiling is enabled."""
        return self._enabled
    
    @contextmanager
    def profile_stage(self, stage_name: str):
        """
        Context manager for profiling a stage.
        
        Args:
            stage_name: Name of the stage being profiled
            
        Yields:
            None
        """
        if not self._enabled:
            yield
            return
        
        start_time = time.time()
        error = None
        
        try:
            yield
        except Exception as e:
            error = str(e)
            raise
        finally:
            end_time = time.time()
            elapsed = end_time - start_time
            
            with self._stage_lock:
                if stage_name not in self._stage_metrics:
                    self._stage_metrics[stage_name] = StageMetrics(stage_name=stage_name)
                
                metrics = self._stage_metrics[stage_name]
                metrics.total_calls += 1
                metrics.total_time_seconds += elapsed
                metrics.min_time_seconds = min(metrics.min_time_seconds, elapsed)
                metrics.max_time_seconds = max(metrics.max_time_seconds, elapsed)
                
                if error:
                    metrics.errors += 1
                    metrics.last_error = error
    
    def record_stage(self, stage_name: str, elapsed_seconds: float, error: Optional[str] = None):
        """
        Record a stage execution manually.
        
        Args:
            stage_name: Name of the stage
            elapsed_seconds: Time taken for the stage
            error: Optional error message
        """
        if not self._enabled:
            return
        
        with self._stage_lock:
            if stage_name not in self._stage_metrics:
                self._stage_metrics[stage_name] = StageMetrics(stage_name=stage_name)
            
            metrics = self._stage_metrics[stage_name]
            metrics.total_calls += 1
            metrics.total_time_seconds += elapsed_seconds
            metrics.min_time_seconds = min(metrics.min_time_seconds, elapsed_seconds)
            metrics.max_time_seconds = max(metrics.max_time_seconds, elapsed_seconds)
            
            if error:
                metrics.errors += 1
                metrics.last_error = error
    
    def get_stage_metrics(self, stage_name: str) -> Optional[StageMetrics]:
        """
        Get metrics for a specific stage.
        
        Args:
            stage_name: Name of the stage
            
        Returns:
            Stage metrics or None if not found
        """
        with self._stage_lock:
            return self._stage_metrics.get(stage_name)
    
    def get_all_metrics(self) -> Dict[str, StageMetrics]:
        """
        Get metrics for all stages.
        
        Returns:
            Dictionary of stage metrics
        """
        with self._stage_lock:
            return dict(self._stage_metrics)
    
    def get_bottlenecks(self, threshold_seconds: float = 1.0) -> List[Dict[str, Any]]:
        """
        Identify bottlenecks in the pipeline.
        
        Args:
            threshold_seconds: Threshold for considering a stage a bottleneck
            
        Returns:
            List of bottleneck information
        """
        bottlenecks = []
        
        with self._stage_lock:
            for stage_name, metrics in self._stage_metrics.items():
                if metrics.avg_time_seconds > threshold_seconds:
                    bottlenecks.append({
                        "stage_name": stage_name,
                        "avg_time_seconds": metrics.avg_time_seconds,
                        "total_calls": metrics.total_calls,
                        "total_time_seconds": metrics.total_time_seconds,
                        "error_rate": metrics.error_rate,
                    })
        
        # Sort by average time (slowest first)
        bottlenecks.sort(key=lambda x: x["avg_time_seconds"], reverse=True)
        
        return bottlenecks
    
    def get_performance_report(self) -> Dict[str, Any]:
        """
        Generate a comprehensive performance report.
        
        Returns:
            Performance report dictionary
        """
        with self._stage_lock:
            total_calls = sum(m.total_calls for m in self._stage_metrics.values())
            total_time = sum(m.total_time_seconds for m in self._stage_metrics.values())
            
            return {
                "total_stages": len(self._stage_metrics),
                "total_calls": total_calls,
                "total_time_seconds": total_time,
                "overall_calls_per_second": total_calls / total_time if total_time > 0 else 0,
                "stages": {
                    name: metrics.to_dict()
                    for name, metrics in self._stage_metrics.items()
                },
                "bottlenecks": self.get_bottlenecks(),
            }
    
    def reset(self):
        """Reset all metrics."""
        with self._stage_lock:
            self._stage_metrics.clear()
        
        logger.info("performance_profiler_reset")
    
    def print_report(self):
        """Print a formatted performance report."""
        report = self.get_performance_report()
        
        print("\n" + "=" * 80)
        print("PERFORMANCE REPORT")
        print("=" * 80)
        
        print(f"\nOverall Statistics:")
        print(f"  Total Stages: {report['total_stages']}")
        print(f"  Total Calls: {report['total_calls']}")
        print(f"  Total Time: {report['total_time_seconds']:.2f} seconds")
        print(f"  Overall Throughput: {report['overall_calls_per_second']:.2f} calls/second")
        
        print(f"\nStage Performance:")
        print(f"{'Stage':<30} {'Calls':>10} {'Avg (s)':>12} {'Min (s)':>12} {'Max (s)':>12} {'Errors':>10}")
        print("-" * 88)
        
        for stage_name, metrics in report['stages'].items():
            print(
                f"{stage_name:<30} "
                f"{metrics['total_calls']:>10} "
                f"{metrics['avg_time_seconds']:>12.4f} "
                f"{metrics['min_time_seconds']:>12.4f} "
                f"{metrics['max_time_seconds']:>12.4f} "
                f"{metrics['errors']:>10}"
            )
        
        if report['bottlenecks']:
            print(f"\nBottlenecks (avg > 1.0s):")
            for bottleneck in report['bottlenecks']:
                print(f"  - {bottleneck['stage_name']}: {bottleneck['avg_time_seconds']:.4f}s avg")
        else:
            print(f"\nNo bottlenecks detected!")
        
        print("=" * 80)


# Global profiler instance
_global_profiler = PerformanceProfiler()


def get_profiler() -> PerformanceProfiler:
    """Get the global profiler instance."""
    return _global_profiler


def profile_stage(stage_name: str):
    """
    Decorator for profiling a function as a stage.
    
    Args:
        stage_name: Name of the stage
        
    Returns:
        Decorated function
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            profiler = get_profiler()
            with profiler.profile_stage(stage_name):
                return await func(*args, **kwargs)
        
        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            profiler = get_profiler()
            with profiler.profile_stage(stage_name):
                return func(*args, **kwargs)
        
        # Return appropriate wrapper based on whether function is async
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        else:
            return sync_wrapper
    
    return decorator


class PipelineTimer:
    """
    Timer for measuring pipeline execution time.
    
    Features:
    - Stage-level timing
    - Nested timing
    - Performance comparison
    """
    
    def __init__(self, name: str):
        """
        Initialize pipeline timer.
        
        Args:
            name: Name of the timer/pipeline
        """
        self.name = name
        self._start_time: Optional[float] = None
        self._stage_times: Dict[str, float] = {}
        self._current_stage: Optional[str] = None
        self._stage_start_time: Optional[float] = None
        
        logger.info("pipeline_timer_initialized", name=name)
    
    def start(self):
        """Start the timer."""
        self._start_time = time.time()
        logger.info("pipeline_timer_started", name=self.name)
    
    def start_stage(self, stage_name: str):
        """
        Start timing a stage.
        
        Args:
            stage_name: Name of the stage
        """
        if self._current_stage:
            self.end_stage()
        
        self._current_stage = stage_name
        self._stage_start_time = time.time()
        
        logger.debug("stage_started", stage=stage_name)
    
    def end_stage(self):
        """End timing the current stage."""
        if self._current_stage and self._stage_start_time:
            elapsed = time.time() - self._stage_start_time
            self._stage_times[self._current_stage] = elapsed
            
            logger.debug("stage_ended", stage=self._current_stage, elapsed_seconds=elapsed)
            
            self._current_stage = None
            self._stage_start_time = None
    
    def end(self) -> Dict[str, Any]:
        """
        End the timer and get results.
        
        Returns:
            Dictionary with timing results
        """
        if self._current_stage:
            self.end_stage()
        
        total_time = time.time() - self._start_time if self._start_time else 0.0
        
        results = {
            "name": self.name,
            "total_time_seconds": total_time,
            "stage_times": self._stage_times.copy(),
            "stage_percentages": {
                stage: (time / total_time * 100) if total_time > 0 else 0
                for stage, time in self._stage_times.items()
            },
        }
        
        logger.info("pipeline_timer_ended", name=self.name, total_time_seconds=total_time)
        
        return results
    
    def print_results(self):
        """Print timing results."""
        results = self.end()
        
        print(f"\n{'='*80}")
        print(f"Pipeline: {results['name']}")
        print(f"{'='*80}")
        print(f"Total Time: {results['total_time_seconds']:.4f} seconds")
        
        if results['stage_times']:
            print(f"\nStage Breakdown:")
            print(f"{'Stage':<40} {'Time (s)':>12} {'%':>10}")
            print("-" * 64)
            
            for stage, time in results['stage_times'].items():
                percentage = results['stage_percentages'].get(stage, 0)
                print(f"{stage:<40} {time:>12.4f} {percentage:>9.1f}%")
        
        print(f"{'='*80}")
