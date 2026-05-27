"""
ORACLE Configuration Management System

Swarm-ready config supporting:
  - Local controller, worker nodes, shared services
  - Multi-environment (dev/staging/production)
  - .env-driven secrets, YAML for non-secret config
  - Merge priority: env_vars > explicit_path > user > machine > env_yaml > defaults > dataclass_defaults

Configuration Hierarchy (highest to lowest priority):
1. Environment variables (ORACLE_*) and dotenv (.env file)
2. Explicit config path (CLI / programmatic override)
3. User config (~/.oracle/config.yaml)
4. Machine config (/etc/oracle/config.yaml)
5. Environment config file (ORACLE_ENV=dev|staging|production)
6. Default config file (oracle/config/defaults.yaml)
7. In-code dataclass defaults
"""

import os
import re
import sys
import yaml
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from dataclasses import dataclass, field, fields, is_dataclass
from enum import Enum
import structlog

log = structlog.get_logger()


class Environment(Enum):
    DEV = "dev"
    STAGING = "staging"
    PRODUCTION = "production"


class MachineType(Enum):
    LAPTOP = "laptop"
    DESKTOP = "desktop"
    SERVER = "server"
    WORKSTATION = "workstation"


class WorkerRole(Enum):
    CONTROLLER = "controller"
    WORKER = "worker"


def _is_secret(value):
    """Heuristic: value key is a secret field name."""
    if isinstance(value, str):
        lower = value.lower()
        return any(kw in lower for kw in ("api_key", "password", "secret", "token"))
    return False


def _load_dotenv(path):
    """Minimal .env loader -- handles KEY=VALUE, comments, empty lines."""
    result = {}
    if not path.exists():
        return result
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        result[key] = val
    return result


# Pattern: ${ENV_VAR_NAME} -- standalone, no surrounding text
_ENV_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def _resolve_env_refs(obj, env):
    """Replace ${FOO} in string values with the env var value, or leave as-is (empty)."""
    if isinstance(obj, dict):
        return {k: _resolve_env_refs(v, env) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_resolve_env_refs(v, env) for v in obj]
    if isinstance(obj, str):
        m = _ENV_REF.match(obj)
        if m:
            return env.get(m.group(1), "")
    return obj


# =============================================================================
# Config dataclasses — every service, worker, queue, and env gets its own section
# =============================================================================

@dataclass
class DirectoryConfig:
    root: str = "/oracle"
    data: str = "/oracle/data"
    corpus: str = "/oracle/corpus"
    investigations: str = "/oracle/investigations"
    logs: str = "/oracle/logs"
    config: str = "/oracle/config"
    migrations: str = "/oracle/migrations"
    test_corpus: str = "/oracle/test_corpus"
    test_corpus_ground_truth: str = "/oracle/test_corpus_ground_truth"


@dataclass
class PostgreSQLConfig:
    host: str = "localhost"
    port: int = 15432
    user: str = "oracle"
    password: str = "changeme_strong_password"
    database: str = "oracle"
    pool_size: int = 10
    pool_max_overflow: int = 20
    pool_timeout: int = 30
    pool_recycle: int = 3600
    connection_timeout: int = 30


@dataclass
class NATSConfig:
    url: str = "nats://localhost:4222"
    connect_timeout: float = 5.0
    reconnect_time_wait: float = 2.0
    max_reconnect_attempts: int = 10
    token: str = ""
    credentials: str = ""
    # Consumer defaults
    max_deliver: int = 3
    ack_wait: float = 30.0
    # Swarm streams
    task_stream: str = "oracle_tasks"
    result_stream: str = "oracle_results"
    agent_stream: str = "oracle_agents"
    # Legacy stream names (backward compat)
    embedding_stream_name: str = "oracle_embeddings"
    embedding_subject_prefix: str = "oracle.embedding."


@dataclass
class LiteLLMConfig:
    host: str = "localhost"
    port: int = 4000
    base_url: str = ""
    master_key: str = ""
    log_level: str = "ERROR"
    config_path: str = "/app/config.yaml"
    timeout: int = 60
    default_model: str = ""
    fallback_models: List[str] = field(default_factory=list)


@dataclass
class Neo4jConfig:
    uri: str = "bolt://localhost:17687"
    username: str = "neo4j"
    password: str = "changeme_strong_password"
    database: str = "neo4j"
    max_pool_size: int = 50
    connection_timeout: int = 30
    max_transaction_retry_time: int = 30


@dataclass
class FalkorDBConfig:
    host: str = "localhost"
    port: int = 17379
    password: str = ""
    graph_name: str = "oracle"


@dataclass
class QdrantConfig:
    host: str = "localhost"
    port: int = 6333
    grpc_port: int = 6334
    url: str = ""
    collection_name: str = "oracle_corpus"
    timeout: int = 60
    prefer_grpc: bool = False
    api_key: str = ""


@dataclass
class EmbeddingConfig:
    host: str = "localhost"
    port: int = 7997
    url: str = ""
    model: str = "jinaai/jina-embeddings-v5-text-small"
    dimension: int = 1024
    batch_size: int = 32
    timeout: int = 120


@dataclass
class EntityExtractionConfig:
    host: str = "localhost"
    port: int = 8001
    url: str = ""
    model: str = "knowledgator/gliner-bi-base-v2.0"
    device: str = "cuda"
    batch_size: int = 32
    confidence_threshold: float = 0.5
    include_spans: bool = True
    max_entities_per_chunk: int = 50


@dataclass
class GroqConfig:
    api_key: str = ""
    model: str = "llama-3.3-70b-versatile"
    max_tokens: int = 8192
    temperature: float = 0.3
    timeout: int = 60


@dataclass
class GeminiConfig:
    api_key: str = ""
    model: str = "gemini-2.5-flash"
    max_tokens: int = 8192
    temperature: float = 0.3
    timeout: int = 60


@dataclass
class OpenRouterConfig:
    api_key: str = ""
    model: str = "anthropic/claude-sonnet-4-5:free"
    max_tokens: int = 8192
    temperature: float = 0.3
    timeout: int = 60


@dataclass
class ModelRoutingConfig:
    primary_provider: str = "groq"
    fallback_provider: str = "gemini"
    tertiary_provider: str = "openrouter"
    max_retries: int = 3
    retry_delay: float = 1.0
    exponential_backoff: bool = True


@dataclass
class WorkerConfig:
    role: str = "controller"
    worker_id: str = ""
    capabilities: List[str] = field(default_factory=lambda: ["parsing", "_embedding", "extraction"])
    max_concurrent_tasks: int = 4
    health_port: int = 8080
    heartbeat_interval: int = 30
    graceful_shutdown_timeout: int = 30
    queues: List[str] = field(default_factory=lambda: ["oracle.tasks.*"])
    result_subject_prefix: str = "oracle.results."


@dataclass
class IngestionConfig:
    workers: int = 4
    batch_size: int = 32
    chunk_size: int = 512
    chunk_overlap: int = 64
    max_queue_size: int = 500
    parse_timeout: int = 300
    embed_timeout: int = 120
    extract_timeout: int = 60


@dataclass
class GPUConfig:
    device: str = "cuda"
    mutex_timeout: int = 300
    max_vram_usage_gb: float = 12.0
    enable_flash_attention: bool = True
    enable_quantization: bool = True
    quantization_bits: int = 4


@dataclass
class VisualizationConfig:
    server_port: int = 8765
    max_nodes: int = 3000
    auto_open_browser: bool = True
    bloom_strength: float = 0.8
    bloom_radius: float = 0.6
    bloom_threshold: float = 0.1


@dataclass
class ReportingConfig:
    min_confidence: float = 0.6
    citation_style: str = "inline"
    include_appendix: bool = True
    max_report_size_mb: float = 100.0


@dataclass
class LoggingConfig:
    level: str = "INFO"
    format: str = "json"
    file: bool = True
    console: bool = True
    max_file_size_mb: float = 100.0
    backup_count: int = 5


@dataclass
class TestingConfig:
    enabled: bool = True
    coverage_target: float = 0.8
    parallel_workers: int = 4
    timeout: int = 300


@dataclass
class OracleConfig:
    environment: Environment = Environment.DEV
    machine_type: MachineType = MachineType.LAPTOP

    directories: DirectoryConfig = field(default_factory=DirectoryConfig)
    postgres: PostgreSQLConfig = field(default_factory=PostgreSQLConfig)
    nats: NATSConfig = field(default_factory=NATSConfig)
    litellm: LiteLLMConfig = field(default_factory=LiteLLMConfig)
    neo4j: Neo4jConfig = field(default_factory=Neo4jConfig)
    falkordb: FalkorDBConfig = field(default_factory=FalkorDBConfig)
    graph_database_backend: str = "falkordb"
    qdrant: QdrantConfig = field(default_factory=QdrantConfig)
    embedding: EmbeddingConfig = field(default_factory=EmbeddingConfig)
    entity_extraction: EntityExtractionConfig = field(default_factory=EntityExtractionConfig)
    groq: GroqConfig = field(default_factory=GroqConfig)
    gemini: GeminiConfig = field(default_factory=GeminiConfig)
    openrouter: OpenRouterConfig = field(default_factory=OpenRouterConfig)
    model_routing: ModelRoutingConfig = field(default_factory=ModelRoutingConfig)
    worker: WorkerConfig = field(default_factory=WorkerConfig)
    ingestion: IngestionConfig = field(default_factory=IngestionConfig)
    gpu: GPUConfig = field(default_factory=GPUConfig)
    visualization: VisualizationConfig = field(default_factory=VisualizationConfig)
    reporting: ReportingConfig = field(default_factory=ReportingConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    testing: TestingConfig = field(default_factory=TestingConfig)


# =============================================================================
# ConfigManager — loads, merges, validates, converts
# =============================================================================


class ConfigManager:
    def __init__(self, config_path=None):
        self.explicit_path = config_path
        self._config = None
        self._config_sources = {}

    # -- public ---------------------------------------------------------------

    def load(self):
        if self._config is not None:
            return self._config

        log.info("loading_config")
        self._config_sources.clear()

        # Sources in ascending priority
        self._load_defaults()
        self._load_environment()
        self._load_machine_config()
        self._load_user_config()
        self._load_explicit_config()

        merged = self._merge_configs()

        # Env vars on top (highest priority overlay)
        merged = self._apply_env_overlay(merged)

        self._validate_config(merged)
        self._config = self._dict_to_config(merged)

        log.info("config_loaded",
                 environment=self._config.environment.value,
                 machine_type=self._config.machine_type.value)
        return self._config

    # -- source loaders -------------------------------------------------------

    def _load_defaults(self):
        defaults_path = Path(__file__).parent / "config" / "defaults.yaml"
        if defaults_path.exists():
            with open(defaults_path) as f:
                self._config_sources["defaults"] = yaml.safe_load(f) or {}
        else:
            self._config_sources["defaults"] = {}

    def _load_environment(self):
        env_name = os.getenv("ORACLE_ENV", "dev").lower()
        env_path = Path(__file__).parent / "config" / f"{env_name}.yaml"
        if env_path.exists():
            with open(env_path) as f:
                data = yaml.safe_load(f) or {}
            data["environment"] = env_name
            self._config_sources["environment"] = data
        else:
            self._config_sources["environment"] = {}

    def _load_machine_config(self):
        machine_path = Path("/etc/oracle/config.yaml")
        if machine_path.exists():
            with open(machine_path) as f:
                self._config_sources["machine"] = yaml.safe_load(f) or {}
        else:
            self._config_sources["machine"] = {}

    def _load_user_config(self):
        user_path = Path.home() / ".oracle" / "config.yaml"
        if user_path.exists():
            with open(user_path) as f:
                self._config_sources["user"] = yaml.safe_load(f) or {}
        else:
            self._config_sources["user"] = {}

    def _load_explicit_config(self):
        if self.explicit_path:
            p = Path(self.explicit_path)
            if p.exists():
                with open(p) as f:
                    self._config_sources["explicit"] = yaml.safe_load(f) or {}
            else:
                raise FileNotFoundError(f"Config file not found: {p}")
        else:
            self._config_sources["explicit"] = {}

    # -- env overlay (highest priority) ---------------------------------------

    def _apply_env_overlay(self, merged):
        env = {}
        # Load .env files: project root .env > ~/.oracle/.env
        for p in [Path.cwd() / ".env", Path.home() / ".oracle" / ".env"]:
            env.update(_load_dotenv(p))
        # OS environ wins over .env for same key
        env.update(os.environ)

        # Resolve ${PLACEHOLDER} in the whole merged tree
        merged = _resolve_env_refs(merged, env)

        # Map ORACLE_* and provider env vars into config sections
        section_key_map = {
            ("ORACLE_ENV",): (["environment"], None),
            ("ORACLE_MACHINE_TYPE",): (["machine_type"], None),
            ("ORACLE_WORKER_ROLE",): (["worker", "role"], None),
            ("ORACLE_WORKER_ID",): (["worker", "worker_id"], None),
            ("ORACLE_WORKER_CAPABILITIES",): (["worker", "capabilities"], "comma"),
            ("ORACLE_MAX_CONCURRENT_TASKS",): (["worker", "max_concurrent_tasks"], int),
            ("ORACLE_HEALTH_PORT",): (["worker", "health_port"], int),
            ("ORACLE_HEARTBEAT_INTERVAL",): (["worker", "heartbeat_interval"], int),
            ("ORACLE_NATS_URL",): (["nats", "url"], None),
            ("ORACLE_QDRANT_URL",): (["qdrant", "url"], None),
            ("ORACLE_QDRANT_HOST",): (["qdrant", "host"], None),
            ("ORACLE_QDRANT_PORT",): (["qdrant", "port"], int),
            ("ORACLE_QDRANT_API_KEY",): (["qdrant", "api_key"], None),
            ("ORACLE_NEO4J_URI",): (["neo4j", "uri"], None),
            ("GRAPH_DATABASE_BACKEND",): (["graph_database_backend"], None),
            ("FALKORDB_HOST",): (["falkordb", "host"], None),
            ("FALKORDB_PORT",): (["falkordb", "port"], int),
            ("FALKORDB_PASSWORD",): (["falkordb", "password"], None),
            ("FALKORDB_GRAPH_NAME",): (["falkordb", "graph_name"], None),
            ("ORACLE_TEI_URL",): (["embedding", "url"], None),
            ("ORACLE_GLINER_URL",): (["entity_extraction", "url"], None),
            ("GROQ_API_KEY",): (["groq", "api_key"], None),
            ("GEMINI_API_KEY",): (["gemini", "api_key"], None),
            ("GOOGLE_API_KEY",): (["gemini", "api_key"], None),
            ("OPENROUTER_API_KEY",): (["openrouter", "api_key"], None),
            ("LITELLM_MASTER_KEY",): (["litellm", "master_key"], None),
            ("LITELLM_LOG",): (["litellm", "log_level"], None),
            ("NEO4J_PASSWORD",): (["neo4j", "password"], None),
            ("NEO4J_USER",): (["neo4j", "username"], None),
            ("POSTGRES_USER",): (["postgres", "user"], None),
            ("POSTGRES_PASSWORD",): (["postgres", "password"], None),
            ("POSTGRES_DB",): (["postgres", "database"], None),
        }

        for env_keys, (cfg_path, converter) in section_key_map.items():
            val = None
            for ek in env_keys:
                if ek in env:
                    val = env[ek]
                    break
            if val is None:
                continue

            target = merged
            for key in cfg_path[:-1]:
                if key not in target or not isinstance(target[key], dict):
                    target[key] = {}
                target = target[key]

            last_key = cfg_path[-1]
            if converter == int:
                try:
                    val = int(val)
                except ValueError:
                    log.warning("env_var_int_parse_error", env_var=env_keys[0], value=val)
                    continue
            elif converter == float:
                try:
                    val = float(val)
                except ValueError:
                    continue

            if converter == "comma" and isinstance(val, str):
                val = [c.strip() for c in val.split(",") if c.strip()]
            # Skip empty env var values for secret keys
            if _is_secret(last_key) and val == "":
                continue

            target[last_key] = val

        return merged

    # -- merge ----------------------------------------------------------------

    def _merge_configs(self):
        priority = ["defaults", "environment", "machine", "user", "explicit"]
        merged = {}
        for src in priority:
            src_data = self._config_sources.get(src, {})
            merged = self._deep_merge(merged, src_data)
        return merged

    def _deep_merge(self, base, override):
        result = base.copy()
        for key, val in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(val, dict):
                result[key] = self._deep_merge(result[key], val)
            else:
                result[key] = val
        return result

    # -- validation -----------------------------------------------------------

    def _validate_config(self, config):
        required_sections = [
            "directories", "postgres", "nats", "neo4j",
            "qdrant", "embedding", "entity_extraction",
            "model_routing", "ingestion", "gpu",
            "worker", "litellm",
        ]
        for sec in required_sections:
            if sec not in config:
                raise ValueError(f"Missing required configuration section: {sec}")

        missing_secrets = []
        secret_paths = [
            ("neo4j", "password", "NEO4J_PASSWORD"),
            ("postgres", "password", "POSTGRES_PASSWORD"),
        ]
        for section, key, env_name in secret_paths:
            val = config.get(section, {}).get(key, "")
            if not val:
                missing_secrets.append(env_name)

        if missing_secrets:
            raise ValueError(
                "Missing required secrets. Set these environment variables or in .env: "
                + ", ".join(missing_secrets)
            )

        providers_empty = []
        for prov, key_name in [("groq", "GROQ_API_KEY"), ("gemini", "GEMINI_API_KEY"),
                                ("openrouter", "OPENROUTER_API_KEY")]:
            if not config.get(prov, {}).get("api_key"):
                providers_empty.append(key_name)
        if providers_empty:
            log.warning("missing_provider_keys", keys=providers_empty)

        gpu_device = config.get("gpu", {}).get("device", "cuda")
        if gpu_device not in ("cuda", "cpu"):
            raise ValueError(f"Invalid GPU device: {gpu_device}")

        env_val = config.get("environment", "dev")
        if env_val not in ("dev", "staging", "production"):
            raise ValueError(f"Invalid environment: {env_val}")

        role_val = config.get("worker", {}).get("role", "controller")
        if role_val not in ("controller", "worker"):
            raise ValueError(f"Invalid worker.role: {role_val}")

        log.info("config_validated")

    # -- dict to dataclass ----------------------------------------------------

    def _dict_to_config(self, d):
        def _safe(dc_type, sub_dict):
            kw = {}
            for f in fields(dc_type):
                raw = sub_dict.get(f.name)
                if raw is None:
                    continue
                if is_dataclass(f.type) and isinstance(raw, dict):
                    kw[f.name] = _safe(f.type, raw)
                elif f.type == Environment and isinstance(raw, str):
                    kw[f.name] = Environment(raw)
                elif f.type == MachineType and isinstance(raw, str):
                    kw[f.name] = MachineType(raw)
                else:
                    kw[f.name] = raw
            return dc_type(**kw)

        # Auto-derive worker_id
        worker = d.get("worker", {})
        if not worker.get("worker_id"):
            worker["worker_id"] = f"{os.uname().nodename}-{os.getpid()}"

        # Auto-derive litellm base_url
        llm = d.get("litellm", {})
        if not llm.get("base_url") and llm.get("host") and llm.get("port"):
            llm["base_url"] = "http://{}:{}".format(llm["host"], llm["port"])

        # Auto-derive qdrant url
        qd = d.get("qdrant", {})
        if not qd.get("url"):
            qh = qd.get("host", "localhost")
            qp = qd.get("port", 6333)
            qd["url"] = "http://{}:{}".format(qh, qp)

        return OracleConfig(
            environment=Environment(d.get("environment", "dev")),
            machine_type=MachineType(d.get("machine_type", "laptop")),
            directories=_safe(DirectoryConfig, d.get("directories", {})),
            postgres=_safe(PostgreSQLConfig, d.get("postgres", {})),
            nats=_safe(NATSConfig, d.get("nats", {})),
            litellm=_safe(LiteLLMConfig, d.get("litellm", {})),
            neo4j=_safe(Neo4jConfig, d.get("neo4j", {})),
            falkordb=_safe(FalkorDBConfig, d.get("falkordb", {})),
            graph_database_backend=d.get("graph_database_backend", "falkordb"),
            qdrant=_safe(QdrantConfig, d.get("qdrant", {})),
            embedding=_safe(EmbeddingConfig, d.get("embedding", {})),
            entity_extraction=_safe(EntityExtractionConfig, d.get("entity_extraction", {})),
            groq=_safe(GroqConfig, d.get("groq", {})),
            gemini=_safe(GeminiConfig, d.get("gemini", {})),
            openrouter=_safe(OpenRouterConfig, d.get("openrouter", {})),
            model_routing=_safe(ModelRoutingConfig, d.get("model_routing", {})),
            worker=_safe(WorkerConfig, d.get("worker", {})),
            ingestion=_safe(IngestionConfig, d.get("ingestion", {})),
            gpu=_safe(GPUConfig, d.get("gpu", {})),
            visualization=_safe(VisualizationConfig, d.get("visualization", {})),
            reporting=_safe(ReportingConfig, d.get("reporting", {})),
            logging=_safe(LoggingConfig, d.get("logging", {})),
            testing=_safe(TestingConfig, d.get("testing", {})),
        )

    # -- dataclass to dict ----------------------------------------------------

    def _config_to_dict(self, config):
        return {
            "environment": config.environment.value,
            "machine_type": config.machine_type.value,
            "directories": {f.name: getattr(config.directories, f.name) for f in fields(DirectoryConfig)},
            "postgres": {f.name: getattr(config.postgres, f.name) for f in fields(PostgreSQLConfig)},
            "nats": {f.name: getattr(config.nats, f.name) for f in fields(NATSConfig)},
            "litellm": {f.name: getattr(config.litellm, f.name) for f in fields(LiteLLMConfig)},
            "neo4j": {f.name: getattr(config.neo4j, f.name) for f in fields(Neo4jConfig)},
            "falkordb": {f.name: getattr(config.falkordb, f.name) for f in fields(FalkorDBConfig)},
            "graph_database_backend": config.graph_database_backend,
            "qdrant": {f.name: getattr(config.qdrant, f.name) for f in fields(QdrantConfig)},
            "embedding": {f.name: getattr(config.embedding, f.name) for f in fields(EmbeddingConfig)},
            "entity_extraction": {f.name: getattr(config.entity_extraction, f.name) for f in fields(EntityExtractionConfig)},
            "groq": {f.name: getattr(config.groq, f.name) for f in fields(GroqConfig)},
            "gemini": {f.name: getattr(config.gemini, f.name) for f in fields(GeminiConfig)},
            "openrouter": {f.name: getattr(config.openrouter, f.name) for f in fields(OpenRouterConfig)},
            "model_routing": {f.name: getattr(config.model_routing, f.name) for f in fields(ModelRoutingConfig)},
            "worker": {f.name: getattr(config.worker, f.name) for f in fields(WorkerConfig)},
            "ingestion": {f.name: getattr(config.ingestion, f.name) for f in fields(IngestionConfig)},
            "gpu": {f.name: getattr(config.gpu, f.name) for f in fields(GPUConfig)},
            "visualization": {f.name: getattr(config.visualization, f.name) for f in fields(VisualizationConfig)},
            "reporting": {f.name: getattr(config.reporting, f.name) for f in fields(ReportingConfig)},
            "logging": {f.name: getattr(config.logging, f.name) for f in fields(LoggingConfig)},
            "testing": {f.name: getattr(config.testing, f.name) for f in fields(TestingConfig)},
        }

    # -- save / get / reload / validate public --------------------------------

    def save(self, config, path=None):
        if path is None:
            path = Path.home() / ".oracle" / "config.yaml"
        else:
            path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        d = self._config_to_dict(config)
        with open(path, "w") as f:
            yaml.dump(d, f, default_flow_style=False)
        log.info("config_saved", path=str(path))

    def get(self):
        if self._config is None:
            return self.load()
        return self._config

    def reload(self):
        self._config = None
        return self.load()

    def validate(self):
        try:
            config = self.get()
            self._validate_config(self._config_to_dict(config))
            return True
        except Exception as e:
            log.error("config_validation_failed", error=str(e))
            return False


# -- Module-level helpers -------------------------------------------------------

_config_manager = None


def get_config(config_path=None):
    global _config_manager
    if _config_manager is None:
        _config_manager = ConfigManager(config_path)
    return _config_manager.get()


def reload_config(config_path=None):
    global _config_manager
    _config_manager = ConfigManager(config_path)
    return _config_manager.load()


def save_config(config, path=None):
    global _config_manager
    if _config_manager is None:
        _config_manager = ConfigManager()
    _config_manager.save(config, path)
