import pytest

from oracle.worker import CAPABILITY_JETSTREAM, IngestionWorker


class FakeJetStream:
    def __init__(self) -> None:
        self.stream_info_calls: list[str] = []
        self.add_stream_calls: list[object] = []

    async def stream_info(self, name: str) -> dict:
        self.stream_info_calls.append(name)
        raise RuntimeError("missing stream")

    async def add_stream(self, config: object) -> None:
        self.add_stream_calls.append(config)


@pytest.mark.asyncio
async def test_worker_uses_canonical_streams_for_capabilities() -> None:
    worker = IngestionWorker(capabilities={"parsing", "embedding", "extraction"})
    worker.js = FakeJetStream()

    await worker._ensure_streams()

    seen_streams = {cfg.name for cfg in worker.js.add_stream_calls}
    assert seen_streams == {"oracle_ingestion", "oracle_embedding", "oracle_extraction"}

    parsing_cfg = next(cfg for cfg in worker.js.add_stream_calls if cfg.name == "oracle_ingestion")
    assert parsing_cfg.subjects == ["oracle.tasks.ingestion", "oracle.tasks.ingestion.>"]


def test_worker_parsing_capability_uses_ingestion_parse_subject() -> None:
    assert CAPABILITY_JETSTREAM["parsing"]["stream"] == "oracle_ingestion"
    assert CAPABILITY_JETSTREAM["parsing"]["subject"] == "oracle.tasks.ingestion.parse"


def test_worker_disables_telemetry_push_without_coordinator_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ORACLE_COORDINATOR_URL", raising=False)
    worker = IngestionWorker(capabilities={"embedding"})
    assert worker._telemetry_urls == []


def test_worker_builds_telemetry_push_url_from_coordinator_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORACLE_COORDINATOR_URL", "http://command-center:8010/")
    worker = IngestionWorker(capabilities={"embedding"})
    assert worker._telemetry_urls[0] == "http://command-center:8010/api/v1/workers/heartbeat"


def test_worker_adds_host_gateway_fallback_in_docker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ORACLE_COORDINATOR_URL", "http://100.99.119.108:8010")
    monkeypatch.setattr("oracle.worker.os.path.exists", lambda path: path == "/.dockerenv")
    worker = IngestionWorker(capabilities={"embedding"})
    assert worker._telemetry_urls == [
        "http://100.99.119.108:8010/api/v1/workers/heartbeat",
        "http://host.docker.internal:8010/api/v1/workers/heartbeat",
    ]


class FakeConsumerConfig:
    def __init__(self, filter_subject: str, durable_name: str) -> None:
        self.filter_subject = filter_subject
        self.filter_subjects = []
        self.durable_name = durable_name


class FakeConsumerInfo:
    def __init__(self, filter_subject: str, durable_name: str) -> None:
        self.name = durable_name
        self.config = FakeConsumerConfig(filter_subject, durable_name)


class FakeJetStreamConsumers(FakeJetStream):
    async def consumers_info(self, stream_name: str) -> list[FakeConsumerInfo]:
        return [
            FakeConsumerInfo("oracle.tasks.embedding", "existing-embedding"),
            FakeConsumerInfo("oracle.tasks.extraction", "existing-extraction"),
        ]


@pytest.mark.asyncio
async def test_find_existing_consumer_reuses_matching_subject() -> None:
    worker = IngestionWorker(capabilities={"embedding"})
    worker.js = FakeJetStreamConsumers()

    durable = await worker._find_existing_consumer("oracle_embedding", "oracle.tasks.embedding")

    assert durable == "existing-embedding"
