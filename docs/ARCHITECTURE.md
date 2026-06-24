# Architecture

This document explains the design of the fleet management system, the reasoning
behind the key choices, and how the system scales from one agent to many.

## 1. Overview

The system has two components plus a shared contract:

- **API Server** — the single source of truth. Operators post commands to it and
  read results from it; agents pull commands from it and report results to it.
  Agents never talk to each other, and operators never talk to agents directly.
- **Remote Agent** — a long-lived process "on a vehicle/device." It registers,
  pulls commands addressed to it, simulates executing them, and reports results.

```
        Operators / CLI / Dashboard
                  │  REST (JSON)
                  ▼
        ┌───────────────────┐
        │    API Server     │   stateless; scales horizontally
        │     (FastAPI)     │
        └─────────┬─────────┘
                  │  source of truth
                  ▼
          ┌───────────────┐
          │   Database    │   commands + agents (SQLite now, Postgres in Part B)
          └───────────────┘
                  ▲
                  │  register · heartbeat · GET next command · POST result
       ┌──────────┼──────────┐
       ▼          ▼          ▼
   ┌───────┐  ┌───────┐  ┌───────┐
   │Agent 1│  │Agent 2│  │Agent N│
   └───────┘  └───────┘  └───────┘
```

## 2. The command lifecycle

The command is the central entity, and its lifecycle is the heart of the design.
Every command is a durable row that moves through an explicit state machine:

```
PENDING ──▶ DISPATCHED ──▶ RUNNING ──▶ SUCCEEDED
   │            │             │     └──▶ FAILED
   │            │             └────────▶ TIMED_OUT
   │            └─▶ PENDING  (re-dispatch if a lease expires)
   └─▶ CANCELLED  (only before it starts running)
```

- **PENDING** — created by an operator, waiting to be handed to its agent.
- **DISPATCHED** — claimed by the agent; delivered but not yet started.
- **RUNNING** — the agent reported it began executing.
- **SUCCEEDED / FAILED** — terminal outcomes reported by the agent.
- **TIMED_OUT** — terminal; the server gave up waiting (Part B).
- **CANCELLED** — terminal; cancelled by an operator before it ran.

Transitions are validated in one place (`server/models/enums.py`). Illegal moves
(e.g. `SUCCEEDED → RUNNING`) are rejected, which keeps the system auditable: each
command also records `created_at`, `dispatched_at`, `started_at`, and
`finished_at`, so "what is agent X doing, and for how long?" is always answerable.

## 3. How the server reaches agents: pull, not push

The most important design decision is the communication model. Agents in a real
fleet sit behind NAT and firewalls and have no public address, so the server
usually **cannot open a connection to them**. The options:

| Model | Pros | Cons |
|-------|------|------|
| **Agent pull (chosen)** | Works through NAT/firewalls; any stateless server replica can serve any poll; trivially scalable | Latency floor ≈ poll interval |
| Server push (WebSocket/gRPC stream) | Low latency | Server must track a live connection per agent; harder to scale; reconnect storms |
| Broker (MQTT) | Designed for exactly this fan-out at IoT scale | Extra infrastructure to operate |

This MVP uses **agent pull via short-polling** (`GET …/commands/next`): the agent
asks for the next command, runs it, reports the result, and repeats. It is the
pragmatic default — simple, robust, and horizontally scalable. The latency floor
is addressed in Part B with **long-polling** (hold the request open until a
command arrives or a timeout fires), and the scaling section below describes when
to move to **MQTT** push.

## 4. Delivery semantics: at-least-once + idempotency

Networks and agents fail, so the system targets **at-least-once delivery with
idempotent execution**:

- Each command has a UUID. Reporting a result is **idempotent** — submitting a
  result for an already-terminal command is a no-op rather than an error, so an
  agent that retries after a flaky network does not corrupt state. This is tested
  (`test_result_submission_is_idempotent`).
- Over MQTT, a command stays PENDING until the agent responds, and is
  **re-delivered when an offline agent reconnects** — so a push to an offline
  agent is never lost (see §8). The lifecycle also includes a `DISPATCHED →
  PENDING` edge so that, in Part B, an HTTP-leased command whose agent then
  crashes can be re-dispatched on a visibility-timeout (like SQS).

The agent also reports `RUNNING` before executing, so operators get live progress
and the server can later detect commands that started but never finished.

## 5. Layering inside the server

The server is deliberately layered so each concern is testable in isolation:

```
api/         HTTP handlers — thin; translate HTTP <-> service calls
services/    business logic (FleetService) + pure lifecycle transitions
db/          repository — the ONLY place that touches the database
models/      ORM models, Pydantic schemas, and the state machine
core/        configuration
```

Two consequences matter:

1. **The repository hides persistence.** Swapping SQLite for Postgres, or adding
   a Redis-backed queue in Part B, touches only `db/`. Nothing above it changes.
2. **Lifecycle logic is pure.** `services/lifecycle.py` mutates a command's state
   and timestamps but never touches the database, so the state machine is unit-
   tested without any I/O.

Service-level errors (`NotFoundError`, `ConflictError`, `InvalidTransitionError`)
are translated to HTTP status codes (404 / 409) by exception handlers in
`main.py`, keeping handlers free of error plumbing.

## 6. The agent

The agent (`agent/`) is built for unreliable conditions:

- **Resilient client** (`client.py`) — wraps the API and retries transient
  failures (network errors, 5xx) with **exponential backoff + full jitter**. The
  transport is injectable, so tests drive it with the FastAPI `TestClient`.
- **Executors** (`executors.py`) — a registry mapping `command_type` to a
  handler (`echo`, `sleep`, `random_fail`). Adding a command type is one entry;
  an executor that raises is caught and reported as `FAILED` rather than crashing
  the loop.
- **Run loop** (`runner.py`) — `register → (heartbeat) → poll → execute →
  report`, repeating. It processes one command to completion before checking the
  stop flag, which gives **graceful shutdown**: an in-flight command is always
  finished and reported before the agent exits (SIGINT/SIGTERM are translated to
  a stop request).

## 7. Scaling to a large fleet

The MVP runs on one server process and SQLite. Here is the path to a large fleet,
roughly in the order I would tackle it.

**1. Make the API horizontally scalable (mostly already true).**
The server keeps no in-process session state, so it can run as N replicas behind
a load balancer. State lives in the database. This is the foundation everything
else builds on.

**2. Move to Postgres + a Redis hot path.**
Postgres becomes the durable source of truth. **Redis** holds the hot path:
per-agent command queues plus pub/sub to *wake long-polls* the instant a command
is enqueued, so we get push-like latency without busy-waiting. This is the single
most important scaling move — it takes command delivery off the database's
critical path.

**3. Long-polling, then a real broker.**
Long-polling removes the poll-interval latency. Beyond that, at high agent counts
the natural fit — and the direction a production IoT fleet would take — is an
**MQTT broker**: each agent subscribes to `fleet/{agent_id}/commands` and
publishes to `fleet/{agent_id}/results`. MQTT is purpose-built for millions of
intermittently-connected devices and eliminates per-poll overhead entirely. The
pull-based API stays as the control plane and fallback.

**4. Decouple result ingestion.**
Under heavy result volume, agents publish results to a log (Kafka/NATS) and a
pool of workers consumes and writes to the database, smoothing spikes so a burst
of finishing commands can't overwhelm Postgres.

**5. Scale the database.**
Connection pooling (PgBouncer), read replicas for the operator dashboard and
history queries, time-based partitioning of the `commands` table, and archival of
terminal commands to cold storage. For high-volume analytics over command/agent
telemetry, stream history into a columnar store like **ClickHouse**, keeping
Postgres for transactional truth.

**Bottlenecks to watch:**

- *Database write throughput on results* — the mitigation is steps 2 and 4.
- *Redis / broker as a single point of failure* — run it clustered / HA.
- *Reconnect storms* — when many agents reconnect at once they can stampede; the
  agent's **jittered backoff** is what prevents this.
- *Long-poll connection counts per instance* — tune worker and event-loop limits;
  this is a reason to prefer a broker at the very top end.

**Failure behaviour:** commands are durable, so a server restart loses nothing;
idempotent result handling makes agent retries safe; and the lease/re-dispatch
edge means a dead agent's work is eventually picked up by another, not dropped.

## 8. The MQTT transport (implemented)

Teton's fleet stack is **Rust + MQTT**, so in addition to the HTTP pull API the
server speaks MQTT — the push model the scaling section argues for. It is
enabled with `FLEET_MQTT_ENABLED=true` and runs *alongside* HTTP; both share the
exact same command lifecycle and database.

**Topic scheme** (one command topic + one data topic per agent, per MQTT best
practice):

```
fleet/{agent_id}/commands   server -> agent : a command to execute
fleet/{agent_id}/results    agent -> server : RUNNING / SUCCEEDED / FAILED
fleet/{agent_id}/status     agent -> server : online/offline + capabilities
```

**Flow:** an operator's `POST /commands` persists the command (PENDING); the
`MqttGateway` publishes it to the agent's command topic. Crucially, **publishing
does not mark the command DISPATCHED** — it stays PENDING (the durable record)
until the agent actually responds. The agent executes and publishes `RUNNING`,
then a terminal result, to its results topic. The gateway — subscribed to
`fleet/+/results` for the whole fleet — writes each result back through the same
`FleetService`, fast-forwarding the command through DISPATCHED on first contact.
Agents announce themselves on `fleet/{id}/status`; an MQTT **last will** lets the
broker mark an agent offline if it crashes (the gateway flips its `online` flag).

**No lost commands.** Because publishing keeps the command PENDING, a command
published while its agent is offline is not lost. When the agent (re)connects and
re-announces itself online, the gateway **re-delivers every PENDING command** for
it. This is covered by a dedicated test
(`test_command_for_offline_agent_is_not_lost`): the command stays PENDING while
the agent is down, then completes once it reconnects.

**Why this is a strong design point:**

- *Push, not poll.* Commands reach agents the instant they're created, with no
  poll-interval latency and no busy-waiting.
- *Works through NAT/firewalls.* Agents only ever make outbound connections to
  the broker — exactly the constraint real fleets have.
- *Language-agnostic.* Because the contract is just JSON over MQTT topics, agents
  can be written in anything. The repo ships **two** interchangeable agents
  against the same server: the Python reference agent (`agent/mqtt_agent.py`) and
  a **Rust** agent (`rust-agent/`, using `rumqttc`) that matches Teton's stack.
- *Same lifecycle, two transports.* The HTTP pull path and the MQTT push path
  drive the identical state machine and persistence, so nothing about
  correctness depends on the transport.

The whole MQTT path is covered by end-to-end tests
(`tests/integration/test_mqtt_flow.py`) that run a real broker, the gateway, and
a Python agent in-process: one asserts a command flows all the way to SUCCEEDED,
the other asserts an offline agent's command is held and redelivered on reconnect.

## 9. What is intentionally deferred (and why)

To keep the MVP focused, the following are designed-for but not yet built (see
the project plan's Part B): Postgres + Redis, HTTP long-polling, the lease /
visibility-timeout, JWT/API-key auth, the liveness sweeper, metrics/observability,
and a load test. The codebase is structured so each drops in behind an existing
seam (mostly the repository and the gateway) without reworking the core.
