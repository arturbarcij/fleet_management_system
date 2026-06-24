"""Agent configuration, loaded from environment variables.

Override via ``AGENT_`` prefixed env vars, e.g.
``AGENT_SERVER_URL=http://api:8000`` or ``AGENT_ID=truck-42``.
"""

from __future__ import annotations

import socket

from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    """Runtime configuration for a remote agent."""

    model_config = SettingsConfigDict(env_prefix="AGENT_", env_file=".env", extra="ignore")

    server_url: str = "http://localhost:8000"
    # Defaults to the hostname so each container/machine is unique out of the box.
    id: str = socket.gethostname()
    name: str = "Remote Agent"
    capabilities: list[str] = ["echo", "sleep", "random_fail"]

    # How often to poll for new work when idle, and to send heartbeats.
    poll_interval_seconds: float = 2.0
    heartbeat_interval_seconds: float = 10.0

    # HTTP client behaviour.
    request_timeout_seconds: float = 10.0
    max_retries: int = 5
    backoff_base_seconds: float = 0.5
    backoff_max_seconds: float = 10.0

    # MQTT transport (used by the MQTT agent; see agent/mqtt_agent.py).
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_keepalive: int = 60
