"""
ORACLE Configuration Management System

This module provides a comprehensive configuration management system for ORACLE
that supports multiple environments, machines, and configuration sources.

Configuration Hierarchy (highest to lowest priority):
1. User config (~/.oracle/config.yaml)
2. Machine config (/etc/oracle/config.yaml)
3. Environment config (ORACLE_ENV=dev|staging|production)
4. Default config (oracle/config/defaults.yaml)

All configs are merged with higher priority overriding lower priority.
"""

import os
import yaml
from pathlib import Path
from typing import Any, Dict, Optional
from dataclasses import dataclass, field
from enum import Enum
import structlog

log = structlog.get_logger()


class Environment(Enum):
    """ORACLE deployment environments."""
    DEV = "dev"
    STAGING = "staging"
    PRODUCTION = "production"


class MachineType(Enum):
    """ORACLE machine types."""
    LAPTOP = "laptop"
    DESKTOP = "desktop"
    SERVER = "server"
    WORKSTATION = "workstation"


@dataclass
class DirectoryConfig:
    """Directory configuration."""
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
class Neo4jConfig:
    """Neo4j configuration."""
    uri: str = "bolt://localhost:7687"
    username: str = "neo4j"
    password: str = "changeme_strong_password"
    database: str = "neo4j"
    max_pool_size: int = 50
    connection_timeout: int = 30
    max_transaction_retry_time: int = 30


@dataclass
class QdrantConfig:
    """Qdrant configuration."""
    host: str = "localhost"
    port: int = 6333
    grpc_port: int = 6334
    collection_name: str = "oracle_corpus"
    timeout: int = 60
    prefer_grpc: bool = False


@dataclass
class EmbeddingConfig:
    """Embedding configuration."""
    host: str = "localhost"
    port: int = 7997
    model: str = "jinaai/jina-embeddings-v5-text-small"
    dimension: int = 1024
    batch_size: int = 32
    timeout: int = 120


@dataclass
class EntityExtractionConfig:
    """Entity extraction configuration."""
    model: str = "fastino/gliner2-base-v1"
    device: str = "cuda"  # or "cpu"
    batch_size: int = 8
    confidence_threshold: float = 0.5
    include_spans: bool = True
    max_entities_per_chunk: int = 50


@dataclass
class GroqConfig:
    """Groq API configuration."""
    api_key: str = ""
    model: str = "llama-3.3-70b-versatile"
    max_tokens: int = 8192
    temperature: float = 0.3
    timeout: int = 60


@dataclass
class GeminiConfig:
    """Gemini API configuration."""
    api_key: str = ""
    model: str = "gemini-2.5-flash"
    max_tokens: int = 8192
    temperature: float = 0.3
    timeout: int = 60


@dataclass
class OpenRouterConfig:
    """OpenRouter API configuration."""
    api_key: str = ""
    model: str = "anthropic/claude-sonnet-4-5:free"
    max_tokens: int = 8192
    temperature: float = 0.3
    timeout: int = 60


@dataclass
class ModelRoutingConfig:
    """Model routing configuration."""
    primary_provider: str = "groq"  # groq|gemini|openrouter
    fallback_provider: str = "gemini"
    tertiary_provider: str = "openrouter"
    max_retries: int = 3
    retry_delay: float = 1.0
    exponential_backoff: bool = True


@dataclass
class IngestionConfig:
    """Ingestion configuration."""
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
    """GPU configuration."""
    device: str = "cuda"  # or "cpu"
    mutex_timeout: int = 300
    max_vram_usage_gb: float = 12.0
    enable_flash_attention: bool = True
    enable_quantization: bool = True
    quantization_bits: int = 4


@dataclass
class VisualizationConfig:
    """Visualization configuration."""
    server_port: int = 8765
    max_nodes: int = 3000
    auto_open_browser: bool = True
    bloom_strength: float = 0.8
    bloom_radius: float = 0.6
    bloom_threshold: float = 0.1


@dataclass
class ReportingConfig:
    """Reporting configuration."""
    min_confidence: float = 0.6
    citation_style: str = "inline"  # inline|footnote|endnote
    include_appendix: bool = True
    max_report_size_mb: float = 100.0


@dataclass
class LoggingConfig:
    """Logging configuration."""
    level: str = "INFO"  # DEBUG|INFO|WARNING|ERROR
    format: str = "json"  # json|console
    file: bool = True
    console: bool = True
    max_file_size_mb: float = 100.0
    backup_count: int = 5


@dataclass
class TestingConfig:
    """Testing configuration."""
    enabled: bool = True
    coverage_target: float = 0.8
    parallel_workers: int = 4
    timeout: int = 300


@dataclass
class OracleConfig:
    """Complete ORACLE configuration."""
    # Environment
    environment: Environment = Environment.DEV
    machine_type: MachineType = MachineType.LAPTOP
    
    # Directories
    directories: DirectoryConfig = field(default_factory=DirectoryConfig)
    
    # Services
    neo4j: Neo4jConfig = field(default_factory=Neo4jConfig)
    qdrant: QdrantConfig = field(default_factory=QdrantConfig)
    
    # Models
    embedding: EmbeddingConfig = field(default_factory=EmbeddingConfig)
    entity_extraction: EntityExtractionConfig = field(default_factory=EntityExtractionConfig)
    
    # API Providers
    groq: GroqConfig = field(default_factory=GroqConfig)
    gemini: GeminiConfig = field(default_factory=GeminiConfig)
    openrouter: OpenRouterConfig = field(default_factory=OpenRouterConfig)
    model_routing: ModelRoutingConfig = field(default_factory=ModelRoutingConfig)
    
    # System
    ingestion: IngestionConfig = field(default_factory=IngestionConfig)
    gpu: GPUConfig = field(default_factory=GPUConfig)
    visualization: VisualizationConfig = field(default_factory=VisualizationConfig)
    reporting: ReportingConfig = field(default_factory=ReportingConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    testing: TestingConfig = field(default_factory=TestingConfig)


class ConfigManager:
    """Configuration manager for ORACLE."""
    
    def __init__(self, config_path: Optional[str] = None):
        """
        Initialize configuration manager.
        
        Args:
            config_path: Optional path to config file. If not provided,
                       loads from default locations.
        """
        self.config_path = config_path
        self._config: Optional[OracleConfig] = None
        self._config_sources: Dict[str, Any] = {}
    
    def load(self) -> OracleConfig:
        """
        Load configuration from all sources.
        
        Returns:
            Complete ORACLE configuration
        """
        if self._config is not None:
            return self._config
        
        log.info("loading_config")
        
        # Load from all sources
        self._load_defaults()
        self._load_environment()
        self._load_machine_config()
        self._load_user_config()
        self._load_explicit_config()
        
        # Merge configs (higher priority overrides lower)
        merged = self._merge_configs()
        
        # Validate config
        self._validate_config(merged)
        
        # Convert to dataclass
        self._config = self._dict_to_config(merged)
        
        log.info("config_loaded", 
                 environment=self._config.environment.value,
                 machine_type=self._config.machine_type.value)
        
        return self._config
    
    def _load_defaults(self):
        """Load default configuration."""
        defaults_path = Path(__file__).parent / "config" / "defaults.yaml"
        
        if defaults_path.exists():
            with open(defaults_path, 'r') as f:
                self._config_sources['defaults'] = yaml.safe_load(f)
            log.debug("loaded_defaults", path=str(defaults_path))
        else:
            self._config_sources['defaults'] = {}
            log.warning("defaults_not_found", path=str(defaults_path))
    
    def _load_environment(self):
        """Load environment-specific configuration."""
        env = os.getenv("ORACLE_ENV", "dev").lower()
        env_path = Path(__file__).parent / "config" / f"{env}.yaml"
        
        if env_path.exists():
            with open(env_path, 'r') as f:
                self._config_sources['environment'] = yaml.safe_load(f)
            log.debug("loaded_environment", env=env, path=str(env_path))
        else:
            self._config_sources['environment'] = {}
            log.warning("environment_config_not_found", env=env, path=str(env_path))
    
    def _load_machine_config(self):
        """Load machine-specific configuration."""
        machine_config_path = Path("/etc/oracle/config.yaml")
        
        if machine_config_path.exists():
            with open(machine_config_path, 'r') as f:
                self._config_sources['machine'] = yaml.safe_load(f)
            log.debug("loaded_machine_config", path=str(machine_config_path))
        else:
            self._config_sources['machine'] = {}
            log.debug("machine_config_not_found", path=str(machine_config_path))
    
    def _load_user_config(self):
        """Load user-specific configuration."""
        user_config_path = Path.home() / ".oracle" / "config.yaml"
        
        if user_config_path.exists():
            with open(user_config_path, 'r') as f:
                self._config_sources['user'] = yaml.safe_load(f)
            log.debug("loaded_user_config", path=str(user_config_path))
        else:
            self._config_sources['user'] = {}
            log.debug("user_config_not_found", path=str(user_config_path))
    
    def _load_explicit_config(self):
        """Load explicitly provided config."""
        if self.config_path:
            config_path = Path(self.config_path)
            if config_path.exists():
                with open(config_path, 'r') as f:
                    self._config_sources['explicit'] = yaml.safe_load(f)
                log.debug("loaded_explicit_config", path=str(config_path))
            else:
                raise FileNotFoundError(f"Config file not found: {config_path}")
        else:
            self._config_sources['explicit'] = {}
    
    def _merge_configs(self) -> Dict[str, Any]:
        """
        Merge all configuration sources.
        
        Returns:
            Merged configuration dictionary
        """
        # Priority order (highest to lowest)
        sources = [
            'explicit',
            'user',
            'machine',
            'environment',
            'defaults',
        ]
        
        merged = {}
        
        for source in sources:
            source_config = self._config_sources.get(source, {})
            merged = self._deep_merge(merged, source_config)
        
        return merged
    
    def _deep_merge(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """
        Deep merge two dictionaries.
        
        Args:
            base: Base dictionary
            override: Override dictionary
            
        Returns:
            Merged dictionary
        """
        result = base.copy()
        
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = value
        
        return result
    
    def _validate_config(self, config: Dict[str, Any]):
        """
        Validate configuration.
        
        Args:
            config: Configuration dictionary to validate
            
        Raises:
            ValueError: If configuration is invalid
        """
        # Validate required fields
        required_fields = [
            'directories',
            'neo4j',
            'qdrant',
            'embedding',
            'entity_extraction',
            'groq',
            'gemini',
            'openrouter',
            'model_routing',
            'ingestion',
            'gpu',
            'visualization',
            'reporting',
            'logging',
            'testing',
        ]
        
        for field in required_fields:
            if field not in config:
                raise ValueError(f"Missing required configuration field: {field}")
        
        # Validate API keys
        if not config.get('groq', {}).get('api_key'):
            log.warning("groq_api_key_missing")
        
        if not config.get('gemini', {}).get('api_key'):
            log.warning("gemini_api_key_missing")
        
        if not config.get('openrouter', {}).get('api_key'):
            log.warning("openrouter_api_key_missing")
        
        # Validate Neo4j password
        if config.get('neo4j', {}).get('password') == 'changeme_strong_password':
            log.warning("neo4j_password_not_changed")
        
        # Validate GPU settings
        if config.get('gpu', {}).get('device') not in ['cuda', 'cpu']:
            raise ValueError(f"Invalid GPU device: {config.get('gpu', {}).get('device')}")
        
        # Validate embedding dimension
        embedding_dim = config.get('embedding', {}).get('dimension')
        if embedding_dim not in [768, 1024, 1536]:
            log.warning("unusual_embedding_dimension", dimension=embedding_dim)
        
        log.info("config_validated")
    
    def _dict_to_config(self, config_dict: Dict[str, Any]) -> OracleConfig:
        """
        Convert configuration dictionary to OracleConfig dataclass.
        
        Args:
            config_dict: Configuration dictionary
            
        Returns:
            OracleConfig instance
        """
        return OracleConfig(
            environment=Environment(config_dict.get('environment', 'dev')),
            machine_type=MachineType(config_dict.get('machine_type', 'laptop')),
            directories=DirectoryConfig(**config_dict.get('directories', {})),
            neo4j=Neo4jConfig(**config_dict.get('neo4j', {})),
            qdrant=QdrantConfig(**config_dict.get('qdrant', {})),
            embedding=EmbeddingConfig(**config_dict.get('embedding', {})),
            entity_extraction=EntityExtractionConfig(**config_dict.get('entity_extraction', {})),
            groq=GroqConfig(**config_dict.get('groq', {})),
            gemini=GeminiConfig(**config_dict.get('gemini', {})),
            openrouter=OpenRouterConfig(**config_dict.get('openrouter', {})),
            model_routing=ModelRoutingConfig(**config_dict.get('model_routing', {})),
            ingestion=IngestionConfig(**config_dict.get('ingestion', {})),
            gpu=GPUConfig(**config_dict.get('gpu', {})),
            visualization=VisualizationConfig(**config_dict.get('visualization', {})),
            reporting=ReportingConfig(**config_dict.get('reporting', {})),
            logging=LoggingConfig(**config_dict.get('logging', {})),
            testing=TestingConfig(**config_dict.get('testing', {})),
        )
    
    def save(self, config: OracleConfig, path: Optional[str] = None):
        """
        Save configuration to file.
        
        Args:
            config: Configuration to save
            path: Path to save to. If not provided, saves to user config.
        """
        if path is None:
            path = Path.home() / ".oracle" / "config.yaml"
        else:
            path = Path(path)
        
        # Create directory if it doesn't exist
        path.parent.mkdir(parents=True, exist_ok=True)
        
        # Convert to dictionary
        config_dict = self._config_to_dict(config)
        
        # Save to file
        with open(path, 'w') as f:
            yaml.dump(config_dict, f, default_flow_style=False)
        
        log.info("config_saved", path=str(path))
    
    def _config_to_dict(self, config: OracleConfig) -> Dict[str, Any]:
        """
        Convert OracleConfig to dictionary.
        
        Args:
            config: OracleConfig instance
            
        Returns:
            Configuration dictionary
        """
        return {
            'environment': config.environment.value,
            'machine_type': config.machine_type.value,
            'directories': {
                'root': config.directories.root,
                'data': config.directories.data,
                'corpus': config.directories.corpus,
                'investigations': config.directories.investigations,
                'logs': config.directories.logs,
                'config': config.directories.config,
                'migrations': config.directories.migrations,
                'test_corpus': config.directories.test_corpus,
                'test_corpus_ground_truth': config.directories.test_corpus_ground_truth,
            },
            'neo4j': {
                'uri': config.neo4j.uri,
                'username': config.neo4j.username,
                'password': config.neo4j.password,
                'database': config.neo4j.database,
                'max_pool_size': config.neo4j.max_pool_size,
                'connection_timeout': config.neo4j.connection_timeout,
                'max_transaction_retry_time': config.neo4j.max_transaction_retry_time,
            },
            'qdrant': {
                'host': config.qdrant.host,
                'port': config.qdrant.port,
                'grpc_port': config.qdrant.grpc_port,
                'collection_name': config.qdrant.collection_name,
                'timeout': config.qdrant.timeout,
                'prefer_grpc': config.qdrant.prefer_grpc,
            },
            'embedding': {
                'host': config.embedding.host,
                'port': config.embedding.port,
                'model': config.embedding.model,
                'dimension': config.embedding.dimension,
                'batch_size': config.embedding.batch_size,
                'timeout': config.embedding.timeout,
            },
            'entity_extraction': {
                'model': config.entity_extraction.model,
                'device': config.entity_extraction.device,
                'batch_size': config.entity_extraction.batch_size,
                'confidence_threshold': config.entity_extraction.confidence_threshold,
                'include_spans': config.entity_extraction.include_spans,
                'max_entities_per_chunk': config.entity_extraction.max_entities_per_chunk,
            },
            'groq': {
                'api_key': config.groq.api_key,
                'model': config.groq.model,
                'max_tokens': config.groq.max_tokens,
                'temperature': config.groq.temperature,
                'timeout': config.groq.timeout,
            },
            'gemini': {
                'api_key': config.gemini.api_key,
                'model': config.gemini.model,
                'max_tokens': config.gemini.max_tokens,
                'temperature': config.gemini.temperature,
                'timeout': config.gemini.timeout,
            },
            'openrouter': {
                'api_key': config.openrouter.api_key,
                'model': config.openrouter.model,
                'max_tokens': config.openrouter.max_tokens,
                'temperature': config.openrouter.temperature,
                'timeout': config.openrouter.timeout,
            },
            'model_routing': {
                'primary_provider': config.model_routing.primary_provider,
                'fallback_provider': config.model_routing.fallback_provider,
                'tertiary_provider': config.model_routing.tertiary_provider,
                'max_retries': config.model_routing.max_retries,
                'retry_delay': config.model_routing.retry_delay,
                'exponential_backoff': config.model_routing.exponential_backoff,
            },
            'ingestion': {
                'workers': config.ingestion.workers,
                'batch_size': config.ingestion.batch_size,
                'chunk_size': config.ingestion.chunk_size,
                'chunk_overlap': config.ingestion.chunk_overlap,
                'max_queue_size': config.ingestion.max_queue_size,
                'parse_timeout': config.ingestion.parse_timeout,
                'embed_timeout': config.ingestion.embed_timeout,
                'extract_timeout': config.ingestion.extract_timeout,
            },
            'gpu': {
                'device': config.gpu.device,
                'mutex_timeout': config.gpu.mutex_timeout,
                'max_vram_usage_gb': config.gpu.max_vram_usage_gb,
                'enable_flash_attention': config.gpu.enable_flash_attention,
                'enable_quantization': config.gpu.enable_quantization,
                'quantization_bits': config.gpu.quantization_bits,
            },
            'visualization': {
                'server_port': config.visualization.server_port,
                'max_nodes': config.visualization.max_nodes,
                'auto_open_browser': config.visualization.auto_open_browser,
                'bloom_strength': config.visualization.bloom_strength,
                'bloom_radius': config.visualization.bloom_radius,
                'bloom_threshold': config.visualization.bloom_threshold,
            },
            'reporting': {
                'min_confidence': config.reporting.min_confidence,
                'citation_style': config.reporting.citation_style,
                'include_appendix': config.reporting.include_appendix,
                'max_report_size_mb': config.reporting.max_report_size_mb,
            },
            'logging': {
                'level': config.logging.level,
                'format': config.logging.format,
                'file': config.logging.file,
                'console': config.logging.console,
                'max_file_size_mb': config.logging.max_file_size_mb,
                'backup_count': config.logging.backup_count,
            },
            'testing': {
                'enabled': config.testing.enabled,
                'coverage_target': config.testing.coverage_target,
                'parallel_workers': config.testing.parallel_workers,
                'timeout': config.testing.timeout,
            },
        }
    
    def get(self) -> OracleConfig:
        """
        Get current configuration.
        
        Returns:
            Current ORACLE configuration
        """
        if self._config is None:
            return self.load()
        return self._config
    
    def reload(self):
        """Reload configuration from all sources."""
        self._config = None
        return self.load()
    
    def validate(self) -> bool:
        """
        Validate current configuration.
        
        Returns:
            True if configuration is valid
        """
        try:
            config = self.get()
            self._validate_config(self._config_to_dict(config))
            return True
        except Exception as e:
            log.error("config_validation_failed", error=str(e))
            return False


# Global config manager instance
_config_manager: Optional[ConfigManager] = None


def get_config(config_path: Optional[str] = None) -> OracleConfig:
    """
    Get ORACLE configuration.
    
    Args:
        config_path: Optional path to config file
        
    Returns:
        Current ORACLE configuration
    """
    global _config_manager
    
    if _config_manager is None:
        _config_manager = ConfigManager(config_path)
    
    return _config_manager.get()


def reload_config(config_path: Optional[str] = None) -> OracleConfig:
    """
    Reload ORACLE configuration.
    
    Args:
        config_path: Optional path to config file
        
    Returns:
        Reloaded ORACLE configuration
    """
    global _config_manager
    
    _config_manager = ConfigManager(config_path)
    return _config_manager.load()


def save_config(config: OracleConfig, path: Optional[str] = None):
    """
    Save ORACLE configuration.
    
    Args:
        config: Configuration to save
        path: Path to save to
    """
    global _config_manager
    
    if _config_manager is None:
        _config_manager = ConfigManager()
    
    _config_manager.save(config, path)
