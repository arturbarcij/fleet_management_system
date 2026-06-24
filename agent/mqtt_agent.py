"""MQTT remote agent (Python reference implementation).

Demonstrates the MQTT contract that any agent — including the Rust one in
``rust-agent/`` — follows:

* subscribe to ``fleet/{id}/commands`` for work,
* publish ``RUNNING`` then a terminal result to ``fleet/{id}/results``,
* announce itself on ``fleet/{id}/status`` (with an MQTT *last will* so the
  broker reports the agent offline if it disconnects unexpectedly).

Command payloads are plain JSON, so this file deliberately builds/parses dicts
directly to make the wire format explicit and language-neutral.
"""

from __future__ import annotations

import json
import logging

import paho.mqtt.client as mqtt

from agent import executors
from agent.config import AgentSettings
from server.mqtt import topics

logger = logging.getLogger("agent.mqtt")


class MqttAgent:
    """A remote agent that receives and executes commands over MQTT."""

    def __init__(self, settings: AgentSettings, client: mqtt.Client | None = None) -> None:
        self._settings = settings
        self._client = client or mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=f"agent-{settings.id}"
        )
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message
        # Last will: if we drop off the network, the broker tells the server.
        self._client.will_set(
            topics.status_topic(settings.id),
            json.dumps(self._status_payload("offline")),
            qos=1,
            retain=False,
        )

    # -- connection -------------------------------------------------------

    def connect(self) -> None:
        self._client.connect(
            self._settings.mqtt_host,
            self._settings.mqtt_port,
            self._settings.mqtt_keepalive,
        )

    def run(self) -> None:
        """Connect and block on the network loop (until stop())."""
        self.connect()
        logger.info("MQTT agent %s connecting to broker", self._settings.id)
        self._client.loop_forever()

    def start(self) -> None:
        """Connect and run the network loop on a background thread (non-blocking)."""
        self.connect()
        self._client.loop_start()

    def stop(self) -> None:
        """Announce offline and disconnect cleanly."""
        self._client.publish(
            topics.status_topic(self._settings.id),
            json.dumps(self._status_payload("offline")),
            qos=1,
        )
        self._client.disconnect()

    # -- callbacks --------------------------------------------------------

    def _on_connect(self, client: mqtt.Client, _userdata, _flags, _rc, _props=None) -> None:
        client.subscribe(topics.commands_topic(self._settings.id), qos=1)
        # Announce ourselves so the server registers us and our capabilities.
        client.publish(
            topics.status_topic(self._settings.id),
            json.dumps(self._status_payload("online")),
            qos=1,
        )
        logger.info("agent %s online and subscribed", self._settings.id)

    def _on_message(self, _client, _userdata, msg: mqtt.MQTTMessage) -> None:
        try:
            command = json.loads(msg.payload.decode("utf-8"))
            self.handle_command(command)
        except Exception:  # noqa: BLE001 - keep the loop alive
            logger.exception("failed to handle command on %s", msg.topic)

    # -- core logic (separated for testability) ---------------------------

    def handle_command(self, command: dict) -> None:
        """Execute one command dict and publish RUNNING + the final result."""
        command_id = command["id"]
        logger.info("executing %s (%s)", command_id, command.get("command_type"))

        self._publish_result(command_id, "RUNNING", None, None)

        outcome = executors.execute(command.get("command_type", ""), command.get("payload", ""))
        if outcome.success:
            self._publish_result(command_id, "SUCCEEDED", outcome.output, None)
        else:
            self._publish_result(command_id, "FAILED", None, outcome.error)

    # -- helpers ----------------------------------------------------------

    def _publish_result(
        self, command_id: str, status: str, result: str | None, error: str | None
    ) -> None:
        self._client.publish(
            topics.results_topic(self._settings.id),
            json.dumps(
                {
                    "command_id": command_id,
                    "status": status,
                    "result": result,
                    "error": error,
                }
            ),
            qos=1,
        )

    def _status_payload(self, state: str) -> dict:
        return {
            "agent_id": self._settings.id,
            "name": self._settings.name,
            "capabilities": self._settings.capabilities,
            "state": state,
        }
