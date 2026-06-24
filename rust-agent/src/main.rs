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

use std::time::Duration;

use anyhow::Result;
use rumqttc::{Client, Event, Incoming, LastWill, MqttOptions, QoS};

use executors::Outcome;
use messages::{Command, ResultMessage, StatusMessage};

/// Configuration read from `AGENT_*` environment variables.
struct Config {
    id: String,
    name: String,
    capabilities: Vec<String>,
    host: String,
    port: u16,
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
    println!("[agent {}] connecting to {}:{}", cfg.id, cfg.host, cfg.port);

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

    // The sync client returns a Connection whose iterator drives the network
    // and auto-reconnects. We publish via the cloneable `client` handle.
    let (client, mut connection) = Client::new(opts, 10);
    client.subscribe(commands_topic(&cfg.id), QoS::AtLeastOnce)?;

    for event in connection.iter() {
        match event {
            // Connected (or reconnected): (re)announce ourselves.
            Ok(Event::Incoming(Incoming::ConnAck(_))) => {
                let online = serde_json::to_vec(&status_message(&cfg, "online"))?;
                client.publish(status_topic(&cfg.id), QoS::AtLeastOnce, false, online)?;
                println!("[agent {}] online and subscribed", cfg.id);
            }
            // A command arrived.
            Ok(Event::Incoming(Incoming::Publish(p))) => {
                if let Err(e) = handle_command(&client, &cfg, &p.payload) {
                    eprintln!("[agent {}] error handling command: {e}", cfg.id);
                }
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

/// Execute one command and publish RUNNING followed by the terminal result.
fn handle_command(client: &Client, cfg: &Config, payload: &[u8]) -> Result<()> {
    let command: Command = serde_json::from_slice(payload)?;
    println!("[agent {}] executing {} ({})", cfg.id, command.id, command.command_type);

    publish_result(client, cfg, &command.id, "RUNNING", None, None)?;

    match executors::execute(&command.command_type, &command.payload) {
        Outcome::Success(output) => {
            publish_result(client, cfg, &command.id, "SUCCEEDED", Some(output), None)?;
        }
        Outcome::Failure(error) => {
            publish_result(client, cfg, &command.id, "FAILED", None, Some(error))?;
        }
    }
    Ok(())
}

fn publish_result(
    client: &Client,
    cfg: &Config,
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
    client.publish(results_topic(&cfg.id), QoS::AtLeastOnce, false, payload)?;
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
