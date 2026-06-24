# Rust Fleet Agent

A remote agent written in Rust that receives commands over **MQTT**, simulates
executing them, and reports results back — the same contract as the Python
agent in `../agent/`. This demonstrates that, because the transport is MQTT,
agents can be written in any language; the server doesn't care.

## Why this exists

Teton's fleet management stack is **Rust + MQTT**. This agent mirrors that:
`rumqttc` for MQTT, `serde` for the JSON message contract, a small executor
registry for the simulated work.

## Prerequisites

- Rust toolchain (`rustup`, which provides `cargo`). Install from <https://rustup.rs>.
- A reachable MQTT broker (the repo's `docker-compose.yml` starts Mosquitto).

## Build, test, run

```bash
cd rust-agent

# Compile
cargo build

# Run the unit tests for the executors
cargo test

# Run the agent (point it at your broker)
AGENT_ID=truck-1 AGENT_MQTT_HOST=localhost AGENT_MQTT_PORT=1883 cargo run
```

Then, from the server side, post a command to `truck-1` (see the top-level
README) and watch the agent pick it up, execute it, and report the result.

## Configuration (env vars)

| Variable | Default | Meaning |
|----------|---------|---------|
| `AGENT_ID` | `rust-agent-1` | Unique agent id (the `{id}` in topic names). |
| `AGENT_NAME` | `Rust Agent` | Human-friendly name. |
| `AGENT_CAPABILITIES` | `echo,sleep,random_fail` | Comma-separated command types. |
| `AGENT_MQTT_HOST` | `localhost` | Broker host. |
| `AGENT_MQTT_PORT` | `1883` | Broker port. |

## Layout

```
src/
  main.rs        connect, subscribe, event loop, publish results
  executors.rs   simulated commands (echo, sleep, random_fail) + unit tests
  messages.rs    serde structs for the MQTT JSON contract
```

## MQTT topics

```
fleet/{id}/commands   server -> agent   (subscribe)
fleet/{id}/results    agent -> server   (publish: RUNNING, then SUCCEEDED/FAILED)
fleet/{id}/status     agent -> server   (publish: online/offline; last-will on crash)
```

> Note: this Rust crate was authored alongside the Python project but compiled
> and tested on the developer's machine (the build environment used to generate
> it had no Rust toolchain). Run `cargo build` / `cargo test` to verify locally;
> the executor unit tests give a quick green check.
