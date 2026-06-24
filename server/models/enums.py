"""Domain enums and the command lifecycle state machine.

The command lifecycle is the heart of the system. Keeping the allowed
transitions in one place makes the system auditable and prevents illegal
state changes (e.g. a SUCCEEDED command being moved back to RUNNING).
"""

from __future__ import annotations

from enum import Enum


class CommandStatus(str, Enum):
    """Lifecycle states for a command.

    PENDING     -> created, waiting to be handed to its agent
    DISPATCHED  -> delivered to the agent, not yet started
    RUNNING     -> agent reported it began executing
    SUCCEEDED   -> terminal: completed successfully
    FAILED      -> terminal: completed with an error
    TIMED_OUT   -> terminal: no result within the deadline
    CANCELLED   -> terminal: cancelled before it started running
    """

    PENDING = "PENDING"
    DISPATCHED = "DISPATCHED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"


# Allowed transitions. Anything not listed here is rejected.
_ALLOWED_TRANSITIONS: dict[CommandStatus, set[CommandStatus]] = {
    CommandStatus.PENDING: {
        CommandStatus.DISPATCHED,
        CommandStatus.CANCELLED,
    },
    CommandStatus.DISPATCHED: {
        CommandStatus.RUNNING,
        CommandStatus.SUCCEEDED,  # fast commands may report a result directly
        CommandStatus.FAILED,
        CommandStatus.TIMED_OUT,
        CommandStatus.PENDING,  # re-dispatch if the lease expires (at-least-once)
    },
    CommandStatus.RUNNING: {
        CommandStatus.SUCCEEDED,
        CommandStatus.FAILED,
        CommandStatus.TIMED_OUT,
    },
    # Terminal states have no outgoing transitions.
    CommandStatus.SUCCEEDED: set(),
    CommandStatus.FAILED: set(),
    CommandStatus.TIMED_OUT: set(),
    CommandStatus.CANCELLED: set(),
}

TERMINAL_STATUSES: frozenset[CommandStatus] = frozenset(
    {
        CommandStatus.SUCCEEDED,
        CommandStatus.FAILED,
        CommandStatus.TIMED_OUT,
        CommandStatus.CANCELLED,
    }
)


def can_transition(current: CommandStatus, new: CommandStatus) -> bool:
    """Return True if moving from ``current`` to ``new`` is allowed."""
    return new in _ALLOWED_TRANSITIONS.get(current, set())


def is_terminal(status: CommandStatus) -> bool:
    """Return True if ``status`` is a terminal (final) state."""
    return status in TERMINAL_STATUSES


class AgentStatus(str, Enum):
    """Liveness states for an agent, derived from heartbeat age."""

    ONLINE = "ONLINE"
    STALE = "STALE"
    OFFLINE = "OFFLINE"
