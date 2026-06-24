"""Shared FastAPI dependencies and serialization helpers."""

from __future__ import annotations

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from server.db.session import get_session
from server.models.db_models import Agent
from server.models.schemas import AgentOut
from server.mqtt.gateway import MqttGateway
from server.services.fleet_service import FleetService


def get_service(session: Session = Depends(get_session)) -> FleetService:
    """Provide a FleetService bound to a request-scoped session."""
    return FleetService(session)


def get_gateway(request: Request) -> MqttGateway | None:
    """Return the MQTT gateway if MQTT is enabled, else None.

    Endpoints use this to publish commands over MQTT when the transport is on,
    while still working in pure-HTTP mode when it is off.
    """
    return getattr(request.app.state, "mqtt_gateway", None)


def agent_to_out(agent: Agent) -> AgentOut:
    """Convert an ORM Agent (capabilities stored as CSV) to the API schema."""
    caps = [c for c in agent.capabilities.split(",") if c]
    return AgentOut(
        id=agent.id,
        name=agent.name,
        capabilities=caps,
        online=agent.online,
        registered_at=agent.registered_at,
        last_seen_at=agent.last_seen_at,
    )
