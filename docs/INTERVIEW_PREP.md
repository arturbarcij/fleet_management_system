# Interview Prep — answering the "Expectations"

The brief grades four things: **Creativity & Problem-Solving, System Design,
Communication, Resourcefulness**. Below is how to speak to each using what you
actually built, plus the follow-up questions an interviewer will likely ask and
crisp answers to them.

One-line summary of your solution to open with:

> "I built an API server plus a remote agent for a fleet of simulated devices,
> with the command lifecycle as the core. It supports two transports over the
> same lifecycle and database — HTTP pull and MQTT push — and ships two
> interchangeable agents, one in Python and one in Rust, to show the MQTT
> contract is language-agnostic. It runs with one `docker compose up`, and the
> whole MQTT path is covered by an end-to-end test."

---

## 1. Creativity & Problem-Solving

**What they want:** a non-obvious, thoughtful approach — not just CRUD.

**Your answer:**
- The creative core is treating the **command as a state machine**
  (`PENDING → DISPATCHED → RUNNING → SUCCEEDED/FAILED/TIMED_OUT/CANCELLED`) with
  transitions validated in one place. Everything else (auditability, timeouts,
  re-dispatch) falls out of that.
- You supported **two transports on one lifecycle**: HTTP pull *and* MQTT push.
  That shows you understood the trade-off rather than picking one blindly.
- The standout move: because the MQTT contract is just JSON over topics, agents
  are language-agnostic — so you wrote a **Python agent and a Rust agent** that
  are interchangeable against the same server. That directly mirrors Teton's
  Rust + MQTT stack.

**Likely follow-up — "What was the hardest part?"**
Getting delivery semantics right: at-least-once delivery means a result can
arrive twice, so result handling is **idempotent** (reporting a result for an
already-terminal command is a no-op). There's a test for exactly that.

---

## 2. System Design

**What they want:** a vision for the whole system, not just the two components.

**Your answer (draw this):**

```
Operators ──REST──> API Server ──MQTT──> Broker ──MQTT──> Agents (Python / Rust)
                        │  (source of truth: lifecycle + DB)
                        └── results flow back the same way
```

- **Stateless API server** → scales horizontally behind a load balancer; all
  state lives in the database, so any replica can serve any request.
- **Repository layer** is the only thing that touches the DB, so SQLite → Postgres
  is a one-file change.
- **MQTT broker** decouples server from agents and works through NAT/firewalls
  (agents only make outbound connections).
- In the bigger picture this is the control plane for a device fleet: Postgres for
  transactional truth, and you'd stream command/telemetry history into
  **ClickHouse** for analytics (their stack).

**Likely follow-up — "Pull vs push — why, and which did you pick?"**
Pull (HTTP polling) is simplest and NAT-friendly; the downside is latency = poll
interval. Push (MQTT) gives instant delivery and is the IoT-standard for many
intermittently-connected devices. You implemented **both** and made MQTT the
production direction because it matches a real device fleet.

---

## 3. Communication — bottlenecks & scalability

**What they want:** can you reason about where it breaks and how you'd fix it.

**Scaling to ~100k agents, in priority order:**
1. **Stateless API + load balancer** — already true; just run N replicas.
2. **Postgres + Redis hot path** — Redis holds per-agent queues and pub/sub to
   wake long-polls; takes command delivery off the DB's critical path. *This is
   the single most important move.*
3. **MQTT push at the top end** — eliminates poll overhead entirely; subscribe
   `fleet/{id}/commands`, publish `fleet/{id}/results`.
4. **Decouple result ingestion** — agents publish results to Kafka/NATS, a worker
   pool writes to Postgres, smoothing bursts.
5. **Scale the DB** — PgBouncer pooling, read replicas for dashboards, time-based
   partitioning of `commands`, archive terminal rows; ClickHouse for analytics.

**The bottleneck to name first:** database write throughput on results
(every command produces multiple status writes). Mitigation = steps 2 and 4.

**Other bottlenecks if pushed:** broker/Redis as a single point of failure (run
HA/clustered); **reconnect storms** when many agents reconnect at once — solved by
the agent's **jittered exponential backoff**; long-poll connection counts per
instance (a reason to prefer a broker at scale).

**Failure behaviour (say this unprompted):** commands are durable, so a server
restart loses nothing; idempotent results make retries safe; and the
`DISPATCHED → PENDING` re-dispatch edge means a dead agent's work is picked up by
another instead of lost (a lease / visibility-timeout, like SQS).

---

## 4. Resourcefulness

**What they want:** smart use of existing tools instead of reinventing.

**Your answer:** FastAPI (free OpenAPI docs + validation), SQLAlchemy (DB-agnostic
via the repository seam), Pydantic (one source of truth for schemas),
paho-mqtt + Mosquitto for MQTT, `rumqttc`/`serde` for the Rust agent, and an
in-process **amqtt** broker so the MQTT path is testable in CI with zero external
services. Docker Compose makes the whole stack one command.

---

## Rapid-fire questions to rehearse

- **"How do you stop a command running twice?"** Idempotent execution keyed on the
  command UUID; agents dedupe, and the server no-ops results on terminal commands.
- **"What happens if an agent dies mid-command?"** The lease/visibility-timeout
  expires and the command goes `DISPATCHED → PENDING` for re-dispatch (designed in
  the state machine; the sweeper is Part B).
- **"How do operators know an agent is alive?"** Heartbeats (HTTP) and MQTT status
  topic + last-will; the server derives `ONLINE/STALE/OFFLINE` from last-seen age.
- **"Security?"** Two planes: operators authenticate to the API (JWT); agents use
  per-agent API keys or mTLS and may only touch their own topics/commands. TLS on
  the broker. (Designed; Part B.)
- **"Why Rust for the agent?"** It runs on edge hardware: memory-safe with no GC
  pauses, tiny static binary, reliable for long-lived on-device processes — exactly
  what a device fleet needs.
- **"Why MQTT not plain HTTP/websockets?"** Lightweight, built for unreliable
  networks, pub/sub fan-out, works through NAT; the IoT standard.
- **"What would you do with more time?"** Part B: Postgres+Redis, long-polling,
  the lease sweeper, auth, metrics/observability, and a load test — all seamed in
  already.

---

## Three things to demo live if they ask

1. `docker compose up --build`, then post a command at `/docs` and watch it go
   `PENDING → … → SUCCEEDED`.
2. `pytest -q` → 22 passing, including the MQTT end-to-end test.
3. Open `docs/ARCHITECTURE.md` and walk the lifecycle + scaling section.
