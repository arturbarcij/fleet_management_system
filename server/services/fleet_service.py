"""Application service: orchestrates repositories + lifecycle.

This is where business rules live. API handlers stay thin and just translate
HTTP <-> service calls; everything meaningful happens here.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from server.db.repository import AgentRepository, CommandRepository
from server.models.db_models import Agent, Command
from server.models.enums import CommandStatus, is_terminal
from server.models.schemas import AgentRegister, CommandCreate, CommandResult
from server.services.lifecycle import transition

# Statuses an agent may legitimately report as a command result.
_RESULT_STATUSES = frozenset(
    {
        CommandStatus.RUNNING,
        CommandStatus.SUCCEEDED,
        CommandStatus.FAILED,
        CommandStatus.TIMED_OUT,
    }
)


class NotFoundError(Exception):
    """Raised when a referenced agent or command does not exist."""


class ConflictError(Exception):
    """Raised when an operation conflicts with the command's current state."""


class FleetService:
    """Coordinates agents and commands."""

    def __init__(self, session: Session) -> None:
        self.agents = AgentRepository(session)
        self.commands = CommandRepository(session)

    # -- Agents -----------------------------------------------------------

    def register_agent(self, data: AgentRegister) -> Agent:
        """Register (or re-register) an agent. Idempotent on agent id."""
        agent = Agent(
            id=data.id,
            name=data.name,
            capabilities=",".join(data.capabilities),
            online=True,
        )
        return self.agents.upsert(agent)

    def set_agent_offline(self, agent_id: str) -> None:
        """Mark an agent offline (e.g. when its MQTT Last Will is delivered).

        Unlike re-registering, this leaves the agent's name/capabilities intact.
        """
        if self.agents.get(agent_id) is None:
            raise NotFoundError(f"Unknown agent {agent_id}")
        self.agents.set_online(agent_id, False)

    def list_agents(self) -> list[Agent]:
        return self.agents.list()

    def heartbeat(self, agent_id: str) -> None:
        if self.agents.get(agent_id) is None:
            raise NotFoundError(f"Unknown agent {agent_id}")
        self.agents.touch(agent_id)

    # -- Commands ---------------------------------------------------------

    def create_command(self, agent_id: str, data: CommandCreate) -> Command:
        """Enqueue a new PENDING command for an agent."""
        if self.agents.get(agent_id) is None:
            raise NotFoundError(f"Unknown agent {agent_id}")
        command = Command(
            id=str(uuid.uuid4()),
            agent_id=agent_id,
            command_type=data.command_type,
            payload=data.payload,
            status=CommandStatus.PENDING,
        )
        return self.commands.add(command)

    def get_command(self, command_id: str) -> Command:
        command = self.commands.get(command_id)
        if command is None:
            raise NotFoundError(f"Unknown command {command_id}")
        return command

    def list_commands_for_agent(
        self, agent_id: str, status: CommandStatus | None = None
    ) -> list[Command]:
        if self.agents.get(agent_id) is None:
            raise NotFoundError(f"Unknown agent {agent_id}")
        return self.commands.list_for_agent(agent_id, status)

    def claim_next_command(self, agent_id: str) -> Command | None:
        """Hand the oldest PENDING command to the agent, marking it DISPATCHED.

        Returns None if the agent has no pending work. Also refreshes the
        agent's last_seen timestamp, since polling implies liveness.
        """
        if self.agents.get(agent_id) is None:
            raise NotFoundError(f"Unknown agent {agent_id}")
        self.agents.touch(agent_id)

        command = self.commands.next_pending_for_agent(agent_id)
        if command is None:
            return None
        transition(command, CommandStatus.DISPATCHED)
        return self.commands.save(command)

    def report_result(self, command_id: str, result: CommandResult) -> Command:
        """Apply a result reported by an agent.

        * Only progress/terminal statuses are accepted as results.
        * Idempotent: a result for an already-terminal command is a no-op, which
          makes agent retries safe.
        * A result implies the agent received the command, so a command still
          PENDING (e.g. delivered by an MQTT push that never marked it dispatched)
          is fast-forwarded through DISPATCHED first.
        """
        if result.status not in _RESULT_STATUSES:
            raise ConflictError(
                f"{result.status.value} is not a valid result status"
            )

        command = self.get_command(command_id)
        if is_terminal(CommandStatus(command.status)):
            return command

        if CommandStatus(command.status) == CommandStatus.PENDING:
            transition(command, CommandStatus.DISPATCHED)

        transition(command, result.status)
        if result.result is not None:
            command.result = result.result
        if result.error is not None:
            command.error = result.error
        return self.commands.save(command)

    def cancel_command(self, command_id: str) -> Command:
        """Cancel a command that has not started running yet."""
        command = self.get_command(command_id)
        status = CommandStatus(command.status)
        if status in (CommandStatus.RUNNING,) or is_terminal(status):
            raise ConflictError(
                f"Command {command_id} cannot be cancelled in state {status.value}"
            )
        transition(command, CommandStatus.CANCELLED)
        return self.commands.save(command)
