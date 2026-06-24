"""MQTT topic scheme for the fleet.

A single, predictable hierarchy keyed by agent id:

    fleet/{agent_id}/commands   server -> agent : a command to execute
    fleet/{agent_id}/results    agent -> server : RUNNING / SUCCEEDED / FAILED
    fleet/{agent_id}/status     agent -> server : online/offline + capabilities

This mirrors the AWS IoT / MQTT best practice of one command topic and one
data topic per device, with the broker handling all routing. The server
subscribes with wildcards (``fleet/+/results``) to listen to the whole fleet.
"""

from __future__ import annotations

_PREFIX = "fleet"


def commands_topic(agent_id: str) -> str:
    """Topic an agent subscribes to for incoming commands."""
    return f"{_PREFIX}/{agent_id}/commands"


def results_topic(agent_id: str) -> str:
    """Topic an agent publishes command results to."""
    return f"{_PREFIX}/{agent_id}/results"


def status_topic(agent_id: str) -> str:
    """Topic an agent publishes its online/offline status to."""
    return f"{_PREFIX}/{agent_id}/status"


# Wildcard subscriptions the server uses to listen to every agent.
ALL_RESULTS = f"{_PREFIX}/+/results"
ALL_STATUS = f"{_PREFIX}/+/status"


def agent_id_from_topic(topic: str) -> str | None:
    """Extract the agent id from a ``fleet/{agent_id}/...`` topic."""
    parts = topic.split("/")
    if len(parts) == 3 and parts[0] == _PREFIX:
        return parts[1]
    return None
