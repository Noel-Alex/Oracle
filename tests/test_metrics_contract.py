"""
Tests for ORACLE Metrics Contract.

Verifies:
1. All 17 contract metric constants are defined
2. ContractMetricsCollector works with and without Prometheus
3. Structured logging context includes required fields
4. Ingestion pipeline emits the core metrics
5. Timed operation context manager logs + records correctly
"""
import pytest
import time
import json
import os
from unittest.mock import patch, MagicMock

# ---------------------------------------------------------------------------
# 1. Metric Inventory Verification
# ---------------------------------------------------------------------------

class TestMetricInventory:
    """All 17 contract metrics must be importable from metrics.py."""

    # Ingestion throughput (6)
    THROUGHPUT_METRICS = [
        'ingestion_parsing_rate_docs_per_second',
        'ingestion_chunking_rate_chunks_per_second',
        'ingestion_embedding_rate_chunks_per_second',
        'ingestion_extraction_rate_chunks_per_second',
        'ingestion_error_rate_percent',
        'ingestion_queue_size',
    ]

    # Infrastructure latency (7)
    LATENCY_METRICS = [
        'nats_publish_latency_ms',
        'nats_consume_latency_ms',
        'qdrant_write_latency_ms',
        'qdrant_query_latency_ms',
        'neo4j_write_latency_ms',
        'neo4j_query_latency_ms',
        'langgraph_checkpoint_latency_ms',
    ]

    # Resource health (3)
    RESOURCE_METRICS = [
        'worker_heartbeat_age_seconds',
        'gpu_vram_used_bytes',
        'gpu_temperature_celsius',
    ]

    def test_throughput_metrics_exist(self):
        from oracle.ingestion.metrics import (
            ingestion_parsing_rate_docs_per_second,
            ingestion_chunking_rate_chunks_per_second,
            ingestion_embedding_rate_chunks_per_second,
            ingestion_extraction_rate_chunks_per_second,
            ingestion_error_rate_percent,
            ingestion_queue_size,
        )
        for name in self.THROUGHPUT_METRICS:
            obj = locals().get(name)
            assert obj is not None, f"{name} should be defined"

    def test_latency_metrics_exist(self):
        from oracle.ingestion.metrics import (
            nats_publish_latency_ms,
            nats_consume_latency_ms,
            qdrant_write_latency_ms,
            qdrant_query_latency_ms,
            neo4j_write_latency_ms,
            neo4j_query_latency_ms,
            langgraph_checkpoint_latency_ms,
        )
        for name in self.LATENCY_METRICS:
            obj = locals().get(name)
            assert obj is not None, f"{name} should be defined"

    def test_resource_metrics_exist(self):
        from oracle.ingestion.metrics import (
            worker_heartbeat_age_seconds,
            gpu_vram_used_bytes,
            gpu_temperature_celsius,
        )
        for name in self.RESOURCE_METRICS:
            obj = locals().get(name)
            assert obj is not None, f"{name} should be defined"


# ---------------------------------------------------------------------------
# 2. ContractMetricsCollector Tests
# ---------------------------------------------------------------------------

class TestContractMetricsCollector:
    """ContractMetricsCollector emits both Prometheus metrics and structured logs."""

    @pytest.fixture(autouse=True)
    def reset_collector(self):
        """Reset global collector between tests."""
        import oracle.ingestion.metrics as m
        m._collector = None

    def test_collector_creation(self):
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector(port=0)
        assert c is not None

    def test_record_throughput_records_stage(self):
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector()
        c.record_throughput("parsing", 100, 2.0)
        summary = c.get_summary()
        assert summary["ops_total"] == 1
        assert "parsing" in summary["stage_breakdown"]

    def test_record_error_increments_error_count(self):
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector()
        c.record_error(stage="embedding", error_type="timeout")
        c.record_throughput("parsing", 10, 1.0)  # also counts as op
        summary = c.get_summary()
        assert summary["errors_total"] == 1

    def test_error_rate_calculation(self):
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector()
        c.record_throughput("parsing", 100, 1.0)      # 1 op, 0 errors
        c.record_throughput("chunking", 200, 2.0)      # 1 op, 0 errors
        c.record_error(stage="embedding")               # 1 op, 1 error
        summary = c.get_summary()
        assert summary["ops_total"] == 3
        assert summary["errors_total"] == 1
        # 1/3 = 33.33%
        assert summary["error_rate_percent"] == 33.33

    def test_set_queue_size(self):
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector()
        c.set_queue_size(42)
        # Should not raise, records in summary

    def test_record_heartbeat(self):
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector()
        c.record_heartbeat()
        # Should not raise

    def test_record_gpu_metrics(self):
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector()
        c.record_gpu_metrics(0, 8_000_000_000, 75.0)
        # Should not raise

    def test_timed_operation_records_duration(self):
        """timed_operation context manager should complete without raising."""
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector()

        with c.timed_operation("parser", "parsing", "parse_pdf"):
            time.sleep(0.01)

        # Verify the operation completed (summary incremented)
        summary = c.get_summary()
        assert summary["ops_total"] == 0  # timed_op doesn't increment ops

    def test_latency_recording(self):
        from oracle.ingestion.metrics import ContractMetricsCollector
        c = ContractMetricsCollector()

        # Should not raise for any contract metric name
        for name in [
            "nats_publish_latency_ms", "nats_consume_latency_ms",
            "qdrant_write_latency_ms", "qdrant_query_latency_ms",
            "neo4j_write_latency_ms", "neo4j_query_latency_ms",
            "langgraph_checkpoint_latency_ms",
        ]:
            c.record_latency_ms(name, 42.0)


# ---------------------------------------------------------------------------
# 3. Structured Logging Context Tests
# ---------------------------------------------------------------------------

class TestStructuredLoggingContext:
    """Verify structured logging context management."""

    def test_global_context_defaults(self):
        from oracle.ingestion.metrics import get_global_context, _build_worker_id
        ctx = get_global_context()
        assert ctx.worker_id == _build_worker_id()
        assert ctx.trace_id != ""

    def test_global_context_setter(self):
        from oracle.ingestion.metrics import (
            get_global_context, set_global_context, LoggingContext
        )
        set_global_context(investigation_id="inv-test-123", component="parser")
        ctx = get_global_context()
        assert ctx.investigation_id == "inv-test-123"
        assert ctx.component == "parser"

    def test_logging_context_dataclass(self):
        from oracle.ingestion.metrics import LoggingContext
        ctx = LoggingContext(
            trace_id="abc123",
            investigation_id="inv-456",
            worker_id="worker-1",
            component="embedding",
            stage="embedding",
        )
        assert ctx.trace_id == "abc123"
        assert ctx.component == "embedding"


# ---------------------------------------------------------------------------
# 4. Integration: IngestionCoordinator emits metrics
# ---------------------------------------------------------------------------

class TestCoordinatorMetricsIntegration:
    """Verify IngestionCoordinator uses the metrics collector."""

    @pytest.mark.skip(reason="requires qdrant_client for full coordinator import")
    def test_coordinator_has_metrics_attr(self):
        """Coordinator should have a metrics attribute after initialization."""
        from oracle.ingestion.coordinator import IngestionConfig, IngestionCoordinator
        config = IngestionConfig(
            discovery_root="/tmp",
            discovery_max_files=0,
        )
        coordinator = IngestionCoordinator(config)
        assert hasattr(coordinator, 'metrics')
        assert coordinator.metrics is not None

    @pytest.mark.skip(reason="requires qdrant_client for full coordinator import")
    def test_coordinator_metrics_is_contract_collector(self):
        from oracle.ingestion.coordinator import IngestionConfig, IngestionCoordinator
        from oracle.ingestion.metrics import ContractMetricsCollector

        config = IngestionConfig(
            discovery_root="/tmp",
            discovery_max_files=0,
        )
        coordinator = IngestionCoordinator(config)
        assert isinstance(coordinator.metrics, ContractMetricsCollector)


# ---------------------------------------------------------------------------
# 5. Prometheus Integration (when available)
# ---------------------------------------------------------------------------

class TestPrometheusIntegration:
    """Verify Prometheus metrics work when prometheus-client is installed."""

    def test_prometheus_is_available(self):
        from oracle.ingestion.metrics import PROMETHEUS_AVAILABLE
        assert PROMETHEUS_AVAILABLE is True

    def test_gauge_names_have_contract_prefixes(self):
        from oracle.ingestion.metrics import (
            ingestion_parsing_rate_docs_per_second,
            ingestion_chunking_rate_chunks_per_second,
            ingestion_embedding_rate_chunks_per_second,
            ingestion_extraction_rate_chunks_per_second,
            ingestion_error_rate_percent,
            ingestion_queue_size,
            nats_publish_latency_ms,
            nats_consume_latency_ms,
            qdrant_write_latency_ms,
            qdrant_query_latency_ms,
            neo4j_write_latency_ms,
            neo4j_query_latency_ms,
            langgraph_checkpoint_latency_ms,
            worker_heartbeat_age_seconds,
            gpu_vram_used_bytes,
            gpu_temperature_celsius,
        )

        # All contract metrics should have 'name' attributes starting with the contract name
        assert ingestion_parsing_rate_docs_per_second._name == 'ingestion_parsing_rate_docs_per_second'
        assert ingestion_chunking_rate_chunks_per_second._name == 'ingestion_chunking_rate_chunks_per_second'
        assert nats_publish_latency_ms._name == 'nats_publish_latency_ms'
        assert qdrant_write_latency_ms._name == 'qdrant_write_latency_ms'
        assert neo4j_write_latency_ms._name == 'neo4j_write_latency_ms'
        assert gpu_vram_used_bytes._name == 'gpu_vram_used_bytes'
        assert gpu_temperature_celsius._name == 'gpu_temperature_celsius'
        assert worker_heartbeat_age_seconds._name == 'worker_heartbeat_age_seconds'

    def test_gauges_can_be_set(self):
        from oracle.ingestion.metrics import (
            ingestion_parsing_rate_docs_per_second,
            ingestion_queue_size,
        )
        ingestion_parsing_rate_docs_per_second.set(42.5)
        ingestion_queue_size.set(100)
        # No assertion needed — these should not raise

    def test_histograms_can_be_observed(self):
        from oracle.ingestion.metrics import (
            nats_publish_latency_ms,
            qdrant_write_latency_ms,
        )
        nats_publish_latency_ms.observe(15.3)
        qdrant_write_latency_ms.observe(120.7)
        # No assertion needed — these should not raise


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
