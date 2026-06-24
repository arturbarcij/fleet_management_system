"""End-to-end API flow: register -> enqueue -> claim -> report -> read."""

from __future__ import annotations

from fastapi.testclient import TestClient


def _register(client: TestClient, agent_id: str = "agent-1") -> None:
    resp = client.post(
        "/api/v1/agents/register",
        json={"id": agent_id, "name": "Test Agent", "capabilities": ["echo"]},
    )
    assert resp.status_code == 201, resp.text


def test_full_command_roundtrip(client: TestClient) -> None:
    _register(client)

    # Operator enqueues a command.
    resp = client.post(
        "/api/v1/agents/agent-1/commands",
        json={"command_type": "echo", "payload": "hello"},
    )
    assert resp.status_code == 201
    command_id = resp.json()["id"]
    assert resp.json()["status"] == "PENDING"

    # Agent claims it -> DISPATCHED.
    resp = client.get("/api/v1/agents/agent-1/commands/next")
    assert resp.status_code == 200
    assert resp.json()["id"] == command_id
    assert resp.json()["status"] == "DISPATCHED"

    # Agent reports success.
    resp = client.post(
        f"/api/v1/agents/commands/{command_id}/results",
        json={"status": "SUCCEEDED", "result": "hello"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "SUCCEEDED"

    # Operator reads the final result.
    resp = client.get(f"/api/v1/commands/{command_id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "SUCCEEDED"
    assert body["result"] == "hello"
    assert body["finished_at"] is not None


def test_no_pending_work_returns_204(client: TestClient) -> None:
    _register(client, "idle-agent")
    resp = client.get("/api/v1/agents/idle-agent/commands/next")
    assert resp.status_code == 204


def test_command_for_unknown_agent_is_404(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/agents/ghost/commands",
        json={"command_type": "echo", "payload": "x"},
    )
    assert resp.status_code == 404


def test_result_submission_is_idempotent(client: TestClient) -> None:
    _register(client)
    command_id = client.post(
        "/api/v1/agents/agent-1/commands",
        json={"command_type": "echo", "payload": "hi"},
    ).json()["id"]
    client.get("/api/v1/agents/agent-1/commands/next")

    first = client.post(
        f"/api/v1/agents/commands/{command_id}/results",
        json={"status": "SUCCEEDED", "result": "hi"},
    )
    assert first.status_code == 200
    # A retried/duplicate report must not error or overwrite the terminal state.
    second = client.post(
        f"/api/v1/agents/commands/{command_id}/results",
        json={"status": "FAILED", "error": "late retry"},
    )
    assert second.status_code == 200
    assert second.json()["status"] == "SUCCEEDED"


def test_cancel_pending_command(client: TestClient) -> None:
    _register(client)
    command_id = client.post(
        "/api/v1/agents/agent-1/commands",
        json={"command_type": "sleep", "payload": "5"},
    ).json()["id"]

    resp = client.delete(f"/api/v1/commands/{command_id}")
    assert resp.status_code == 200
    assert resp.json()["status"] == "CANCELLED"


def test_list_agents(client: TestClient) -> None:
    _register(client, "a")
    _register(client, "b")
    resp = client.get("/api/v1/agents")
    assert resp.status_code == 200
    assert {a["id"] for a in resp.json()} == {"a", "b"}
