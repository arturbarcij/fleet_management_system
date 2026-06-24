//! Simulated command executors — the Rust counterpart of
//! `agent/executors.py`. Each takes the command payload and returns an
//! [`Outcome`]. Adding a command type means adding one match arm.

use std::thread::sleep;
use std::time::Duration;

use rand::Rng;

/// The result of running a command locally on the agent.
#[derive(Debug, PartialEq)]
pub enum Outcome {
    Success(String),
    Failure(String),
}

/// Dispatch a command to the right executor.
pub fn execute(command_type: &str, payload: &str) -> Outcome {
    match command_type {
        "echo" => Outcome::Success(payload.to_string()),
        "sleep" => run_sleep(payload),
        "random_fail" => run_random_fail(payload),
        other => Outcome::Failure(format!("unknown command_type: {other}")),
    }
}

/// Sleep for `payload` seconds (clamped to [0, 60], matching the Python agent).
fn run_sleep(payload: &str) -> Outcome {
    if payload.is_empty() {
        return Outcome::Success("slept 0s".to_string());
    }
    match payload.parse::<f64>() {
        Ok(seconds) => {
            let seconds = seconds.clamp(0.0, 60.0); // negatives -> 0, like Python
            sleep(Duration::from_secs_f64(seconds));
            Outcome::Success(format!("slept {seconds}s"))
        }
        Err(_) => Outcome::Failure(format!("invalid duration: {payload:?}")),
    }
}

/// Fail with probability `payload` (default 0.5), to exercise the FAILED path.
fn run_random_fail(payload: &str) -> Outcome {
    let prob = if payload.is_empty() { 0.5 } else { payload.parse::<f64>().unwrap_or(0.5) };
    if rand::thread_rng().gen::<f64>() < prob {
        Outcome::Failure("simulated random failure".to_string())
    } else {
        Outcome::Success("ok".to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn echo_returns_payload() {
        assert_eq!(execute("echo", "hi"), Outcome::Success("hi".to_string()));
    }

    #[test]
    fn sleep_rejects_bad_input() {
        match execute("sleep", "not-a-number") {
            Outcome::Failure(msg) => assert!(msg.contains("invalid duration")),
            other => panic!("expected failure, got {other:?}"),
        }
    }

    #[test]
    fn random_fail_prob_one_always_fails() {
        assert!(matches!(execute("random_fail", "1"), Outcome::Failure(_)));
    }

    #[test]
    fn random_fail_prob_zero_always_succeeds() {
        assert!(matches!(execute("random_fail", "0"), Outcome::Success(_)));
    }

    #[test]
    fn unknown_command_fails() {
        match execute("reboot", "") {
            Outcome::Failure(msg) => assert!(msg.contains("unknown command_type")),
            other => panic!("expected failure, got {other:?}"),
        }
    }
}
