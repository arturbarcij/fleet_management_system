# Learning MQTT & Rust (with this repo as your map)

A focused path to understanding the two technologies this project uses, with
pointers to exactly where each concept shows up in the code so you can connect
theory to something concrete.

## Part 1 — MQTT

### The mental model (10 minutes)

MQTT is a lightweight **publish/subscribe** protocol. Clients never talk to each
other directly; they talk to a **broker**. A publisher sends a message to a
**topic** (a string like `fleet/truck-1/commands`); the broker delivers it to
every client **subscribed** to that topic. That decoupling is the whole point:
the server doesn't need to know an agent's address, only the topic.

Four ideas to nail down, and where they appear here:

- **Topics & wildcards.** Hierarchical strings separated by `/`. Subscribers can
  use wildcards: `+` (one level) and `#` (everything below). In this repo the
  server subscribes to `fleet/+/results` to hear every agent at once — see
  `server/mqtt/topics.py`.
- **QoS (quality of service).** 0 = at most once, 1 = at least once, 2 = exactly
  once. We use **QoS 1** everywhere, which is why the server's result handling is
  **idempotent** (a redelivered message must not corrupt state) — see
  `report_result` in `server/services/fleet_service.py`.
- **Retained messages & Last Will (LWT).** A "last will" is a message the broker
  publishes *on your behalf* if you disconnect unexpectedly. Both agents set an
  LWT on their `status` topic so the server learns they died — see
  `agent/mqtt_agent.py` (`will_set`) and `rust-agent/src/main.rs`
  (`set_last_will`).
- **Keep-alive & sessions.** Clients ping the broker periodically; the broker
  marks them dead if pings stop. That's the `keep_alive` setting in both agents.

### Recommended sources

- **HiveMQ "MQTT Essentials"** — the best free conceptual series, one short
  article per concept: <https://www.hivemq.com/mqtt-essentials/>
- **MQTT.org** — the protocol's home, with the spec and a software list:
  <https://mqtt.org/>
- **EMQX "MQTT Guide"** — practical, modern, lots of examples:
  <https://www.emqx.com/en/mqtt-guide>
- **AWS "Designing MQTT Topics"** — how to structure topics well (we follow its
  one-command-topic / one-data-topic advice):
  <https://docs.aws.amazon.com/whitepapers/latest/designing-mqtt-topics-aws-iot-core/welcome.html>
- **Hands-on:** install Mosquitto and play with `mosquitto_sub`/`mosquitto_pub`
  in two terminals. Then `docker compose up` here and watch real traffic with
  `mosquitto_sub -t 'fleet/#' -v`.

### A 30-minute exercise

With the stack running (`docker compose up --build`), open a terminal and run
`mosquitto_sub -t 'fleet/#' -v`. Post a command via the server's `/docs` page and
watch the command, the `RUNNING` result, and the final result scroll past on
their topics. This makes the whole architecture click.

## Part 2 — Rust

### How to approach it

Rust's learning curve is mostly three ideas: **ownership/borrowing**, **the type
system (enums, `Result`, `Option`, traits)**, and **error handling**. Don't try
to learn everything — learn enough to read and extend `rust-agent/`.

Map to this repo:

- **Enums + pattern matching.** `Outcome::Success | Failure` in
  `rust-agent/src/executors.rs`, matched with `match`. This is the heart of
  idiomatic Rust.
- **Structs + traits via derive.** `#[derive(Serialize, Deserialize)]` on the
  message structs in `src/messages.rs` — `serde` generates the JSON conversion.
- **`Result<T, E>` and `?`.** Every fallible call in `src/main.rs` ends in `?`,
  which returns the error early. `anyhow::Result` keeps the error type simple.
- **Ownership/borrowing.** Notice `&client`, `&cfg`, `.clone()` — these are the
  borrow checker in action. When the compiler complains, it's teaching you who
  owns what.

### Recommended sources

- **"The Rust Programming Language" (the Book)** — the canonical, free, and
  genuinely good starting point. Read ch. 1–10, then ch. 13 (iterators/closures):
  <https://doc.rust-lang.org/book/>
- **Rustlings** — small compiler-driven exercises; the fastest way to build
  intuition: <https://github.com/rust-lang/rustlings>
- **Rust by Example** — runnable snippets when you want to see a concept fast:
  <https://doc.rust-lang.org/rust-by-example/>
- **`rumqttc` docs** — the MQTT client this agent uses; read the examples:
  <https://docs.rs/rumqttc>
- **Tokio tutorial** — async Rust, for when you outgrow the sync client and want
  the async version: <https://tokio.rs/tokio/tutorial>
- **Comprehensive Rust (Google)** — a fast, structured course if you prefer
  slides: <https://google.github.io/comprehensive-rust/>

### A suggested order for this week

1. Install Rust (`rustup`), run `cargo test` in `rust-agent/` — see green tests.
2. Read the Book ch. 1–6 (ownership, structs, enums, `match`).
3. Re-read `executors.rs` and `messages.rs` — they should now make sense.
4. Add a new executor (e.g. `uppercase`) and a unit test for it. Compile, test.
5. Read the Book ch. 9 (error handling) and skim `rumqttc` examples; re-read
   `main.rs`.

By step 5 you'll be able to explain the Rust agent line by line in an interview —
which is exactly the signal Teton is looking for.
