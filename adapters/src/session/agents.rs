//! Agents that choose the decisions of a turn for nations and settlements
//! (the shared turn contract of `simulation_core::application::turn_contract`).
//! The viewer does not start any yet; `LineAgents` speaks to agents behind a
//! line-based connection, e.g. another process.
use simulation_core::application::turn_contract::{TurnRequest, TurnState};
use std::io::{self, BufRead, Write};

pub trait Agents: Send {
    /// A short description for the view.
    fn label(&self) -> &str;
    /// The decisions for the turn that follows `state`.
    fn decide(&mut self, state: &TurnState) -> Result<TurnRequest, String>;
}

/// Agents behind a line-based connection: a state goes out, a request or
/// `{"error": ...}` comes back.
pub struct LineAgents<W, R> {
    label: String,
    output: W,
    input: R,
}

impl<W: Write + Send, R: BufRead + Send> LineAgents<W, R> {
    pub fn new(label: impl Into<String>, output: W, input: R) -> Self {
        Self {
            label: label.into(),
            output,
            input,
        }
    }
}

#[derive(serde::Deserialize)]
#[serde(untagged)]
enum Reply {
    Error { error: String },
    Request(TurnRequest),
}

impl<W: Write + Send, R: BufRead + Send> Agents for LineAgents<W, R> {
    fn label(&self) -> &str {
        &self.label
    }

    fn decide(&mut self, state: &TurnState) -> Result<TurnRequest, String> {
        let sent = serde_json::to_writer(&mut self.output, state)
            .map_err(io::Error::from)
            .and_then(|()| self.output.write_all(b"\n"))
            .and_then(|()| self.output.flush());
        sent.map_err(|error| format!("cannot send the turn to the agents: {error}"))?;
        let mut line = String::new();
        match self.input.read_line(&mut line) {
            Ok(0) => return Err("the agents closed the connection".to_owned()),
            Err(error) => return Err(format!("cannot read the agents' reply: {error}")),
            Ok(_) => {}
        }
        match serde_json::from_str(&line) {
            Ok(Reply::Request(request)) => Ok(request),
            Ok(Reply::Error { error }) => Err(format!("the agents failed: {error}")),
            Err(error) => Err(format!("invalid reply from the agents: {error}")),
        }
    }
}
