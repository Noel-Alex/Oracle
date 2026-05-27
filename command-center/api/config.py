"""API configuration for ORACLE Command Center."""

import os

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Server
    host: str = os.getenv("API_HOST", "0.0.0.0")
    port: int = int(os.getenv("API_PORT", "8010"))

    # CORS
    cors_origins: list[str] = [
        os.getenv("CORS_ORIGIN", "http://localhost:5173"),
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
    ]

    # System collector
    poll_interval_sec: float = float(os.getenv("POLL_INTERVAL", "5"))

    # Neo4j -- Knowledge Graph
    neo4j_uri: str = os.getenv("NEO4J_URI", "bolt://localhost:17687")
    neo4j_user: str = os.getenv("NEO4J_USER", "neo4j")
    neo4j_password: str = os.getenv("NEO4J_PASSWORD", "neo4j_secret")

    # PostgreSQL Ledger
    ledger_dsn: str = os.getenv("ORACLE_LEDGER_DSN", "postgresql://oracle:oracle_pass_2026@localhost:15432/oracle")

    model_config = {"env_prefix": "ORACLE_", "extra": "ignore"}


settings = Settings()
