//! Turns run on a worker thread that owns the simulation and the agents, so
//! the window keeps drawing while agents think; each finished turn comes back
//! as a snapshot.
use super::agents::Agents;
use super::snapshot::WorldSnapshot;
use simulation_core::application::turn_contract::{self, TURN_CONTRACT_VERSION};
use simulation_core::simulation::{NationDecision, Simulation, SimulationTurnReport};
use std::sync::mpsc::{self, Receiver, Sender, TryRecvError};
use std::thread;

/// Decides for nations before a turn: a fixed script for trying the view, as
/// nothing else decides for nations yet.
pub trait NationScript: Send {
    fn decide(&mut self, simulation: &Simulation) -> Vec<NationDecision>;
}

/// Plays one turn: the agents (if any) decide for the settlements and the
/// script (if any) for the nations, the decisions are queued and the world
/// advances. Returns the report and notes about decisions the simulation
/// refused to queue.
pub fn play_turn(
    simulation: &mut Simulation,
    agents: Option<&mut (dyn Agents + 'static)>,
    script: Option<&mut (dyn NationScript + 'static)>,
) -> Result<(SimulationTurnReport, Vec<String>), String> {
    let mut notes = Vec::new();
    if let Some(agents) = agents {
        let mut state = turn_contract::observe(simulation, u64::MAX);
        // The tiles of every territory would make the message hundreds of
        // megabytes on a generated map; the reference policies do not use them.
        for observation in state.observations.values_mut() {
            observation.territory.clear();
        }
        let request = agents.decide(&state)?;
        if request.version != TURN_CONTRACT_VERSION {
            return Err(format!(
                "the agents answered with contract version {}, expected {TURN_CONTRACT_VERSION}",
                request.version
            ));
        }
        if request.turn != state.turn {
            return Err(format!(
                "the agents answered for turn {}, expected {}",
                request.turn, state.turn
            ));
        }
        for decision in request.decisions {
            let settlement = decision.settlement_id;
            if let Err(error) = simulation.queue_decision(decision) {
                notes.push(format!(
                    "Decision of settlement {settlement} refused: {error:?}"
                ));
            }
        }
    }
    if let Some(script) = script {
        for decision in script.decide(simulation) {
            let nation = decision.nation_id;
            if let Err(error) = simulation.queue_nation_decision(decision) {
                notes.push(format!("Decision of nation {nation} refused: {error:?}"));
            }
        }
    }
    let report = simulation
        .step()
        .map_err(|error| format!("the turn failed: {error:?}"))?;
    Ok((report, notes))
}

enum Command {
    NextTurn,
    DisconnectAgents,
}

pub enum Update {
    Turn(Box<WorldSnapshot>),
    Failed(String),
    AgentsDisconnected,
}

pub struct TurnRunner {
    commands: Sender<Command>,
    updates: Receiver<Update>,
    busy: bool,
    agents: Option<String>,
    scripted_nations: bool,
}

impl TurnRunner {
    /// Moves the simulation to a worker thread; returns the runner and the
    /// snapshot of the starting state.
    pub fn start(
        mut simulation: Simulation,
        mut agents: Option<Box<dyn Agents>>,
        mut script: Option<Box<dyn NationScript>>,
    ) -> (Self, WorldSnapshot) {
        let initial = WorldSnapshot::capture(simulation.world(), simulation.current_turn(), None);
        let label = agents.as_ref().map(|agents| agents.label().to_owned());
        let scripted_nations = script.is_some();
        let (commands, command_receiver) = mpsc::channel();
        let (update_sender, updates) = mpsc::channel();
        thread::spawn(move || {
            for command in command_receiver {
                let update = match command {
                    Command::DisconnectAgents => {
                        agents = None;
                        Update::AgentsDisconnected
                    }
                    Command::NextTurn => match play_turn(
                        &mut simulation,
                        agents.as_deref_mut(),
                        script.as_deref_mut(),
                    ) {
                        Ok((report, notes)) => {
                            let mut snapshot = WorldSnapshot::capture(
                                simulation.world(),
                                simulation.current_turn(),
                                Some(&report),
                            );
                            snapshot.events.extend(notes);
                            Update::Turn(Box::new(snapshot))
                        }
                        Err(error) => Update::Failed(error),
                    },
                };
                if update_sender.send(update).is_err() {
                    break;
                }
            }
        });
        let runner = Self {
            commands,
            updates,
            busy: false,
            agents: label,
            scripted_nations,
        };
        (runner, initial)
    }

    /// A turn is being played.
    pub fn is_busy(&self) -> bool {
        self.busy
    }

    /// Who decides for the settlements, or None when nobody does.
    pub fn agents(&self) -> Option<&str> {
        self.agents.as_deref()
    }

    /// A script decides for the nations.
    pub fn scripted_nations(&self) -> bool {
        self.scripted_nations
    }

    /// Starts the next turn unless one is being played.
    pub fn request_turn(&mut self) -> bool {
        if self.busy {
            return false;
        }
        self.busy = self.commands.send(Command::NextTurn).is_ok();
        self.busy
    }

    /// Lets the world run on without agents (after they failed).
    pub fn disconnect_agents(&mut self) {
        if !self.busy && self.commands.send(Command::DisconnectAgents).is_ok() {
            self.busy = true;
        }
    }

    /// The result of the last request, once it is ready.
    pub fn poll(&mut self) -> Option<Update> {
        match self.updates.try_recv() {
            Ok(update) => {
                self.busy = false;
                if matches!(update, Update::AgentsDisconnected) {
                    self.agents = None;
                }
                Some(update)
            }
            Err(TryRecvError::Empty) => None,
            Err(TryRecvError::Disconnected) => {
                self.busy = false;
                Some(Update::Failed("the simulation thread stopped".to_owned()))
            }
        }
    }
}
