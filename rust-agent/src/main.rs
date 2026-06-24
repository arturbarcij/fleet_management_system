//! Rust remote agent for the fleet management system.
//!
//! It speaks the same MQTT contract as the Python agent:
//!   * subscribe to `fleet/{id}/commands` for work,
//!   * publish `RUNNING` then a terminal result to `fleet/{id}/results`,
//!   * announce itself on `fleet/{id}/status` (with an MQTT last will so the
//!     broker reports us offline if we crash).
//!
//! Run with a broker reachable at AGENT_MQTT_HOST:AGENT_MQTT_PORT:
//!   `AGENT_ID=truck-1 cargo run`

mod executors;
mod messages;
mod workers;

use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::Result;
use rumqttc::{Client, Event, Incoming, LastWill, MqttOptions, QoS};

use executors::Outcome;
use messages::{Command, ResultMessage, StatusMessage};
use workers::{CommandDedup, DedupDecision, WorkerPool};

/// Configuration read from `AGENT_*` environment variables.
struct Config {
    id: String,
    name: String,
    capabilities: Vec<String>,
    host: String,
    port: u16,
    worker_count: usize,
    queue_size: usize,
    dedup_capacity: usize,
}

impl Config {
    fn from_env() -> Self {
        let capabilities = env_or("AGENT_CAPABILITIES", "echo,sleep,random_fail")
            .split(',')
            .filter(|s| !s.is_empty())
            .map(str::to_string)
            .collect();
        Config {
            id: env_or("AGENT_ID", "rust-agent-1"),
            name: env_or("AGENT_NAME", "Rust Agent"),
            capabilities,
            host: env_or("AGENT_MQTT_HOST", "localhost"),
            port: env_or("AGENT_MQTT_PORT", "1883").parse().unwrap_or(1883),
            worker_count: env_or("AGENT_WORKERS", "4").parse().unwrap_or(4).max(1),
            queue_size: env_or("AGENT_QUEUE_SIZE", "64").parse().unwrap_or(64).max(1),
            dedup_capacity: env_or("AGENT_DEDUP_SIZE", "256")
                .parse()
                .unwrap_or(256)
                .max(1),
        }
    }
}

fn env_or(key: &str, default: &str) -> String {
    std::env::var(key).unwrap_or_else(|_| default.to_string())
}

fn commands_topic(id: &str) -> String {
    format!("fleet/{id}/commands")
}
fn results_topic(id: &str) -> String {
    format!("fleet/{id}/results")
}
fn status_topic(id: &str) -> String {
    format!("fleet/{id}/status")
}

fn main() -> Result<()> {
    let cfg = Config::from_env();
    println!(
        "[agent {}] connecting to {}:{} (workers={}, queue={})",
        cfg.id, cfg.host, cfg.port, cfg.worker_count, cfg.queue_size
    );

    let mut opts = MqttOptions::new(format!("agent-{}", cfg.id), cfg.host.clone(), cfg.port);
    opts.set_keep_alive(Duration::from_secs(60));

    // Last will: if we disconnect unexpectedly, the broker publishes "offline".
    let offline = serde_json::to_vec(&status_message(&cfg, "offline"))?;
    opts.set_last_will(LastWill::new(
        status_topic(&cfg.id),
        offline,
        QoS::AtLeastOnce,
        false,
    ));

    let (client, mut connection) = Client::new(opts, 32);

    let dedup = Arc::new(Mutex::new(CommandDedup::new(cfg.dedup_capacity)));
    let pool = WorkerPool::spawn(
        cfg.worker_count,
        cfg.queue_size,
        client.clone(),
        cfg.id.clone(),
        Arc::clone(&dedup),
        handle_command,
    );

    // The connection iterator drives the network and auto-reconnects.
    for event in connection.iter() {
        match event {
            // Connected (or reconnected): (re)subscribe and (re)announce.
            // rumqttc does not auto-resubscribe, so this must happen on every
            // ConnAck or we silently stop receiving commands after a reconnect.
            Ok(Event::Incoming(Incoming::ConnAck(_))) => on_connected(&client, &cfg),
            Ok(Event::Incoming(Incoming::Publish(p))) => {
                dispatch_publish(&client, &cfg.id, &pool, &dedup, &p.payload);
            }
            Ok(_) => {}
            Err(e) => {
                eprintln!("[agent {}] connection error: {e}; retrying...", cfg.id);
                std::thread::sleep(Duration::from_secs(1));
            }
        }
    }
    Ok(())
}

/// Parse, dedupe, and enqueue one MQTT command payload.
fn dispatch_publish(
    client: &Client,
    agent_id: &str,
    pool: &WorkerPool,
    dedup: &Arc<Mutex<CommandDedup>>,
    payload: &[u8],
) {
    let command: Command = match serde_json::from_slice(payload) {
        Ok(command) => command,
        Err(e) => {
            eprintln!("[agent {agent_id}] invalid command payload: {e}");
            return;
        }
    };

    let dedup_action = {
        let mut guard = dedup.lock().unwrap();
        guard.try_start(&command.id)
    };
    match dedup_action {
        DedupDecision::Accept => {}
        DedupDecision::DuplicateInFlight => {
            eprintln!("[agent {agent_id}] ignoring duplicate command {} (in flight)", command.id);
            return;
        }
        DedupDecision::DuplicateCompleted => {
            eprintln!(
                "[agent {agent_id}] ignoring duplicate command {} (already completed)",
                command.id
            );
            return;
        }
    }

    match pool.try_enqueue(command) {
        Ok(()) => {}
        Err(command) => {
            dedup.lock().unwrap().release(&command.id);
            eprintln!(
                "[agent {agent_id}] command queue full; rejecting {}",
                command.id
            );
            if let Err(e) = publish_result(
                client,
                agent_id,
                &command.id,
                "FAILED",
                None,
                Some("agent command queue full".to_string()),
            ) {
                eprintln!("[agent {agent_id}] could not publish queue-full result: {e}");
            }
        }
    }
}

/// (Re)subscribe to our command topic and announce we're online. Errors are
/// logged rather than propagated, so a transient hiccup never kills the agent.
fn on_connected(client: &Client, cfg: &Config) {
    if let Err(e) = client.subscribe(commands_topic(&cfg.id), QoS::AtLeastOnce) {
        eprintln!("[agent {}] subscribe failed: {e}", cfg.id);
    }
    match serde_json::to_vec(&status_message(cfg, "online")) {
        Ok(online) => {
            if let Err(e) = client.publish(status_topic(&cfg.id), QoS::AtLeastOnce, false, online) {
                eprintln!("[agent {}] online announce failed: {e}", cfg.id);
            }
        }
        Err(e) => eprintln!("[agent {}] could not encode status: {e}", cfg.id),
    }
    println!("[agent {}] online and subscribed", cfg.id);
}

/// Execute one command and publish RUNNING followed by the terminal result.
fn handle_command(client: &Client, agent_id: &str, command: &Command) -> Result<()> {
    println!(
        "[agent {agent_id}] executing {} ({})",
        command.id, command.command_type
    );

    publish_result(client, agent_id, &command.id, "RUNNING", None, None)?;

    match executors::execute(&command.command_type, &command.payload) {
        Outcome::Success(output) => {
            publish_result(client, agent_id, &command.id, "SUCCEEDED", Some(output), None)?;
        }
        Outcome::Failure(error) => {
            publish_result(client, agent_id, &command.id, "FAILED", None, Some(error))?;
        }
    }
    Ok(())
}

fn publish_result(
    client: &Client,
    agent_id: &str,
    command_id: &str,
    status: &str,
    result: Option<String>,
    error: Option<String>,
) -> Result<()> {
    let msg = ResultMessage {
        command_id: command_id.to_string(),
        status: status.to_string(),
        result,
        error,
    };
    let payload = serde_json::to_vec(&msg)?;
    client
        .publish(results_topic(agent_id), QoS::AtLeastOnce, false, payload)
        .map_err(|e| anyhow::anyhow!("publish failed: {e}"))?;
    Ok(())
}

fn status_message(cfg: &Config, state: &str) -> StatusMessage {
    StatusMessage {
        agent_id: cfg.id.clone(),
        name: cfg.name.clone(),
        capabilities: cfg.capabilities.clone(),
        state: state.to_string(),
    }
}
