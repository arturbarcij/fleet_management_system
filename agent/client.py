"""Resilient HTTP client the agent uses to talk to the API server.

Wraps the agent-facing endpoints and adds retries with exponential backoff +
jitter for transient failures (network errors and 5xx responses). The
underlying transport is injectable so tests can drive it with a FastAPI
TestClient instead of real sockets.
"""

from __future__ import annotations

import logging
import random
import time
from typing import Any

import httpx

from agent.config import AgentSettings

logger = logging.getLogger("agent.client")

# Status codes worth retrying: transient server-side problems.
_RETRYABLE_STATUS = {502, 503, 504}


class FleetClient:
    """Thin, retrying wrapper over the server's agent API."""

    def __init__(self, settings: AgentSettings, http: httpx.Client | None = None) -> None:
        self._settings = settings
        self._http = http or httpx.Client(
            base_url=settings.server_url,
            timeout=settings.request_timeout_seconds,
        )

    # -- transport with retry ---------------------------------------------

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Send a request, retrying transient failures with backoff + jitter."""
        last_exc: Exception | None = None
        for attempt in range(1, self._settings.max_retries + 1):
            try:
                resp = self._http.request(method, url, **kwargs)
                if resp.status_code in _RETRYABLE_STATUS:
                    raise httpx.HTTPStatusError(
                        f"retryable status {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
                return resp
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                last_exc = exc
                if attempt == self._settings.max_retries:
                    break
                self._sleep_backoff(attempt)
                logger.warning("retry %s %s (attempt %d): %s", method, url, attempt, exc)
        assert last_exc is not None
        raise last_exc

    def _sleep_backoff(self, attempt: int) -> None:
        """Exponential backoff with full jitter, capped at backoff_max."""
        capped = min(
            self._settings.backoff_max_seconds,
            self._settings.backoff_base_seconds * (2 ** (attempt - 1)),
        )
        time.sleep(random.uniform(0, capped))

    # -- API methods ------------------------------------------------------

    def register(self) -> None:
        self._request(
            "POST",
            "/api/v1/agents/register",
            json={
                "id": self._settings.id,
                "name": self._settings.name,
                "capabilities": self._settings.capabilities,
            },
        ).raise_for_status()

    def heartbeat(self) -> None:
        self._request(
            "POST", f"/api/v1/agents/{self._settings.id}/heartbeat"
        ).raise_for_status()

    def claim_next_command(self) -> dict[str, Any] | None:
        """Return the next command dict, or None if there is no pending work."""
        resp = self._request("GET", f"/api/v1/agents/{self._settings.id}/commands/next")
        if resp.status_code == 204:
            return None
        resp.raise_for_status()
        return resp.json()

    def report_result(
        self, command_id: str, status: str, result: str | None, error: str | None
    ) -> None:
        self._request(
            "POST",
            f"/api/v1/agents/commands/{command_id}/results",
            json={"status": status, "result": result, "error": error},
        ).raise_for_status()

    def close(self) -> None:
        self._http.close()
