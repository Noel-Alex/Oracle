"""
Prometheus Metrics Collection for Oracle Ingestion Pipeline

This module provides comprehensive metrics tracking for all pipeline components
with focus on entity extraction performance monitoring.
"""

import time
import threading
from typing import Dict, Any, Optional, Callable
from functools import wraps
from contextlib import contextmanager
import structlog

try:
    from prometheus_client import (
        Counter,
        Gauge,
        Histogram,
        start_http_server,
        CollectorRegistry,
        REGISTRY,
    )
    PROMETHEUS_AVAILABLE = True
except ImportError:
    PROMETHEUS_AVAILABLE = False
    logger = structlog.get_logger()
    logger.warning("prometheus_not_available", message="Install prometheus-client for metrics: pip install prometheus-client")

logger = structlog.get_logger()

# Entity Extraction Metrics
if PROMETHEUS_AVAILABLE:
    # Performance Metrics
    entity_extraction_chunks_total = Counter(
        'entity_extraction_chunks_total',
        'Total number of chunks processed',
        ['batch_size', 'model_name']
    )
    
    entity_extraction_chunks_per_second = Gauge(
        'entity_extraction_chunks_per_second',
        'Current processing rate (chunks per second)'
    )
    
    entity_extraction_entities_total = Counter(
        'entity_extraction_entities_total',
        'Total number of entities extracted',
        ['entity_type', 'model_name']
    )
    
    entity_extraction_entities_per_second = Gauge(
        'entity_extraction_entities_per_second',
        'Current entity extraction rate (entities per second)'
    )
    
    entity_extraction_batch_size = Gauge(
        'entity_extraction_batch_size',
        'Current batch size being processed'
    )
    
    entity_extraction_batch_duration_seconds = Histogram(
        'entity_extraction_batch_duration_seconds',
        'Time taken to process each batch',
        buckets=[0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 10.0]
    )
    
    entity_extraction_chunk_duration_seconds = Histogram(
        'entity_extraction_chunk_duration_seconds',
        'Time taken to process each chunk',
        buckets=[0.0001, 0.0005, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5]
    )
    
    # GPU Metrics
    entity_extraction_gpu_utilization_percent = Gauge(
        'entity_extraction_gpu_utilization_percent',
        'GPU utilization percentage',
        ['gpu_id']
    )
    
    entity_extraction_gpu_memory_used_bytes = Gauge(
        'entity_extraction_gpu_memory_used_bytes',
        'GPU memory used in bytes',
        ['gpu_id']
    )
    
    entity_extraction_gpu_memory_allocated_bytes = Gauge(
        'entity_extraction_gpu_memory_allocated_bytes',
        'GPU memory allocated in bytes',
        ['gpu_id']
    )
    
    entity_extraction_gpu_memory_total_bytes = Gauge(
        'entity_extraction_gpu_memory_total_bytes',
        'GPU memory total in bytes',
        ['gpu_id']
    )
    
    # Quality Metrics
    entity_extraction_confidence_mean = Gauge(
        'entity_extraction_confidence_mean',
        'Mean confidence score of extracted entities'
    )
    
    entity_extraction_confidence_distribution = Histogram(
        'entity_extraction_confidence_distribution',
        'Distribution of confidence scores',
        buckets=[0.0, 0.2, 0.4, 0.6, 0.8, 1.0]
    )
    
    # Error Metrics
    entity_extraction_errors_total = Counter(
        'entity_extraction_errors_total',
        'Total number of errors',
        ['error_type', 'model_name']
    )
    
    entity_extraction_retry_attempts_total = Counter(
        'entity_extraction_retry_attempts_total',
        'Total number of retry attempts',
        ['model_name']
    )
    
    entity_extraction_timeout_total = Counter(
        'entity_extraction_timeout_total',
        'Total number of timeouts',
        ['model_name']
    )
    
    # Resource Metrics
    entity_extraction_cpu_usage_percent = Gauge(
        'entity_extraction_cpu_usage_percent',
        'CPU usage percentage'
    )
    
    entity_extraction_memory_used_bytes = Gauge(
        'entity_extraction_memory_used_bytes',
        'Memory used in bytes'
    )
    
    entity_extraction_thread_count = Gauge(
        'entity_extraction_thread_count',
        'Number of active threads'
    )
    
    # Pipeline Metrics
    ingestion_pipeline_documents_total = Counter(
        'ingestion_pipeline_documents_total',
        'Total number of documents processed'
    )
    
    ingestion_pipeline_duration_seconds = Histogram(
        'ingestion_pipeline_duration_seconds',
        'Total pipeline duration',
        buckets=[1.0, 10.0, 60.0, 300.0, 1800.0, 3600.0]
    )
    
    ingestion_pipeline_stage_duration_seconds = Histogram(
        'ingestion_pipeline_stage_duration_seconds',
        'Duration per pipeline stage',
        ['stage'],
        buckets=[0.1, 1.0, 10.0, 60.0, 300.0]
    )
    
    # Component Metrics
    chunking_chunks_total = Counter(
        'chunking_chunks_total',
        'Total number of chunks created'
    )
    
    chunking_chunks_per_second = Gauge(
        'chunking_chunks_per_second',
        'Chunking throughput (chunks per second)'
    )
    
    embedding_chunks_total = Counter(
        'embedding_chunks_total',
        'Total number of chunks embedded'
    )
    
    embedding_chunks_per_second = Gauge(
        'embedding_chunks_per_second',
        'Embedding throughput (chunks per second)'
    )
    
    vector_store_operations_total = Counter(
        'vector_store_operations_total',
        'Total number of vector store operations',
        ['operation_type']
    )
    
    vector_store_operations_per_second = Gauge(
        'vector_store_operations_per_second',
        'Vector store operation rate (operations per second)'
    )


class MetricsCollector:
    """
    Centralized metrics collection for the ingestion pipeline.
    
    Provides thread-safe metrics tracking with automatic cleanup
    and context management for performance monitoring.
    """
    
    def __init__(self, port: int = 8000):
        """
        Initialize metrics collector.
        
        Args:
            port: Port for metrics HTTP server
        """
        self.port = port
        self._server_started = False
        self._lock = threading.Lock()
        
        # Performance tracking
        self._start_times: Dict[str, float] = {}
        self._counters: Dict[str, int] = {}
        
        logger.info("metrics_collector_initialized", port=port)
    
    def start_server(self) -> None:
        """Start Prometheus metrics HTTP server."""
        if not PROMETHEUS_AVAILABLE:
            logger.warning("prometheus_not_available", message="Cannot start metrics server")
            return
        
        with self._lock:
            if self._server_started:
                logger.info("metrics_server_already_running", port=self.port)
                return
            
            try:
                start_http_server(self.port)
                self._server_started = True
                logger.info("metrics_server_started", port=self.port, url=f"http://localhost:{self.port}/metrics")
            except Exception as e:
                logger.error("failed_to_start_metrics_server", error=str(e), exc_info=True)
    
    def stop_server(self) -> None:
        """Stop Prometheus metrics HTTP server."""
        # Note: prometheus_client doesn't provide a clean way to stop the server
        # This is a placeholder for future implementation
        with self._lock:
            if self._server_started:
                self._server_started = False
                logger.info("metrics_server_stopped", port=self.port)
    
    def record_chunk_processed(
        self,
        batch_size: int,
        model_name: str = "urchade/gliner_multi-v2.1",
    ) -> None:
        """Record a chunk being processed."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_chunks_total.labels(
                batch_size=batch_size,
                model_name=model_name,
            ).inc()
            entity_extraction_batch_size.set(batch_size)
    
    def record_entities_extracted(
        self,
        entity_count: int,
        entity_type: str,
        model_name: str = "urchade/gliner_multi-v2.1",
    ) -> None:
        """Record entities being extracted."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_entities_total.labels(
                entity_type=entity_type,
                model_name=model_name,
            ).inc(entity_count)
    
    def record_batch_duration(self, duration: float) -> None:
        """Record batch processing duration."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_batch_duration_seconds.observe(duration)
    
    def record_chunk_duration(self, duration: float) -> None:
        """Record chunk processing duration."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_chunk_duration_seconds.observe(duration)
    
    def record_confidence(self, confidence: float) -> None:
        """Record entity confidence score."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_confidence_distribution.observe(confidence)
    
    def record_error(
        self,
        error_type: str,
        model_name: str = "urchade/gliner_multi-v2.1",
    ) -> None:
        """Record an error occurring."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_errors_total.labels(
                error_type=error_type,
                model_name=model_name,
            ).inc()
    
    def record_retry(self, model_name: str = "urchade/gliner_multi-v2.1") -> None:
        """Record a retry attempt."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_retry_attempts_total.labels(model_name=model_name).inc()
    
    def record_timeout(self, model_name: str = "urchade/gliner_multi-v2.1") -> None:
        """Record a timeout occurring."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_timeout_total.labels(model_name=model_name).inc()
    
    def update_throughput(self, chunks_per_second: float, entities_per_second: float) -> None:
        """Update current throughput metrics."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_chunks_per_second.set(chunks_per_second)
            entity_extraction_entities_per_second.set(entities_per_second)
    
    def update_gpu_metrics(
        self,
        gpu_id: int,
        utilization: float,
        memory_used: int,
        memory_allocated: int,
        memory_total: int,
    ) -> None:
        """Update GPU metrics."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_gpu_utilization_percent.labels(gpu_id=gpu_id).set(utilization)
            entity_extraction_gpu_memory_used_bytes.labels(gpu_id=gpu_id).set(memory_used)
            entity_extraction_gpu_memory_allocated_bytes.labels(gpu_id=gpu_id).set(memory_allocated)
            entity_extraction_gpu_memory_total_bytes.labels(gpu_id=gpu_id).set(memory_total)
    
    def update_confidence_mean(self, mean_confidence: float) -> None:
        """Update mean confidence metric."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_confidence_mean.set(mean_confidence)
    
    def update_resource_metrics(
        self,
        cpu_usage: float,
        memory_used: int,
        thread_count: int,
    ) -> None:
        """Update resource usage metrics."""
        if PROMETHEUS_AVAILABLE:
            entity_extraction_cpu_usage_percent.set(cpu_usage)
            entity_extraction_memory_used_bytes.set(memory_used)
            entity_extraction_thread_count.set(thread_count)
    
    @contextmanager
    def track_operation(self, operation_name: str):
        """Context manager for tracking operation performance."""
        start_time = time.time()
        logger.info("operation_started", operation=operation_name)
        
        try:
            yield
            duration = time.time() - start_time
            logger.info(
                "operation_completed",
                operation=operation_name,
                duration_seconds=duration,
            )
        except Exception as e:
            duration = time.time() - start_time
            logger.error(
                "operation_failed",
                operation=operation_name,
                duration_seconds=duration,
                error=str(e),
                exc_info=True,
            )
            self.record_error(f"{operation_name}_failed")
            raise
    
    @contextmanager
    def track_batch_processing(self, batch_size: int, model_name: str = "urchade/gliner_multi-v2.1"):
        """Context manager for tracking batch processing."""
        start_time = time.time()
        
        try:
            yield
            duration = time.time() - start_time
            self.record_batch_duration(duration)
            logger.info(
                "batch_processing_completed",
                batch_size=batch_size,
                duration_seconds=duration,
                throughput=batch_size / duration,
            )
        except Exception as e:
            duration = time.time() - start_time
            self.record_batch_duration(duration)
            self.record_error("batch_processing_failed", model_name)
            logger.error(
                "batch_processing_failed",
                batch_size=batch_size,
                duration_seconds=duration,
                error=str(e),
                exc_info=True,
            )
            raise


# Global metrics collector instance
_metrics_collector: Optional[MetricsCollector] = None


def get_metrics_collector(port: int = 8000) -> MetricsCollector:
    """Get or create the global metrics collector."""
    global _metrics_collector
    
    if _metrics_collector is None:
        _metrics_collector = MetricsCollector(port=port)
        _metrics_collector.start_server()
    
    return _metrics_collector


def track_performance(operation_name: str):
    """Decorator for tracking function performance."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            collector = get_metrics_collector()
            with collector.track_operation(operation_name):
                return func(*args, **kwargs)
        return wrapper
    return decorator


def track_batch_processing(batch_size: int, model_name: str = "urchade/gliner_multi-v2.1"):
    """Decorator for tracking batch processing performance."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            collector = get_metrics_collector()
            with collector.track_batch_processing(batch_size, model_name):
                return func(*args, **kwargs)
        return wrapper
    return decorator


# GPU Monitoring
try:
    import pynvml
    
    def update_gpu_metrics(collector: Optional[MetricsCollector] = None) -> None:
        """Update GPU metrics from NVIDIA GPU."""
        if collector is None:
            collector = get_metrics_collector()
        
        try:
            pynvml.nvmlInit()
            device_count = pynvml.nvmlDeviceGetCount()
            
            for i in range(device_count):
                handle = pynvml.nvmlDeviceGetHandleByIndex(i)
                
                # GPU Utilization
                utilization = pynvml.nvmlDeviceGetUtilizationRates(handle)
                
                # Memory Usage
                memory_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
                
                collector.update_gpu_metrics(
                    gpu_id=i,
                    utilization=utilization.gpu,
                    memory_used=memory_info.used,
                    memory_allocated=memory_info.used,  # Approximation
                    memory_total=memory_info.total,
                )
        except Exception as e:
            logger.error("failed_to_update_gpu_metrics", error=str(e))
    
    GPU_MONITORING_AVAILABLE = True
except ImportError:
    GPU_MONITORING_AVAILABLE = False
    logger.warning("pynvml_not_available", message="Install pynvml for GPU monitoring: pip install pynvml")
    
    def update_gpu_metrics(collector: Optional[MetricsCollector] = None) -> None:
        """Placeholder when GPU monitoring is not available."""
        pass


# System Resource Monitoring
try:
    import psutil
    
    def update_system_metrics(collector: Optional[MetricsCollector] = None) -> None:
        """Update system resource metrics."""
        if collector is None:
            collector = get_metrics_collector()
        
        try:
            # CPU Usage
            cpu_usage = psutil.cpu_percent()
            
            # Memory Usage
            memory = psutil.virtual_memory()
            
            # Thread Count
            thread_count = psutil.Process().num_threads()
            
            collector.update_resource_metrics(
                cpu_usage=cpu_usage,
                memory_used=memory.used,
                thread_count=thread_count,
            )
        except Exception as e:
            logger.error("failed_to_update_system_metrics", error=str(e))
    
    SYSTEM_MONITORING_AVAILABLE = True
except ImportError:
    SYSTEM_MONITORING_AVAILABLE = False
    logger.warning("psutil_not_available", message="Install psutil for system monitoring: pip install psutil")
    
    def update_system_metrics(collector: Optional[MetricsCollector] = None) -> None:
        """Placeholder when system monitoring is not available."""
        pass


# Async monitoring loop
async def metrics_update_loop(interval: float = 5.0) -> None:
    """Periodically update metrics."""
    import asyncio
    
    collector = get_metrics_collector()
    
    while True:
        try:
            if GPU_MONITORING_AVAILABLE:
                update_gpu_metrics(collector)
            
            if SYSTEM_MONITORING_AVAILABLE:
                update_system_metrics(collector)
            
            await asyncio.sleep(interval)
        except Exception as e:
            logger.error("metrics_update_loop_error", error=str(e))
            await asyncio.sleep(interval)
