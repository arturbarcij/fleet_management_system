"""Pure command lifecycle logic: apply validated state transitions.

These functions mutate a Command's status and timestamps but never touch the
database, which keeps them trivially unit-testable. The service layer is
responsible for persisting the result.
"""

from __future__ import annotations

from server.models.db_models import Command, _utcnow
from server.models.enums import CommandStatus, can_transition


class InvalidTransitionError(Exception):
    """Raised when a command is moved to a state that is not allowed."""

    def __init__(self, current: CommandStatus, new: CommandStatus) -> None:
        super().__init__(f"Cannot transition command from {current.value} to {new.value}")
        self.current = current
        self.new = new


def transition(command: Command, new_status: CommandStatus) -> Command:
    """Move ``command`` to ``new_status``, validating and stamping timestamps.

    Raises:
        InvalidTransitionError: if the transition is not permitted.
    """
    current = CommandStatus(command.status)
    if current == new_status:
        return command  # idempotent no-op
    if not can_transition(current, new_status):
        raise InvalidTransitionError(current, new_status)

    command.status = new_status
    now = _utcnow()
    if new_status == CommandStatus.DISPATCHED:
        command.dispatched_at = now
    elif new_status == CommandStatus.RUNNING:
        command.started_at = now
    elif new_status in (
        CommandStatus.SUCCEEDED,
        CommandStatus.FAILED,
        CommandStatus.TIMED_OUT,
        CommandStatus.CANCELLED,
    ):
        command.finished_at = now
    return command
