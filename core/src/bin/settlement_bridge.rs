//! A persistent JSON Lines transport for settlement policy runners.
use serde::{Deserialize, Serialize};
use simulation_core::application::scenario::Scenario;
use simulation_core::application::turn_contract::{self, TurnRequestV1};
use simulation_core::application::turn_contract_v2::{
    self, TurnErrorCodeV2, TurnErrorV2, TurnRequestV2,
};
use std::fmt::Display;
use std::io::{self, BufRead, Write};
use std::path::Path;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Request {
    Reset { seed: Option<u64> },
    Step { request: TurnRequestV1 },
}

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum RequestV2 {
    ResetV2 { seed: Option<u64> },
    StepV2 { request: TurnRequestV2 },
}

enum Session {
    V1(Scenario),
    V2(Scenario),
}

impl Session {
    fn turn(&self) -> u64 {
        match self {
            Self::V1(scenario) | Self::V2(scenario) => scenario.simulation.current_turn(),
        }
    }
}

#[derive(Serialize)]
struct Success<T> {
    ok: bool,
    result: T,
}

#[derive(Serialize)]
struct Failure<E> {
    ok: bool,
    error: E,
}

fn write_response<T: Serialize>(
    output: &mut impl Write,
    result: Result<T, impl Display>,
) -> io::Result<()> {
    write_envelope(output, result.map_err(|error| error.to_string()))
}

fn write_envelope<T: Serialize, E: Serialize>(
    output: &mut impl Write,
    result: Result<T, E>,
) -> io::Result<()> {
    match result {
        Ok(result) => serde_json::to_writer(&mut *output, &Success { ok: true, result })?,
        Err(error) => serde_json::to_writer(&mut *output, &Failure { ok: false, error })?,
    }
    output.write_all(b"\n")?;
    output.flush()
}

fn serve_v2(
    path: &Path,
    line: &[u8],
    session: &mut Option<Session>,
    output: &mut impl Write,
) -> io::Result<()> {
    let turn = session.as_ref().map(Session::turn);
    match serde_json::from_slice(line) {
        Ok(RequestV2::ResetV2 { seed }) => {
            let result = Scenario::load_without_opening_decisions(path, seed)
                .map(|loaded| {
                    let state = turn_contract_v2::observe_v2(&loaded.simulation, loaded.turn_limit);
                    *session = Some(Session::V2(loaded));
                    state
                })
                .map_err(|error| {
                    TurnErrorV2::new(TurnErrorCodeV2::InvalidRequest, error.to_string(), turn)
                });
            write_envelope(output, result)
        }
        Ok(RequestV2::StepV2 { request }) => {
            let result = match session {
                Some(Session::V2(scenario)) => turn_contract_v2::step_v2(
                    &mut scenario.simulation,
                    scenario.turn_limit,
                    request,
                ),
                _ => Err(TurnErrorV2::new(
                    TurnErrorCodeV2::WrongSession,
                    "reset_v2 is required before step_v2",
                    turn,
                )),
            };
            write_envelope(output, result)
        }
        Err(error) => write_envelope(
            output,
            Err::<(), _>(TurnErrorV2::new(
                TurnErrorCodeV2::InvalidRequest,
                error.to_string(),
                turn,
            )),
        ),
    }
}

fn serve(path: &Path, mut input: impl BufRead, mut output: impl Write) -> io::Result<()> {
    #[derive(Deserialize)]
    struct Operation<'a> {
        #[serde(borrow)]
        op: std::borrow::Cow<'a, str>,
    }

    let mut session = None;
    let mut line = Vec::new();
    while input.read_until(b'\n', &mut line)? != 0 {
        if serde_json::from_slice::<Operation<'_>>(&line)
            .is_ok_and(|message| matches!(message.op.as_ref(), "reset_v2" | "step_v2"))
        {
            serve_v2(path, &line, &mut session, &mut output)?;
        } else {
            match serde_json::from_slice(&line) {
                Ok(Request::Reset { seed }) => {
                    let result = Scenario::load_with_seed(path, seed).map(|loaded| {
                        let state = turn_contract::observe(&loaded.simulation, loaded.turn_limit);
                        session = Some(Session::V1(loaded));
                        state
                    });
                    write_response(&mut output, result)?;
                }
                Ok(Request::Step { request }) => {
                    let result = match &mut session {
                        Some(Session::V1(scenario)) => turn_contract::step(
                            &mut scenario.simulation,
                            scenario.turn_limit,
                            request,
                        )
                        .map_err(|error| error.to_string()),
                        Some(Session::V2(_)) => {
                            Err("reset is required before step in a v2 session".to_owned())
                        }
                        None => Err("reset is required before step".to_owned()),
                    };
                    write_response(&mut output, result)?;
                }
                Err(error) => write_response(&mut output, Err::<(), _>(error))?,
            }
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
    fn v2_validates_requests_and_keeps_the_session_until_a_successful_reset() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
        let v2_step = r#"{"op":"step_v2","request":{"version":2,"turn":0,"nation_decisions":[],"settlement_decisions":[]}}"#;
        let v1_step = r#"{"op":"step","request":{"version":1,"turn":0}}"#;
        let requests = [
            v2_step,
            r#"{"op":"reset"}"#,
            v2_step,
            r#"{"op":"reset_v2"}"#,
            v1_step,
            r#"{"op":"reset_v2","seed":"bad-reset"}"#,
            r#"{"op":"step_v2","request":{"version":2,"turn":0,"nation_decisions":[{"nation_id":0,"actions":[{"type":"unknown"}]}],"settlement_decisions":[]}}"#,
            r#"{"op":"step_v2","request":{"version":2,"turn":0,"nation_decisions":[]}}"#,
            v2_step,
            r#"{"op":"reset"}"#,
            v1_step,
        ].join("\n");

        let mut output = Vec::new();
        serve(&path, requests.as_bytes(), &mut output).unwrap();
        let replies: Vec<Value> = String::from_utf8(output)
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        assert_eq!(replies.len(), 11);
        assert_eq!(replies[0]["error"]["code"], "wrong_session");
        assert!(replies[0]["error"]["turn"].is_null());
        assert_eq!(replies[1]["result"]["version"], 1);
        assert_eq!(replies[2]["error"]["code"], "wrong_session");
        assert_eq!(replies[2]["error"]["turn"], 0);
        assert_eq!(replies[3]["result"]["version"], 2);
        assert!(replies[4]["error"].is_string());
        for reply in &replies[5..8] {
            assert_eq!(reply["error"]["code"], "invalid_request");
            assert_eq!(reply["error"]["turn"], 0);
        }
        assert_eq!(replies[8]["result"]["state"]["turn"], 1);
        assert_eq!(
            replies[8]["result"]["nation_decisions"],
            serde_json::json!([])
        );
        assert_eq!(
            replies[8]["result"]["settlement_decisions"],
            serde_json::json!([])
        );
        assert_eq!(replies[9], replies[1]);
        assert_eq!(replies[10]["result"]["state"]["turn"], 1);
        assert_eq!(replies[10]["result"]["decisions"], serde_json::json!([]));
    }

    #[test]
    fn example_exchanges_match_the_bridge() {
        let cases = [
            (
                "reference-trade.toml",
                include_str!("../../../ml_brain/tests/fixtures/brains/v1.json"),
            ),
            (
                "ml-brains-smoke.toml",
                include_str!("../../../ml_brain/tests/fixtures/brains/v2.json"),
            ),
        ];
        for (scenario, source) in cases {
            let path = Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../scenarios")
                .join(scenario);
            let exchanges: Vec<Value> = serde_json::from_str(source).unwrap();
            let requests = exchanges
                .iter()
                .map(|exchange| exchange["request"].to_string())
                .collect::<Vec<_>>()
                .join("\n");
            let mut output = Vec::new();
            serve(&path, requests.as_bytes(), &mut output).unwrap();
            let replies = String::from_utf8(output).unwrap();
            assert_eq!(replies.lines().count(), exchanges.len());
            for (line, exchange) in replies.lines().zip(exchanges) {
                let response = serde_json::from_str::<Value>(line).unwrap();
                // serde reports parser columns against the exact wire formatting.
                if response["ok"] == true {
                    assert_eq!(response, exchange["response"], "{scenario}");
                } else {
                    assert_eq!(
                        response["error"]["code"],
                        exchange["response"]["error"]["code"]
                    );
                    assert_eq!(
                        response["error"]["turn"],
                        exchange["response"]["error"]["turn"]
                    );
                }
            }
        }
    }

    #[test]
    fn reset_can_override_the_configured_seed() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
        assert_eq!(Scenario::load(&path).unwrap().seed, 2026);
        assert_eq!(Scenario::load_with_seed(path, Some(42)).unwrap().seed, 42);
    }
}
