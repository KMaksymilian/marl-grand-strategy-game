//! Settlement agents that choose the decisions of a turn: here, policies in a
//! Python process that answer each turn state with a turn request, one JSON
//! line each (the turn contract of `simulation_core::application::turn_contract`).
use simulation_core::application::turn_contract::{TurnRequestV1, TurnStateV1};
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::path::Path;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

pub trait Agents: Send {
    /// A short description for the view.
    fn label(&self) -> &str;
    /// The decisions for the turn that follows `state`.
    fn decide(&mut self, state: &TurnStateV1) -> Result<TurnRequestV1, String>;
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
    Request(TurnRequestV1),
}

impl<W: Write + Send, R: BufRead + Send> Agents for LineAgents<W, R> {
    fn label(&self) -> &str {
        &self.label
    }

    fn decide(&mut self, state: &TurnStateV1) -> Result<TurnRequestV1, String> {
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

/// The policy server of `ml_brain` (`python -m marl_env.policy_server`).
pub struct PythonAgents {
    child: Child,
    link: LineAgents<BufWriter<ChildStdin>, BufReader<ChildStdout>>,
}

impl PythonAgents {
    /// Starts `python` with the policy `policy`; `sources` is the directory
    /// holding the `marl_env` package.
    pub fn spawn(python: &str, policy: &str, sources: &Path) -> io::Result<Self> {
        let mut child = Command::new(python)
            .args(["-m", "marl_env.policy_server", "--policy", policy])
            .env("PYTHONPATH", sources)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()?;
        // Buffered: a state is serialised in many small writes, each of which
        // would otherwise be a system call on the pipe.
        let output = BufWriter::new(child.stdin.take().expect("piped stdin"));
        let input = BufReader::new(child.stdout.take().expect("piped stdout"));
        Ok(Self {
            child,
            link: LineAgents::new(format!("Python: {policy}"), output, input),
        })
    }
}

impl Agents for PythonAgents {
    fn label(&self) -> &str {
        self.link.label()
    }

    fn decide(&mut self, state: &TurnStateV1) -> Result<TurnRequestV1, String> {
        self.link.decide(state)
    }
}

impl Drop for PythonAgents {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
