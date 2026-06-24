"""End-to-end MQTT test: broker + server gateway + Python MQTT agent.

This is the proof that the MQTT transport works as a whole:

    operator creates command -> gateway publishes over MQTT -> agent executes
    -> agent publishes result -> gateway writes it back to the database.

Everything runs in-process against a real (in-memory) MQTT broker.
"""

from __future__ import annotations

import time

from sqlalchemy.orm import sessionmaker

from agent.config import AgentSettings
from agent.mqtt_agent import MqttAgent
from server.models.db_models import Agent, Command
from server.models.enums import CommandStatus, is_terminal
from server.models.schemas import CommandCreate
from server.mqtt.gateway import MqttGateway
from server.mqtt.messages import CommandMessage
from server.services.fleet_service import FleetService


def _wait_for(predicate, timeout: float = 8.0):
    """Poll ``predicate`` until it returns a truthy value or we time out."""
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.1)
    return None


def test_command_executes_over_mqtt(
    mqtt_broker: tuple[str, int], session_factory: sessionmaker
) -> None:
    host, port = mqtt_broker

    # Server-side MQTT gateway, writing results back to the in-memory DB.
    gateway = MqttGateway(session_factory=session_factory, host=host, port=port)
    gateway.start()

    # A Python MQTT agent connected to the same broker.
    agent_settings = AgentSettings(
        id="mqtt-agent-1", name="MQTT Agent", capabilities=["echo"],
        mqtt_host=host, mqtt_port=port,
    )
    agent = MqttAgent(agent_settings)
    agent.start()

    try:
        # The agent announces itself on connect; the gateway should register it.
        registered = _wait_for(lambda: session_factory().get(Agent, "mqtt-agent-1"))
        assert registered is not None, "agent was never registered via MQTT status"

        # Operator creates a command and the gateway pushes it over MQTT.
        with session_factory() as session:
            service = FleetService(session)
            command = service.create_command(
                "mqtt-agent-1", CommandCreate(command_type="echo", payload="hi-mqtt")
            )
            command_id = command.id
        gateway.publish_command(
            "mqtt-agent-1",
            CommandMessage(id=command_id, command_type="echo", payload="hi-mqtt"),
        )

        # Wait for the agent to execute and the gateway to persist the result.
        def _terminal():
            cmd = session_factory().get(Command, command_id)
            return cmd if cmd and is_terminal(CommandStatus(cmd.status)) else None

        final = _wait_for(_terminal)
        assert final is not None, "command never reached a terminal state over MQTT"
        assert final.status == CommandStatus.SUCCEEDED
        assert final.result == "hi-mqtt"
        assert final.started_at is not None  # RUNNING was reported too
    finally:
        agent.stop()
        gateway.stop()
