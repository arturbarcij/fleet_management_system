"""Operator-facing endpoints: post commands, read results, inspect agents."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status

from server.api.deps import agent_to_out, get_gateway, get_service
from server.models.enums import CommandStatus
from server.models.schemas import AgentOut, CommandCreate, CommandOut
from server.mqtt.gateway import MqttGateway
from server.mqtt.messages import CommandMessage
from server.services.fleet_service import FleetService

router = APIRouter(prefix="/api/v1", tags=["operators"])


@router.get("/agents", response_model=list[AgentOut])
def list_agents(service: FleetService = Depends(get_service)) -> list[AgentOut]:
    """List all registered agents."""
    return [agent_to_out(a) for a in service.list_agents()]


@router.post(
    "/agents/{agent_id}/commands",
    response_model=CommandOut,
    status_code=status.HTTP_201_CREATED,
)
def create_command(
    agent_id: str,
    body: CommandCreate,
    service: FleetService = Depends(get_service),
    gateway: MqttGateway | None = Depends(get_gateway),
) -> CommandOut:
    """Enqueue a command for a specific agent.

    The command is persisted (PENDING). If MQTT is enabled, it is also pushed
    to the agent's command topic immediately; otherwise the agent picks it up
    on its next HTTP poll. Both transports share the same lifecycle.
    """
    command = service.create_command(agent_id, body)
    if gateway is not None:
        gateway.publish_command(
            agent_id,
            CommandMessage(
                id=command.id, command_type=command.command_type, payload=command.payload
            ),
        )
    return CommandOut.model_validate(command)


@router.get("/agents/{agent_id}/commands", response_model=list[CommandOut])
def list_agent_commands(
    agent_id: str,
    status_filter: CommandStatus | None = Query(default=None, alias="status"),
    service: FleetService = Depends(get_service),
) -> list[CommandOut]:
    """List commands for an agent, optionally filtered by status."""
    commands = service.list_commands_for_agent(agent_id, status_filter)
    return [CommandOut.model_validate(c) for c in commands]


@router.get("/commands/{command_id}", response_model=CommandOut)
def get_command(
    command_id: str, service: FleetService = Depends(get_service)
) -> CommandOut:
    """Fetch a single command, including its result."""
    return CommandOut.model_validate(service.get_command(command_id))


@router.delete("/commands/{command_id}", response_model=CommandOut)
def cancel_command(
    command_id: str, service: FleetService = Depends(get_service)
) -> CommandOut:
    """Cancel a command that has not started running yet."""
    return CommandOut.model_validate(service.cancel_command(command_id))
