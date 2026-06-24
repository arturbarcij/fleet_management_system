"""MQTT gateway: bridges the broker to the FleetService/database.

Responsibilities:
* Publish commands to ``fleet/{agent_id}/commands`` when an operator creates one.
* Subscribe to ``fleet/+/results`` and ``fleet/+/status`` for the whole fleet.
* On a result message, update the command's lifecycle in the database.
* On a status message, register/refresh the agent.

Runs paho's network loop on a background thread (``loop_start``), so callbacks
execute off the main thread. Each callback opens its own short-lived database
session, which is safe across threads.
"""

from __future__ import annotations

import logging

import paho.mqtt.client as mqtt
from sqlalchemy.orm import sessionmaker

from server.models.schemas import AgentRegister, CommandResult
from server.mqtt import topics
from server.mqtt.messages import CommandMessage, ResultMessage, StatusMessage
from server.services.fleet_service import FleetService, NotFoundError

logger = logging.getLogger("server.mqtt")


class MqttGateway:
    """Connects the MQTT broker to the fleet's database."""

    def __init__(
        self,
        session_factory: sessionmaker,
        host: str,
        port: int,
        keepalive: int = 60,
        client_id: str = "fleet-server",
    ) -> None:
        self._session_factory = session_factory
        self._host = host
        self._port = port
        self._keepalive = keepalive
        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message

    # -- lifecycle --------------------------------------------------------

    def start(self) -> None:
        """Connect and start the background network loop."""
        self._client.connect(self._host, self._port, self._keepalive)
        self._client.loop_start()
        logger.info("MQTT gateway connected to %s:%s", self._host, self._port)

    def stop(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    # -- publishing -------------------------------------------------------

    def publish_command(self, agent_id: str, message: CommandMessage) -> None:
        """Dispatch a command to its agent's command topic (QoS 1).

        Publishing *is* the dispatch, so the command moves PENDING -> DISPATCHED
        here. This keeps the lifecycle correct regardless of which transport
        (HTTP poll or MQTT push) delivered the command.
        """
        with self._session_factory() as session:
            service = FleetService(session)
            try:
                service.mark_dispatched(message.id)
            except NotFoundError:
                logger.warning("publish for unknown command %s", message.id)
        self._client.publish(
            topics.commands_topic(agent_id), message.model_dump_json(), qos=1
        )
        logger.info("dispatched command %s to %s", message.id, agent_id)

    # -- subscriptions / inbound ------------------------------------------

    def _on_connect(self, client: mqtt.Client, _userdata, _flags, _rc, _props=None) -> None:
        # Subscribe to the whole fleet's results and status with wildcards.
        client.subscribe([(topics.ALL_RESULTS, 1), (topics.ALL_STATUS, 1)])
        logger.info("subscribed to %s and %s", topics.ALL_RESULTS, topics.ALL_STATUS)

    def _on_message(self, _client, _userdata, msg: mqtt.MQTTMessage) -> None:
        """Route an inbound message by topic. Never raises into paho's loop."""
        try:
            payload = msg.payload.decode("utf-8")
            if msg.topic.endswith("/results"):
                self._handle_result(payload)
            elif msg.topic.endswith("/status"):
                self._handle_status(payload)
        except Exception:  # noqa: BLE001 - keep the network loop alive no matter what
            logger.exception("failed to handle MQTT message on %s", msg.topic)

    def _handle_result(self, payload: str) -> None:
        message = ResultMessage.model_validate_json(payload)
        with self._session_factory() as session:
            service = FleetService(session)
            try:
                service.report_result(
                    message.command_id,
                    CommandResult(
                        status=message.status, result=message.result, error=message.error
                    ),
                )
            except NotFoundError:
                logger.warning("result for unknown command %s", message.command_id)

    def _handle_status(self, payload: str) -> None:
        message = StatusMessage.model_validate_json(payload)
        with self._session_factory() as session:
            service = FleetService(session)
            service.register_agent(
                AgentRegister(
                    id=message.agent_id,
                    name=message.name,
                    capabilities=message.capabilities,
                )
            )
        logger.info("agent %s reported status: %s", message.agent_id, message.state)
