# Fleet Management System

A simulated fleet management system. An **API server** manages commands and
responses for a fleet of **remote agents**, over two interchangeable transports:

- **HTTP pull** — agents poll the REST API for work (simple, NAT-friendly default).
- **MQTT push** — the server publishes commands to a broker; agents subscribe and
  publish results back (the model Teton's stack uses).

Components:

- **API Server** (`server/`) — REST API + command lifecycle + SQLite persistence,
  plus an optional **MQTT gateway** (`server/mqtt/`) that publishes commands and
  consumes results over a broker.
- **Python agent** (`agent/`) — an HTTP polling agent (`agent/main.py`) and an
  MQTT agent (`agent/mqtt_agent.py`), sharing the same simulated executors.
- **Rust agent** (`rust-agent/`) — a clean Rust + `rumqttc` agent that speaks the
  same MQTT contract, matching Teton's **Rust + MQTT** stack.

Because the MQTT contract is just JSON over topics, the Python and Rust agents
are interchangeable against the same server. For the design rationale and scaling
story see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md); to learn the stack see
[`docs/MQTT_AND_RUST.md`](docs/MQTT_AND_RUST.md).

## Quickstart

### Option A — full MQTT stack in one command (Docker)

Brings up the MQTT broker (Mosquitto), the API server (MQTT enabled), and a
Python MQTT agent:

```bash
docker compose up --build
# API docs at http://localhost:8000/docs
```

Post a command to `py-truck-1` from the `/docs` page and watch the agent execute
it over MQTT. To use the **Rust** agent instead, keep the stack up and run:

```bash
cd rust-agent
AGENT_ID=rust-truck-1 AGENT_MQTT_HOST=localhost cargo run
```

### Option B — HTTP only, no infrastructure (Python)

```bash
# 1. Install (a virtualenv is recommended)
pip install -e ".[dev]"

# 2. Run the API server
uvicorn server.main:app --reload      # docs at http://localhost:8000/docs

# 3. In another terminal, start an HTTP polling agent
AGENT_ID=truck-1 AGENT_NAME="Truck 1" python -m agent.main
```

Health check: `GET http://localhost:8000/healthz`. With an agent running, any
command you post is picked up, executed, and moved to `SUCCEEDED`/`FAILED`
automatically.

### MQTT without Docker

If you have a broker on `localhost:1883`, run the server with MQTT on and start
the Python MQTT agent:

```bash
FLEET_MQTT_ENABLED=true uvicorn server.main:app
AGENT_ID=truck-1 AGENT_MQTT_HOST=localhost python -m agent.mqtt_main
```

## Example flow (curl)

The steps below show the HTTP API end to end. In normal use a running agent
performs the register / claim / report steps for you.

```bash
# Register an agent (an agent does this itself on startup)
curl -X POST localhost:8000/api/v1/agents/register \
  -H 'content-type: application/json' \
  -d '{"id":"agent-1","name":"Truck 1","capabilities":["echo","sleep"]}'

# Operator enqueues a command for that agent
curl -X POST localhost:8000/api/v1/agents/agent-1/commands \
  -H 'content-type: application/json' \
  -d '{"command_type":"echo","payload":"hello"}'
# -> returns {"id": "<command_id>", "status": "PENDING", ...}

# Agent claims the next command (becomes DISPATCHED)
curl localhost:8000/api/v1/agents/agent-1/commands/next

# Agent reports the result
curl -X POST localhost:8000/api/v1/agents/commands/<command_id>/results \
  -H 'content-type: application/json' \
  -d '{"status":"SUCCEEDED","result":"hello"}'

# Operator reads the final result
curl localhost:8000/api/v1/commands/<command_id>
```

## Command lifecycle

```
PENDING -> DISPATCHED -> RUNNING -> SUCCEEDED | FAILED | TIMED_OUT
   |            |
   +-> CANCELLED +-> PENDING (re-dispatch if a lease expires)
```

Transitions are validated centrally in `server/models/enums.py`; illegal moves
are rejected. Both the HTTP and MQTT transports drive this same state machine.

## MQTT transport

When `FLEET_MQTT_ENABLED=true`, the server publishes commands and consumes
results over a broker, using one command topic and one data topic per agent:

```
fleet/{agent_id}/commands   server -> agent : a command to execute
fleet/{agent_id}/results    agent -> server : RUNNING / SUCCEEDED / FAILED
fleet/{agent_id}/status     agent -> server : online/offline + capabilities
```

The same command lifecycle and database are shared with the HTTP path. See
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) §8 for the full design.

## Configuration

Server settings use the `FLEET_` env prefix (see `server/core/config.py`):

| Variable | Default | Purpose |
|----------|---------|---------|
| `FLEET_DATABASE_URL` | `sqlite:///./fleet.db` | Database connection. Swap for Postgres in Part B. |
| `FLEET_COMMAND_TIMEOUT_SECONDS` | `60` | Deadline before a running command is timed out. |
| `FLEET_AGENT_STALE_SECONDS` | `30` | Heartbeat age after which an agent is considered stale. |
| `FLEET_MQTT_ENABLED` | `false` | Turn the MQTT transport on. |
| `FLEET_MQTT_HOST` / `FLEET_MQTT_PORT` | `localhost` / `1883` | Broker address. |

Agent settings use the `AGENT_` prefix (see `agent/config.py`):

| Variable | Default | Purpose |
|----------|---------|---------|
| `AGENT_SERVER_URL` | `http://localhost:8000` | API server (HTTP agent). |
| `AGENT_ID` | hostname | Stable unique id for this agent. |
| `AGENT_NAME` | `Remote Agent` | Human-friendly name. |
| `AGENT_MQTT_HOST` / `AGENT_MQTT_PORT` | `localhost` / `1883` | Broker (MQTT agent). |
| `AGENT_MAX_RETRIES` | `5` | Retry attempts for transient HTTP failures. |

## Running tests

```bash
pytest -q          # Python: 23 tests
```

The Python suite covers the lifecycle state machine and executors (unit), the
full HTTP register → enqueue → claim → report flow with the real agent code, and
two **MQTT end-to-end tests** (`tests/integration/test_mqtt_flow.py`) that run a
real broker + the server gateway + a Python agent in-process: a happy-path
round-trip, and an offline agent whose command is held and redelivered on
reconnect.

The Rust agent has its own unit tests:

```bash
cd rust-agent && cargo test
```

## Project layout

```
server/
  core/config.py            # env-based settings (incl. MQTT)
  models/                   # lifecycle state machine, ORM, schemas
  db/                       # session + repository (the only DB access)
  services/                 # FleetService + pure lifecycle transitions
  api/                      # operator + agent HTTP endpoints
  mqtt/                     # topics, message schemas, MqttGateway
  main.py                   # app factory; starts the gateway when enabled
agent/
  main.py / runner.py / client.py   # HTTP polling agent
  mqtt_agent.py / mqtt_main.py      # MQTT agent
  executors.py                      # shared simulated commands
rust-agent/                 # Rust + rumqttc MQTT agent (see its README)
  src/{main,executors,messages}.rs
tests/                      # unit + integration (incl. MQTT end-to-end)
docs/
  ARCHITECTURE.md           # design, lifecycle, pull-vs-push, MQTT, scaling
  MQTT_AND_RUST.md          # learning guide for the stack
docker-compose.yml          # Mosquitto + server + Python MQTT agent
mosquitto/mosquitto.conf    # broker config
Dockerfile                  # Python server/agent image
```
