//! A persistent JSON Lines transport for settlement policy runners.
use serde::{Deserialize, Serialize};
use simulation_core::application::scenario::Scenario;
use simulation_core::application::turn_contract::{self, TurnRequestV1};
use std::fmt::Display;
use std::io::{self, BufRead, Write};
use std::path::Path;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Request {
    Reset { seed: Option<u64> },
    Step { request: TurnRequestV1 },
}

#[derive(Serialize)]
struct Success<T> {
    ok: bool,
    result: T,
}

#[derive(Serialize)]
struct Failure {
    ok: bool,
    error: String,
}

fn write_response<T: Serialize>(
    output: &mut impl Write,
    result: Result<T, impl Display>,
) -> io::Result<()> {
    match result {
        Ok(result) => serde_json::to_writer(&mut *output, &Success { ok: true, result })?,
        Err(error) => serde_json::to_writer(
            &mut *output,
            &Failure {
                ok: false,
                error: error.to_string(),
            },
        )?,
    }
    output.write_all(b"\n")?;
    output.flush()
}

fn serve(path: &Path, mut input: impl BufRead, mut output: impl Write) -> io::Result<()> {
    let mut scenario: Option<Scenario> = None;
    let mut line = Vec::new();
    while input.read_until(b'\n', &mut line)? != 0 {
        match serde_json::from_slice(&line) {
            Ok(Request::Reset { seed }) => {
                let result = Scenario::load_with_seed(path, seed).map(|loaded| {
                    let state = turn_contract::observe(&loaded.simulation, loaded.turn_limit);
                    scenario = Some(loaded);
                    state
                });
                write_response(&mut output, result)?;
            }
            Ok(Request::Step { request }) => {
                let result = scenario
                    .as_mut()
                    .ok_or_else(|| "reset is required before step".to_owned())
                    .and_then(|scenario| {
                        turn_contract::step(&mut scenario.simulation, scenario.turn_limit, request)
                            .map_err(|error| error.to_string())
                    });
                write_response(&mut output, result)?;
            }
            Err(error) => write_response(&mut output, Err::<(), _>(error))?,
        }
        line.clear();
    }
    Ok(())
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args_os().skip(1);
    let path = args.next().ok_or("usage: settlement_bridge SCENARIO")?;
    if args.next().is_some() {
        return Err("usage: settlement_bridge SCENARIO".into());
    }
    serve(Path::new(&path), io::stdin().lock(), io::stdout().lock())?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn protocol_errors_preserve_the_turn_and_reset_replaces_the_episode() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
        let requests = [
            r#"{"op":"step","request":{"version":1,"turn":0}}"#,
            r#"{"op":"reset","seed":42}"#,
            "{",
            r#"{"op":"step","request":{"version":1,"turn":1}}"#,
            r#"{"op":"step","request":{"version":1,"turn":0}}"#,
            r#"{"op":"reset","seed":42}"#,
        ]
        .join("\n");

        let mut output = Vec::new();
        serve(&path, requests.as_bytes(), &mut output).unwrap();
        let replies: Vec<Value> = String::from_utf8(output)
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();

        assert_eq!(replies.len(), 6);
        assert_eq!(replies[0]["ok"], false);
        assert_eq!(replies[1]["result"]["turn"], 0);
        assert_eq!(replies[2]["ok"], false);
        assert_eq!(replies[3]["ok"], false);
        assert_eq!(replies[4]["result"]["state"]["turn"], 1);
        assert_eq!(replies[4]["result"]["decisions"], serde_json::json!([]));
        assert_eq!(replies[1], replies[5]);
    }

    #[test]
    fn reset_can_override_the_configured_seed() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
        assert_eq!(Scenario::load(&path).unwrap().seed, 2026);
        assert_eq!(Scenario::load_with_seed(path, Some(42)).unwrap().seed, 42);
    }
}
