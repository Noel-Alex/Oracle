# tests for config merge priority, validation, and env overlay

import os
import sys
import tempfile
import pytest
from pathlib import Path

# Ensure oracle package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from oracle.config import (
    ConfigManager,
    OracleConfig,
    get_config,
    reload_config,
    Environment,
    MachineType,
    _load_dotenv,
    _resolve_env_refs,
)


def _write_yaml(path: str, data: str):
    """Write YAML string to a file path."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        f.write(data)


# ---------------------------------------------------------------------------
# _load_dotenv
# ---------------------------------------------------------------------------

class TestLoadDotenv:
    def test_basic_key_value(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("FOO=bar\nBAZ=qux\n")
        result = _load_dotenv(env_file)
        assert result == {"FOO": "bar", "BAZ": "qux"}

    def test_comments_and_blanks(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("# comment\n\nFOO=bar\n# another\n")
        result = _load_dotenv(env_file)
        assert result == {"FOO": "bar"}

    def test_quoted_values(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text('KEY="hello world"\n')
        result = _load_dotenv(env_file)
        assert result == {"KEY": "hello world"}

    def test_missing_file(self, tmp_path):
        result = _load_dotenv(tmp_path / ".env")
        assert result == {}


# ---------------------------------------------------------------------------
# _resolve_env_refs
# ---------------------------------------------------------------------------

class TestResolveEnvRefs:
    def test_resolves_placeholder(self):
        result = _resolve_env_refs({"password": "${MY_SECRET}"}, {"MY_SECRET": "abc"})
        assert result["password"] == "abc"

    def test_leaves_non_placeholder(self):
        result = _resolve_env_refs({"password": "hardcoded"}, {"MY_SECRET": "abc"})
        assert result["password"] == "hardcoded"

    def test_nested_dict(self):
        data = {"neo4j": {"password": "${PW}"}}
        result = _resolve_env_refs(data, {"PW": "xyz"})
        assert result["neo4j"]["password"] == "xyz"


# ---------------------------------------------------------------------------
# ConfigManager -- merge priority
# ---------------------------------------------------------------------------

class TestMergePriority:
    def test_env_overrides_defaults(self):
        """Environment YAML values override defaults."""
        cm = ConfigManager()
        cm._config_sources = {
            "defaults": {"environment": "dev", "worker": {"role": "controller"}},
            "environment": {"environment": "staging", "worker": {"role": "worker"}},
            "machine": {},
            "user": {},
            "explicit": {},
        }
        os.environ["NEO4J_PASSWORD"] = "test_pw"
        os.environ["POSTGRES_PASSWORD"] = "test_pw"

        merged = cm._merge_configs()
        assert merged["worker"]["role"] == "worker"

    def test_explicit_overrides_user(self):
        """Explicit config path overrides user config."""
        cm = ConfigManager()
        cm._config_sources = {
            "defaults": {"worker": {"role": "controller"}},
            "environment": {},
            "machine": {},
            "user": {"worker": {"role": "controller", "max_concurrent_tasks": 4}},
            "explicit": {"worker": {"role": "worker"}},
        }

        os.environ["NEO4J_PASSWORD"] = "test_pw"
        os.environ["POSTGRES_PASSWORD"] = "test_pw"

        merged = cm._merge_configs()
        assert merged["worker"]["role"] == "worker"
        assert merged["worker"]["max_concurrent_tasks"] == 4  # from user


# ---------------------------------------------------------------------------
# ConfigManager -- validation
# ---------------------------------------------------------------------------

class TestValidation:
    def test_missing_required_section_raises(self):
        cm = ConfigManager()
        cm._config_sources = {
            "defaults": {},
            "environment": {},
        }
        os.environ["NEO4J_PASSWORD"] = ""
        os.environ["POSTGRES_PASSWORD"] = ""
        with pytest.raises(ValueError, match="Missing required configuration section"):
            loaded = cm._merge_configs()
            loaded = cm._apply_env_overlay(loaded)
            cm._validate_config(loaded)

    def test_missing_secrets_raises(self):
        cm = ConfigManager()
        config = {
            "directories": {}, "postgres": {}, "nats": {}, "litellm": {},
            "neo4j": {}, "qdrant": {}, "embedding": {}, "entity_extraction": {},
            "model_routing": {}, "ingestion": {}, "gpu": {}, "worker": {},
        }
        with pytest.raises(ValueError, match="Missing required secrets"):
            cm._validate_config(config)

    def test_invalid_gpu_device_raises(self):
        config = {
            "directories": {}, "postgres": {}, "nats": {}, "litellm": {},
            "neo4j": {"password": "secret"}, "postgres": {"password": "secret"},
            "qdrant": {}, "embedding": {}, "entity_extraction": {},
            "model_routing": {}, "ingestion": {}, "worker": {},
            "gpu": {"device": "metal"},
        }
        cm = ConfigManager()
        with pytest.raises(ValueError, match="Invalid GPU device"):
            cm._validate_config(config)

    def test_invalid_environment_raises(self):
        config = {
            "directories": {}, "postgres": {"password": "pw"}, "nats": {}, "litellm": {},
            "neo4j": {"password": "***"}, "qdrant": {}, "embedding": {},
            "entity_extraction": {}, "model_routing": {}, "ingestion": {}, "worker": {},
            "gpu": {}, "environment": "devnet",
        }
        cm = ConfigManager()
        with pytest.raises(ValueError, match="Invalid environment"):
            cm._validate_config(config)

    def test_valid_config_passes(self):
        config = {
            "directories": {"root": "/oracle"},
            "postgres": {"password": "supersecret"},
            "nats": {},
            "litellm": {},
            "neo4j": {"password": "supersecret"},
            "qdrant": {},
            "embedding": {},
            "entity_extraction": {},
            "model_routing": {},
            "ingestion": {},
            "gpu": {"device": "cuda"},
            "worker": {"role": "controller"},
        }
        cm = ConfigManager()
        cm._validate_config(config)  # should not raise


# ---------------------------------------------------------------------------
# Env overlay
# ---------------------------------------------------------------------------

class TestEnvOverlay:
    def test_oracle_nats_url(self):
        cm = ConfigManager()
        merged = {"defaults": True}

        os.environ["ORACLE_NATS_URL"] = "nats://my-server:4222"
        os.environ["NEO4J_PASSWORD"] = "x"
        os.environ["POSTGRES_PASSWORD"] = "x"
        result = cm._apply_env_overlay({"nats": {}})
        assert result["nats"]["url"] == "nats://my-server:4222"
        del os.environ["ORACLE_NATS_URL"]

    def test_groq_api_key(self):
        cm = ConfigManager()
        os.environ["GROQ_API_KEY"] = "sk-groq-123"
        os.environ["NEO4J_PASSWORD"] = "x"
        os.environ["POSTGRES_PASSWORD"] = "x"
        result = cm._apply_env_overlay({"groq": {}})
        assert result["groq"]["api_key"] == "sk-groq-123"
        del os.environ["GROQ_API_KEY"]

    def test_worker_capabilities_comma(self):
        cm = ConfigManager()
        os.environ["ORACLE_WORKER_CAPABILITIES"] = "parsing, embedding"
        os.environ["NEO4J_PASSWORD"] = "x"
        os.environ["POSTGRES_PASSWORD"] = "x"
        result = cm._apply_env_overlay({"worker": {}})
        assert result["worker"]["capabilities"] == ["parsing", "embedding"]
        del os.environ["ORACLE_WORKER_CAPABILITIES"]

    def test_empty_env_var_for_secret_skipped(self):
        cm = ConfigManager()
        os.environ["GROQ_API_KEY"] = ""
        os.environ["NEO4J_PASSWORD"] = "x"
        os.environ["POSTGRES_PASSWORD"] = "x"
        result = cm._apply_env_overlay({"groq": {"api_key": "existing-key"}})
        # Empty env var should not override existing non-empty config for secrets
        assert result["groq"]["api_key"] == "existing-key"
        del os.environ["GROQ_API_KEY"]


# ---------------------------------------------------------------------------
# dict_to_config / config_to_dict round-trip
# ---------------------------------------------------------------------------

class TestDictConfigRoundtrip:
    def test_roundtrip(self):
        cm = ConfigManager()
        config = {
            "environment": "dev",
            "machine_type": "laptop",
            "directories": {},
            "postgres": {},
            "nats": {},
            "litellm": {"host": "localhost", "port": 4000},
            "neo4j": {},
            "qdrant": {},
            "embedding": {},
            "entity_extraction": {},
            "model_routing": {},
            "worker": {},
            "ingestion": {},
            "gpu": {},
            "visualization": {},
            "reporting": {},
            "logging": {},
            "testing": {},
        }
        os.environ["NEO4J_PASSWORD"] = "x"
        os.environ["POSTGRES_PASSWORD"] = "x"

        dc = cm._dict_to_config(config)
        assert isinstance(dc, OracleConfig)
        assert dc.environment == Environment.DEV
        assert dc.litellm.base_url == "http://localhost:4000"  # auto-derived
        assert dc.worker.worker_id != ""  # auto-generated
        assert dc.qdrant.url == "http://localhost:6333"  # auto-derived from host+port

    def test_config_to_dict_has_all_sections(self):
        cm = ConfigManager()
        os.environ["NEO4J_PASSWORD"] = "x"
        os.environ["POSTGRES_PASSWORD"] = "x"
        config = cm.load()
        d = cm._config_to_dict(config)
        assert "postgres" in d
        assert "nats" in d
        assert "litellm" in d
        assert "worker" in d
        assert "worker_id" in d["worker"]
        assert "capabilities" in d["worker"]
        assert "max_concurrent_tasks" in d["worker"]


# ---------------------------------------------------------------------------
# Full config loading with temp YAML files
# ---------------------------------------------------------------------------

class TestFullConfigLoad:
    def test_load_from_project_defaults(self):
        """Load config from the actual project defaults.yaml."""
        cm = ConfigManager()
        os.environ["NEO4J_PASSWORD"] = "test_pw"
        os.environ["POSTGRES_PASSWORD"] = "test_pw"
        cfg = cm.load()
        assert isinstance(cfg, OracleConfig)
        assert cfg.environment == Environment.DEV
        assert hasattr(cfg, "postgres")
        assert hasattr(cfg, "nats")
        assert hasattr(cfg, "worker")
        assert hasattr(cfg, "litellm")

    def test_load_dev_env(self):
        """Dev env uses relative paths."""
        os.environ["ORACLE_ENV"] = "dev"
        os.environ["NEO4J_PASSWORD"] = "test_pw"
        os.environ["POSTGRES_PASSWORD"] = "test_pw"
        reload_config()
        cfg = get_config()
        assert cfg.environment == Environment.DEV
        assert cfg.directories.root == "./data"
        del os.environ["ORACLE_ENV"]
