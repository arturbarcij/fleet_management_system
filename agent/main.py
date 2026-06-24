"""Agent entrypoint: wires config + runner and handles OS signals.

Run with: ``python -m agent.main`` (or the ``fleet-agent`` console script).
Configure via ``AGENT_*`` env vars; see ``agent/config.py``.
"""

from __future__ import annotations

import logging
import signal

from agent.config import AgentSettings
from agent.runner import AgentRunner


def run() -> None:
    """Console-script entrypoint (``fleet-agent``)."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = AgentSettings()
    runner = AgentRunner(settings)

    # Translate SIGINT/SIGTERM into a graceful stop request.
    def _handle_signal(signum: int, _frame: object) -> None:
        logging.getLogger("agent").info("received signal %s, shutting down", signum)
        runner.request_stop()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    runner.run()


if __name__ == "__main__":
    run()
