//! The MQTT message contract, shared (by convention) with the Python server.
//!
//! These structs must serialize to the exact same JSON the server's
//! `server/mqtt/messages.py` expects. Keeping them small and explicit is what
//! lets a Rust agent and a Python agent talk to the same server.

use serde::{Deserialize, Serialize};

/// Incoming: `server -> agent` on `fleet/{agent_id}/commands`.
#[derive(Debug, Deserialize)]
pub struct Command {
    pub id: String,
    pub command_type: String,
    #[serde(default)]
    pub payload: String,
}

/// Outgoing: `agent -> server` on `fleet/{agent_id}/results`.
#[derive(Debug, Serialize)]
pub struct ResultMessage {
    pub command_id: String,
    pub status: String, // "RUNNING" | "SUCCEEDED" | "FAILED"
    pub result: Option<String>,
    pub error: Option<String>,
}

/// Outgoing: `agent -> server` on `fleet/{agent_id}/status`.
#[derive(Debug, Serialize)]
pub struct StatusMessage {
    pub agent_id: String,
    pub name: String,
    pub capabilities: Vec<String>,
    pub state: String, // "online" | "offline"
}
