"""The agent run loop: register -> poll -> execute -> report, with heartbeats.

The loop processes one command to completion before checking the stop flag,
which gives us graceful shutdown: an in-flight command is always finished and
its result reported before the agent exits.
"""

from __future__ import annotations

import logging
import threading
import time

from agent import executors
from agent.client import FleetClient
from agent.config import AgentSettings

logger = logging.getLogger("agent.runner")


class AgentRunner:
    """Drives a single remote agent."""

    def __init__(self, settings: AgentSettings, client: FleetClient | None = None) -> None:
        self._settings = settings
        self._client = client or FleetClient(settings)
        self._stop = threading.Event()
        self._last_heartbeat = 0.0

    def request_stop(self) -> None:
        """Signal the loop to finish the current command and exit."""
        self._stop.set()

    def process_one(self) -> bool:
        """Claim and run a single command if one is available.

        Returns True if a command was processed, False if the queue was empty.
        """
        command = self._client.claim_next_command()
        if command is None:
            return False

        command_id = command["id"]
        logger.info("executing %s (%s)", command_id, command["command_type"])

        # Mark RUNNING so operators see live progress (DISPATCHED -> RUNNING).
        self._client.report_result(command_id, "RUNNING", result=None, error=None)

        outcome = executors.execute(command["command_type"], command.get("payload", ""))

        if outcome.success:
            self._client.report_result(
                command_id, "SUCCEEDED", result=outcome.output, error=None
            )
        else:
            self._client.report_result(
                command_id, "FAILED", result=None, error=outcome.error
            )
        return True

    def _maybe_heartbeat(self) -> None:
        now = time.monotonic()
        if now - self._last_heartbeat >= self._settings.heartbeat_interval_seconds:
            try:
                self._client.heartbeat()
                self._last_heartbeat = now
            except Exception as exc:  # heartbeat failure shouldn't kill the agent
                logger.warning("heartbeat failed: %s", exc)

    def run(self) -> None:
        """Main loop. Blocks until ``request_stop`` is called."""
        self._client.register()
        logger.info("agent %s registered, entering loop", self._settings.id)
        while not self._stop.is_set():
            self._maybe_heartbeat()
            try:
                did_work = self.process_one()
            except Exception as exc:  # transient errors: log and keep going
                logger.error("error processing command: %s", exc)
                did_work = False
            if not did_work:
                # Idle: wait for the poll interval, but wake immediately on stop.
                self._stop.wait(self._settings.poll_interval_seconds)
        logger.info("agent %s stopped", self._settings.id)
        self._client.close()
