"""JSON message schemas exchanged over MQTT.

Kept deliberately small and language-neutral so the Rust agent (and any other
client) can serialize/deserialize the exact same shapes. These mirror the REST
schemas but are the contract for the MQTT wire format.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from server.models.enums import CommandStatus


class CommandMessage(BaseModel):
    """server -> agent on ``fleet/{agent_id}/commands``."""

    id: str
    command_type: str
    payload: str = ""


class ResultMessage(BaseModel):
    """agent -> server on ``fleet/{agent_id}/results``."""

    command_id: str
    status: CommandStatus
    result: str | None = None
    error: str | None = None


class StatusMessage(BaseModel):
    """agent -> server on ``fleet/{agent_id}/status`` (registration + liveness)."""

    agent_id: str
    name: str = "Remote Agent"
    capabilities: list[str] = Field(default_factory=list)
    state: str = "online"  # "online" | "offline"
