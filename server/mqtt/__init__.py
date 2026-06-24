"""MQTT transport for the fleet server.

The server speaks MQTT to agents (publish commands, consume results/status)
in addition to its REST API. Agents can therefore be written in any language
that speaks MQTT — see ``rust-agent/`` and ``agent/mqtt_agent.py``.
"""
