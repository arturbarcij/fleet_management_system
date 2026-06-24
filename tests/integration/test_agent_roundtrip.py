"""Integration test: the REAL agent code (runner + client) against the API.

The FleetClient's transport is the FastAPI TestClient, so this exercises the
agent loop, the HTTP client, and the server together without real sockets.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from agent.client import FleetClient
from agent.config import AgentSettings
from agent.runner import AgentRunner


def _runner(client: TestClient, agent_id: str = "agent-1") -> AgentRunner:
    settings = AgentSettings(id=agent_id, name="Test Agent", capabilities=["echo", "sleep"])
    return AgentRunner(settings, client=FleetClient(settings, http=client))


def test_agent_registers_and_completes_command(client: TestClient) -> None:
    runner = _runner(client)
    runner._client.register()  # agent announces itself

    # Operator enqueues a command for this agent.
    command_id = client.post(
        "/api/v1/agents/agent-1/commands",
        json={"command_type": "echo", "payload": "ping"},
    ).json()["id"]

    # Agent processes exactly one command.
    did_work = runner.process_one()
    assert did_work is True

    # Server now reflects the completed result.
    body = client.get(f"/api/v1/commands/{command_id}").json()
    assert body["status"] == "SUCCEEDED"
    assert body["result"] == "ping"
    assert body["started_at"] is not None  # RUNNING was reported
    assert body["finished_at"] is not None


def test_agent_reports_failure(client: TestClient) -> None:
    runner = _runner(client)
    runner._client.register()

    command_id = client.post(
        "/api/v1/agents/agent-1/commands",
        json={"command_type": "random_fail", "payload": "1"},  # always fails
    ).json()["id"]

    assert runner.process_one() is True
    body = client.get(f"/api/v1/commands/{command_id}").json()
    assert body["status"] == "FAILED"
    assert "random failure" in body["error"]


def test_process_one_returns_false_when_idle(client: TestClient) -> None:
    runner = _runner(client, "idle-agent")
    runner._client.register()
    assert runner.process_one() is False
