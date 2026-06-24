"""Unit tests for the agent's simulated executors."""

from __future__ import annotations

from agent import executors


def test_echo_returns_payload() -> None:
    result = executors.execute("echo", "hello world")
    assert result.success
    assert result.output == "hello world"


def test_sleep_runs_and_clamps(monkeypatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr(executors.time, "sleep", lambda s: slept.append(s))
    result = executors.execute("sleep", "0.01")
    assert result.success
    assert slept == [0.01]


def test_sleep_rejects_bad_input() -> None:
    result = executors.execute("sleep", "not-a-number")
    assert not result.success
    assert "invalid duration" in (result.error or "")


def test_random_fail_always_fails_at_prob_1() -> None:
    result = executors.execute("random_fail", "1")
    assert not result.success


def test_random_fail_always_succeeds_at_prob_0() -> None:
    result = executors.execute("random_fail", "0")
    assert result.success


def test_unknown_command_type_fails_gracefully() -> None:
    result = executors.execute("reboot", "")
    assert not result.success
    assert "unknown command_type" in (result.error or "")
