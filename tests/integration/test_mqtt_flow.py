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
from server.models.schemas import AgentRegister, CommandCreate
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


def _terminal_command(session_factory: sessionmaker, command_id: str):
    cmd = session_factory().get(Command, command_id)
    return cmd if cmd and is_terminal(CommandStatus(cmd.status)) else None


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
        final = _wait_for(lambda: _terminal_command(session_factory, command_id))
        assert final is not None, "command never reached a terminal state over MQTT"
        assert final.status == CommandStatus.SUCCEEDED
        assert final.result == "hi-mqtt"
        assert final.started_at is not None  # RUNNING was reported too
    finally:
        agent.stop()
        gateway.stop()


def test_command_for_offline_agent_is_not_lost(
    mqtt_broker: tuple[str, int], session_factory: sessionmaker
) -> None:
    """A command published while the agent is offline stays PENDING and is
    redelivered when the agent (re)connects — never lost, never stuck."""
    host, port = mqtt_broker
    gateway = MqttGateway(session_factory=session_factory, host=host, port=port)
    gateway.start()

    # Register an agent that exists in the DB but is NOT connected over MQTT.
    with session_factory() as session:
        service = FleetService(session)
        service.register_agent(
            AgentRegister(id="off-1", name="Offline", capabilities=["echo"])
        )
        command = service.create_command(
            "off-1", CommandCreate(command_type="echo", payload="later")
        )
        command_id = command.id

    # Push it: nobody is subscribed, so nothing executes it.
    gateway.publish_command(
        "off-1", CommandMessage(id=command_id, command_type="echo", payload="later")
    )

    try:
        # It must remain PENDING (durable) — not lost, not stuck in DISPATCHED.
        time.sleep(0.5)
        assert session_factory().get(Command, command_id).status == CommandStatus.PENDING

        # Now the agent comes online; the gateway should redeliver the command.
        agent_settings = AgentSettings(
            id="off-1", name="Offline", capabilities=["echo"],
            mqtt_host=host, mqtt_port=port,
        )
        agent = MqttAgent(agent_settings)
        agent.start()
        try:
            final = _wait_for(lambda: _terminal_command(session_factory, command_id))
            assert final is not None, "pending command was not redelivered on reconnect"
            assert final.status == CommandStatus.SUCCEEDED
            assert final.result == "later"
        finally:
            agent.stop()
    finally:
        gateway.stop()
