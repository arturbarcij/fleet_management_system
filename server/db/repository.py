"""Repository layer: the only place that talks to the database.

Keeping all queries behind this interface means services never see SQLAlchemy
directly. Swapping SQLite for Postgres, or adding a Redis-backed queue in
Part B, touches only this file.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models.db_models import Agent, Command, _utcnow
from server.models.enums import CommandStatus


class AgentRepository:
    """CRUD operations for agents."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, agent_id: str) -> Agent | None:
        return self._session.get(Agent, agent_id)

    def list(self) -> list[Agent]:
        return list(self._session.scalars(select(Agent).order_by(Agent.name)))

    def upsert(self, agent: Agent) -> Agent:
        """Insert a new agent or update an existing one (idempotent register)."""
        self._session.merge(agent)
        self._session.commit()
        return self.get(agent.id)  # type: ignore[return-value]

    def touch(self, agent_id: str) -> None:
        """Update last_seen_at to now (heartbeat / activity)."""
        agent = self.get(agent_id)
        if agent is not None:
            agent.last_seen_at = _utcnow()
            self._session.commit()

    def set_online(self, agent_id: str, online: bool) -> None:
        """Set an agent's liveness flag without touching its other fields."""
        agent = self.get(agent_id)
        if agent is not None:
            agent.online = online
            agent.last_seen_at = _utcnow()
            self._session.commit()


class CommandRepository:
    """CRUD and queue-style operations for commands."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, command_id: str) -> Command | None:
        return self._session.get(Command, command_id)

    def add(self, command: Command) -> Command:
        self._session.add(command)
        self._session.commit()
        return command

    def save(self, command: Command) -> Command:
        """Persist in-place changes to an already-tracked command."""
        self._session.commit()
        return command

    def list_for_agent(
        self, agent_id: str, status: CommandStatus | None = None
    ) -> list[Command]:
        stmt = select(Command).where(Command.agent_id == agent_id)
        if status is not None:
            stmt = stmt.where(Command.status == status)
        stmt = stmt.order_by(Command.created_at)
        return list(self._session.scalars(stmt))

    def next_pending_for_agent(self, agent_id: str) -> Command | None:
        """Oldest PENDING command for an agent (FIFO delivery)."""
        stmt = (
            select(Command)
            .where(Command.agent_id == agent_id, Command.status == CommandStatus.PENDING)
            .order_by(Command.created_at)
            .limit(1)
        )
        return self._session.scalars(stmt).first()
