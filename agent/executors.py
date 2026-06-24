"""Simulated command executors.

Each executor takes the command's free-form ``payload`` string and returns an
``ExecutionResult``. New command types are added by registering a callable in
``EXECUTORS`` — the runner looks them up by ``command_type``.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class ExecutionResult:
    """Outcome of running a command locally on the agent."""

    success: bool
    output: str | None = None
    error: str | None = None


def echo(payload: str) -> ExecutionResult:
    """Return the payload unchanged."""
    return ExecutionResult(success=True, output=payload)


def sleep(payload: str) -> ExecutionResult:
    """Sleep for ``payload`` seconds (simulating long-running work)."""
    try:
        seconds = float(payload) if payload else 0.0
    except ValueError:
        return ExecutionResult(success=False, error=f"invalid duration: {payload!r}")
    seconds = max(0.0, min(seconds, 60.0))  # clamp to keep the simulation sane
    time.sleep(seconds)
    return ExecutionResult(success=True, output=f"slept {seconds}s")


def random_fail(payload: str) -> ExecutionResult:
    """Succeed or fail at random, to exercise the FAILED path.

    ``payload`` may be a float in [0, 1] giving the failure probability
    (default 0.5).
    """
    try:
        prob = float(payload) if payload else 0.5
    except ValueError:
        prob = 0.5
    if random.random() < prob:
        return ExecutionResult(success=False, error="simulated random failure")
    return ExecutionResult(success=True, output="ok")


# Registry: command_type -> executor callable.
EXECUTORS: dict[str, Callable[[str], ExecutionResult]] = {
    "echo": echo,
    "sleep": sleep,
    "random_fail": random_fail,
}


def execute(command_type: str, payload: str) -> ExecutionResult:
    """Dispatch to the right executor, or fail if the type is unknown."""
    handler = EXECUTORS.get(command_type)
    if handler is None:
        return ExecutionResult(success=False, error=f"unknown command_type: {command_type!r}")
    try:
        return handler(payload)
    except Exception as exc:  # never let an executor crash the agent loop
        return ExecutionResult(success=False, error=f"executor raised: {exc}")
