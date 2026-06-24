"""Pydantic request/response schemas (the API contract).

These are deliberately separate from the SQLAlchemy models so the wire
format can evolve independently of the database schema.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from server.models.enums import CommandStatus

# ---------------------------------------------------------------------------
# Agents
# ---------------------------------------------------------------------------


class AgentRegister(BaseModel):
    """Payload an agent sends to register itself."""

    id: str = Field(..., description="Stable unique id chosen by the agent.")
    name: str = Field(..., description="Human-friendly name.")
    capabilities: list[str] = Field(
        default_factory=list, description="Command types this agent can run."
    )


class AgentOut(BaseModel):
    """Agent representation returned to operators."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    capabilities: list[str]
    online: bool
    registered_at: datetime
    last_seen_at: datetime


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


class CommandCreate(BaseModel):
    """Payload an operator sends to enqueue a command for an agent."""

    command_type: str = Field(..., description="e.g. 'echo', 'sleep', 'random_fail'.")
    payload: str = Field(default="", description="Free-form argument string.")


class CommandResult(BaseModel):
    """Payload an agent sends to report the outcome of a command."""

    status: CommandStatus = Field(..., description="SUCCEEDED or FAILED (or RUNNING).")
    result: str | None = Field(default=None, description="Output on success.")
    error: str | None = Field(default=None, description="Error message on failure.")


class CommandOut(BaseModel):
    """Full command representation, including lifecycle timestamps."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str
    command_type: str
    payload: str
    status: CommandStatus
    result: str | None
    error: str | None
    created_at: datetime
    dispatched_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
