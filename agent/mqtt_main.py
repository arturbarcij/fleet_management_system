"""MQTT agent entrypoint: wires config + agent and handles OS signals.

Run with: ``python -m agent.mqtt_main`` (requires a reachable MQTT broker).
Configure via ``AGENT_*`` env vars, e.g.
``AGENT_ID=truck-1 AGENT_MQTT_HOST=localhost python -m agent.mqtt_main``.
"""

from __future__ import annotations

import logging
import signal

from agent.config import AgentSettings
from agent.mqtt_agent import MqttAgent


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = AgentSettings()
    agent = MqttAgent(settings)

    def _handle_signal(signum: int, _frame: object) -> None:
        logging.getLogger("agent").info("received signal %s, shutting down", signum)
        agent.stop()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    agent.run()


if __name__ == "__main__":
    run()
