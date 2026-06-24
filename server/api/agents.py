"""Agent-facing endpoints: register, heartbeat, poll for work, report results."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status

from server.api.deps import agent_to_out, get_service
from server.models.schemas import AgentOut, AgentRegister, CommandOut, CommandResult
from server.services.fleet_service import FleetService

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])


@router.post("/register", response_model=AgentOut, status_code=status.HTTP_201_CREATED)
def register(
    body: AgentRegister, service: FleetService = Depends(get_service)
) -> AgentOut:
    """Register or re-register an agent. Idempotent on agent id."""
    return agent_to_out(service.register_agent(body))


@router.post("/{agent_id}/heartbeat", status_code=status.HTTP_204_NO_CONTENT)
def heartbeat(agent_id: str, service: FleetService = Depends(get_service)) -> Response:
    """Report liveness; refreshes the agent's last_seen timestamp."""
    service.heartbeat(agent_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{agent_id}/commands/next")
def next_command(
    agent_id: str, response: Response, service: FleetService = Depends(get_service)
) -> CommandOut | None:
    """Claim the next pending command for this agent (FIFO).

    Returns 200 with the command, or 204 No Content if nothing is pending.
    Part B replaces this short-poll with long-polling backed by Redis.
    """
    command = service.claim_next_command(agent_id)
    if command is None:
        response.status_code = status.HTTP_204_NO_CONTENT
        return None
    return CommandOut.model_validate(command)


@router.post("/commands/{command_id}/results", response_model=CommandOut)
def report_result(
    command_id: str,
    body: CommandResult,
    service: FleetService = Depends(get_service),
) -> CommandOut:
    """Report the outcome of a command. Idempotent for safe agent retries."""
    return CommandOut.model_validate(service.report_result(command_id, body))
