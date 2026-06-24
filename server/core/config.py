"""Application configuration, loaded from environment variables.

All settings can be overridden via env vars prefixed with ``FLEET_``,
e.g. ``FLEET_DATABASE_URL=postgresql://...`` or ``FLEET_COMMAND_TIMEOUT_SECONDS=120``.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for the API server."""

    model_config = SettingsConfigDict(env_prefix="FLEET_", env_file=".env", extra="ignore")

    app_name: str = "Fleet Management API"
    # SQLite by default for the MVP: zero infrastructure, one-command run.
    # The repository layer hides this so swapping to Postgres is a one-line change.
    database_url: str = "sqlite:///./fleet.db"
    # How long the server waits before declaring a running command timed out.
    command_timeout_seconds: int = 60
    # Heartbeat age beyond which an agent is considered stale/offline.
    agent_stale_seconds: int = 30

    # --- MQTT transport ---------------------------------------------------
    # When enabled, the server publishes commands to agents over MQTT and
    # consumes their results/status from MQTT, in addition to the REST API.
    # Disabled by default so the HTTP-only path runs with zero infrastructure.
    mqtt_enabled: bool = False
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_keepalive: int = 60
    mqtt_client_id: str = "fleet-server"


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
