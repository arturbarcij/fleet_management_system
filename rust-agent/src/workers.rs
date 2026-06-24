//! Bounded command workers and duplicate-delivery suppression.
//!
//! Commands are queued on a bounded channel so a burst cannot spawn unbounded
//! threads. A small dedup cache skips redelivered MQTT messages while a command
//! is in flight or after we have published a terminal result.

use std::collections::{HashSet, VecDeque};
use std::sync::{mpsc, Arc, Mutex};
use std::thread;

use anyhow::Result;
use rumqttc::Client;

use crate::messages::Command;

/// Whether an incoming command id should be accepted for execution.
#[derive(Debug, PartialEq, Eq)]
pub enum DedupDecision {
    Accept,
    DuplicateInFlight,
    DuplicateCompleted,
}

/// Tracks command ids currently executing and recently finished (terminal result
/// published). Bounded so memory stays fixed regardless of uptime.
pub struct CommandDedup {
    in_flight: HashSet<String>,
    completed: HashSet<String>,
    completed_order: VecDeque<String>,
    capacity: usize,
}

impl CommandDedup {
    pub fn new(capacity: usize) -> Self {
        Self {
            in_flight: HashSet::new(),
            completed: HashSet::new(),
            completed_order: VecDeque::new(),
            capacity: capacity.max(1),
        }
    }

    pub fn try_start(&mut self, id: &str) -> DedupDecision {
        if self.in_flight.contains(id) {
            return DedupDecision::DuplicateInFlight;
        }
        if self.completed.contains(id) {
            return DedupDecision::DuplicateCompleted;
        }
        self.in_flight.insert(id.to_string());
        DedupDecision::Accept
    }

    /// Command reached a terminal result on the wire; ignore future duplicates.
    pub fn finish_success(&mut self, id: &str) {
        self.in_flight.remove(id);
        self.completed.insert(id.to_string());
        self.completed_order.push_back(id.to_string());
        while self.completed_order.len() > self.capacity {
            if let Some(old) = self.completed_order.pop_front() {
                self.completed.remove(&old);
            }
        }
    }

    /// Processing failed before a terminal result; allow MQTT redelivery.
    pub fn release(&mut self, id: &str) {
        self.in_flight.remove(id);
    }
}

pub struct WorkerPool {
    sender: mpsc::SyncSender<Command>,
    _handles: Vec<thread::JoinHandle<()>>,
}

impl WorkerPool {
    pub fn spawn(
        worker_count: usize,
        queue_size: usize,
        client: Client,
        agent_id: String,
        dedup: Arc<Mutex<CommandDedup>>,
        handler: fn(&Client, &str, &Command) -> Result<()>,
    ) -> Self {
        let (sender, receiver) = mpsc::sync_channel(queue_size.max(1));
        let receiver = Arc::new(Mutex::new(receiver));
        let mut handles = Vec::with_capacity(worker_count.max(1));

        for _ in 0..worker_count.max(1) {
            let receiver = Arc::clone(&receiver);
            let client = client.clone();
            let agent_id = agent_id.clone();
            let dedup = Arc::clone(&dedup);
            handles.push(thread::spawn(move || {
                loop {
                    let command: Command = match receiver.lock().unwrap().recv() {
                        Ok(cmd) => cmd,
                        Err(_) => break,
                    };
                    let command_id = command.id.clone();
                    match handler(&client, &agent_id, &command) {
                        Ok(()) => dedup.lock().unwrap().finish_success(&command_id),
                        Err(e) => {
                            eprintln!("[agent {agent_id}] error handling command {command_id}: {e}");
                            dedup.lock().unwrap().release(&command_id);
                        }
                    }
                }
            }));
        }

        Self {
            sender,
            _handles: handles,
        }
    }

    pub fn try_enqueue(&self, command: Command) -> Result<(), Command> {
        self.sender.try_send(command).map_err(|e| match e {
            mpsc::TrySendError::Full(cmd) | mpsc::TrySendError::Disconnected(cmd) => cmd,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dedup_rejects_in_flight_and_completed() {
        let mut dedup = CommandDedup::new(2);
        assert_eq!(dedup.try_start("a"), DedupDecision::Accept);
        assert_eq!(dedup.try_start("a"), DedupDecision::DuplicateInFlight);
        dedup.finish_success("a");
        assert_eq!(dedup.try_start("a"), DedupDecision::DuplicateCompleted);
    }

    #[test]
    fn dedup_release_allows_retry() {
        let mut dedup = CommandDedup::new(8);
        assert_eq!(dedup.try_start("b"), DedupDecision::Accept);
        dedup.release("b");
        assert_eq!(dedup.try_start("b"), DedupDecision::Accept);
    }

    #[test]
    fn dedup_evicts_oldest_completed() {
        let mut dedup = CommandDedup::new(2);
        for id in ["one", "two", "three"] {
            assert_eq!(dedup.try_start(id), DedupDecision::Accept);
            dedup.finish_success(id);
        }
        // "one" fell out of the completed cache; redelivery is allowed.
        assert_eq!(dedup.try_start("one"), DedupDecision::Accept);
        assert_eq!(dedup.try_start("two"), DedupDecision::DuplicateCompleted);
    }
}
