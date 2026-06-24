"""Unit tests for the command lifecycle state machine."""

from __future__ import annotations

import pytest

from server.models.db_models import Command
from server.models.enums import CommandStatus, can_transition, is_terminal
from server.services.lifecycle import InvalidTransitionError, transition


def _command(status: CommandStatus = CommandStatus.PENDING) -> Command:
    return Command(id="c1", agent_id="a1", command_type="echo", payload="hi", status=status)


def test_happy_path_transitions_and_timestamps() -> None:
    cmd = _command()
    assert cmd.dispatched_at is None

    transition(cmd, CommandStatus.DISPATCHED)
    assert cmd.status == CommandStatus.DISPATCHED
    assert cmd.dispatched_at is not None

    transition(cmd, CommandStatus.RUNNING)
    assert cmd.started_at is not None

    transition(cmd, CommandStatus.SUCCEEDED)
    assert cmd.finished_at is not None
    assert is_terminal(CommandStatus(cmd.status))


def test_illegal_transition_is_rejected() -> None:
    cmd = _command(CommandStatus.PENDING)
    with pytest.raises(InvalidTransitionError):
        transition(cmd, CommandStatus.RUNNING)  # must be DISPATCHED first


def test_terminal_states_are_frozen() -> None:
    cmd = _command(CommandStatus.SUCCEEDED)
    with pytest.raises(InvalidTransitionError):
        transition(cmd, CommandStatus.RUNNING)


def test_same_state_is_idempotent_noop() -> None:
    cmd = _command(CommandStatus.RUNNING)
    transition(cmd, CommandStatus.RUNNING)
    assert cmd.status == CommandStatus.RUNNING


def test_lease_expiry_can_redispatch() -> None:
    # DISPATCHED -> PENDING models a lost agent whose lease expired.
    assert can_transition(CommandStatus.DISPATCHED, CommandStatus.PENDING)


def test_cancel_only_before_running() -> None:
    assert can_transition(CommandStatus.PENDING, CommandStatus.CANCELLED)
    assert not can_transition(CommandStatus.RUNNING, CommandStatus.CANCELLED)
