"""SQLAlchemy ORM models: the durable source of truth.

Two tables:
* ``agents``   -- one row per remote agent that has registered.
* ``commands`` -- one row per command, carrying its full lifecycle.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from server.models.enums import CommandStatus


def _utcnow() -> datetime:
    """Timezone-aware UTC timestamp (avoids deprecated utcnow())."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class Agent(Base):
    """A remote agent in the fleet."""

    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    # Comma-separated capability tags, e.g. "echo,sleep,cpu_report".
    capabilities: Mapped[str] = mapped_column(String(512), default="")
    # Liveness: set False when the broker delivers the agent's Last Will.
    online: Mapped[bool] = mapped_column(Boolean, default=True)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    commands: Mapped[list[Command]] = relationship(back_populates="agent")


class Command(Base):
    """A command targeted at a specific agent, with its lifecycle state."""

    __tablename__ = "commands"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id"), index=True)

    # What to run, e.g. "echo", and a free-form JSON-ish argument string.
    command_type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[str] = mapped_column(Text, default="")

    status: Mapped[CommandStatus] = mapped_column(
        String(16), default=CommandStatus.PENDING, index=True
    )
    # Result reported by the agent (stdout / value), and an error if it failed.
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    agent: Mapped[Agent] = relationship(back_populates="commands")
