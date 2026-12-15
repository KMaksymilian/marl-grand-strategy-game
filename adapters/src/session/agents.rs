//! Agents that choose the decisions of a turn for nations and settlements
//! (the shared turn contract of `simulation_core::application::turn_contract`):
//! here, the ML Brains agents in a Python process, which answer each turn
//! state with a turn request, one JSON line each.
use simulation_core::application::turn_contract::{TurnRequest, TurnState};
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::path::Path;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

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

/// The viewer server of ML Brains (`python -m ml_brain.viewer_server`), with
/// the agents of a configuration TOML (as for `python -m ml_brain run`).
pub struct PythonAgents {
    child: Child,
    link: LineAgents<BufWriter<ChildStdin>, BufReader<ChildStdout>>,
}

impl PythonAgents {
    /// Starts `python` with the agents of `config`; `root` is the directory
    /// holding the `ml_brain` package (the repository root). The server's
    /// messages go to this process's standard error.
    pub fn spawn(python: &str, config: &Path, root: &Path) -> io::Result<Self> {
        let mut child = Command::new(python)
            .args(["-m", "ml_brain.viewer_server", "--config"])
            .arg(config)
            .env("PYTHONPATH", root)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()?;
        // Buffered: a state is serialised in many small writes, each of which
        // would otherwise be a system call on the pipe.
        let output = BufWriter::new(child.stdin.take().expect("piped stdin"));
        let input = BufReader::new(child.stdout.take().expect("piped stdout"));
        let name = config.file_name().map_or_else(
            || config.display().to_string(),
            |name| name.to_string_lossy().into_owned(),
        );
        Ok(Self {
            child,
            link: LineAgents::new(format!("Python: {name}"), output, input),
        })
    }
}

impl Agents for PythonAgents {
    fn label(&self) -> &str {
        self.link.label()
    }

    fn decide(&mut self, state: &TurnState) -> Result<TurnRequest, String> {
        self.link.decide(state)
    }
}

impl Drop for PythonAgents {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}
