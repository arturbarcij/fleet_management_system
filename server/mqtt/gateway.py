"""MQTT gateway: bridges the broker to the FleetService/database.

Responsibilities:
* Publish commands to ``fleet/{agent_id}/commands`` (best effort) when an
  operator creates one.
* Subscribe to ``fleet/+/results`` and ``fleet/+/status`` for the whole fleet.
* On a result message, update the command's lifecycle in the database.
* On a status message, register/refresh the agent (online) or mark it offline
  (its Last Will), and **re-deliver any PENDING commands** when it (re)connects.

Delivery model: publishing does *not* mark a command DISPATCHED. The command
stays PENDING — the durable record — until the agent actually responds. So a
command published while an agent is offline is never lost; it is re-published
when the agent next announces itself online.

Runs paho's network loop on a background thread (``loop_start``). Each callback
opens its own short-lived database session, which is safe across threads.
"""

from __future__ import annotations

import logging

import paho.mqtt.client as mqtt
from sqlalchemy.orm import sessionmaker

from server.models.enums import CommandStatus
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
        self._client.connect(self._host, self._port, self._keepalive)
        self._client.loop_start()
        logger.info("MQTT gateway connected to %s:%s", self._host, self._port)

    def stop(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()

    # -- publishing -------------------------------------------------------

    def publish_command(self, agent_id: str, message: CommandMessage) -> None:
        """Publish a command to its agent's command topic (QoS 1), best effort.

        The command is left PENDING in the database. If the broker can't accept
        the publish (e.g. not connected), we log and leave it PENDING so it is
        redelivered later rather than lost.
        """
        info = self._client.publish(
            topics.commands_topic(agent_id), message.model_dump_json(), qos=1
        )
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            logger.warning(
                "could not publish command %s to %s (rc=%s); it stays PENDING",
                message.id,
                agent_id,
                info.rc,
            )

    # -- subscriptions / inbound ------------------------------------------

    def _on_connect(self, client: mqtt.Client, _userdata, _flags, _rc, _props=None) -> None:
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

        # Last Will / explicit offline: mark offline without clobbering the agent.
        if message.state == "offline":
            with self._session_factory() as session:
                service = FleetService(session)
                try:
                    service.set_agent_offline(message.agent_id)
                except NotFoundError:
                    pass
            logger.info("agent %s went offline", message.agent_id)
            return

        # Online: (re)register, then redeliver anything still PENDING for it.
        pending: list[CommandMessage] = []
        with self._session_factory() as session:
            service = FleetService(session)
            service.register_agent(
                AgentRegister(
                    id=message.agent_id,
                    name=message.name,
                    capabilities=message.capabilities,
                )
            )
            for cmd in service.list_commands_for_agent(
                message.agent_id, CommandStatus.PENDING
            ):
                pending.append(
                    CommandMessage(
                        id=cmd.id, command_type=cmd.command_type, payload=cmd.payload
                    )
                )

        for cmd in pending:
            self.publish_command(message.agent_id, cmd)
        if pending:
            logger.info(
                "redelivered %d pending command(s) to %s", len(pending), message.agent_id
            )
