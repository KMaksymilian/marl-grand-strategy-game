//! Persistent JSON Lines transport for simulation policy runners.
use serde::{Deserialize, Serialize};
use simulation_core::application::scenario::Scenario;
use simulation_core::application::turn_contract::{
    self, DecisionContractConfig, TurnError, TurnErrorCode, TurnRequest,
};
use std::io::{self, BufRead, Write};
use std::path::Path;

#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Request {
    Reset {
        #[serde(default)]
        economic_context: bool,
        seed: Option<u64>,
        decision_contract: Option<DecisionContractConfig>,
    },
    Forecast {
        turn: u64,
        settlement_id: simulation_core::ids::SettlementId,
        #[serde(default)]
        actions: Vec<simulation_core::application::simulation::SettlementAction>,
        #[serde(default)]
        variants: Vec<simulation_core::application::simulation::SettlementAction>,
    },
    Step {
        request: TurnRequest,
    },
}

struct Session {
    scenario: Scenario,
    decision_contract: Option<DecisionContractConfig>,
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

fn handle_request(
    path: &Path,
    line: &[u8],
    session: &mut Option<Session>,
    output: &mut impl Write,
) -> io::Result<()> {
    let turn = session
        .as_ref()
        .map(|session| session.scenario.simulation.current_turn());
    match serde_json::from_slice(line) {
        Ok(Request::Reset {
            economic_context,
            seed,
            decision_contract,
        }) => {
            let result = Scenario::load_without_opening_decisions(path, seed)
                .map(|mut loaded| {
                    loaded.simulation.set_economic_context(economic_context);
                    let state = turn_contract::observe_with_contract(
                        &loaded.simulation,
                        loaded.turn_limit,
                        decision_contract,
                    );
                    *session = Some(Session {
                        scenario: loaded,
                        decision_contract,
                    });
                    state
                })
                .map_err(|error| {
                    TurnError::new(TurnErrorCode::InvalidRequest, error.to_string(), turn)
                });
            write_envelope(output, result)
        }
        Ok(Request::Forecast {
            turn: expected,
            settlement_id,
            actions,
            variants,
        }) => {
            let result = match session {
                None => Err(TurnError::new(
                    TurnErrorCode::WrongSession,
                    "reset is required before forecast",
                    turn,
                )),
                Some(_) if turn != Some(expected) => Err(TurnError::new(
                    TurnErrorCode::StaleTurn,
                    "stale forecast",
                    turn,
                )),
                Some(session) => simulation_core::application::queries::forecast::forecast(
                    session.scenario.simulation.world(),
                    settlement_id,
                    &actions,
                    &variants,
                )
                .map_err(|_| {
                    TurnError::new(TurnErrorCode::InvalidRequest, "unknown settlement", turn)
                }),
            };
            write_envelope(output, result)
        }
        Ok(Request::Step { request }) => {
            let result = match session {
                Some(session) => turn_contract::step_with_contract(
                    &mut session.scenario.simulation,
                    session.scenario.turn_limit,
                    request,
                    session.decision_contract,
                ),
                None => Err(TurnError::new(
                    TurnErrorCode::WrongSession,
                    "reset is required before step",
                    turn,
                )),
            };
            write_envelope(output, result)
        }
        Err(error) => write_envelope(
            output,
            Err::<(), _>(TurnError::new(
                TurnErrorCode::InvalidRequest,
                error.to_string(),
                turn,
            )),
        ),
    }
}

fn serve(path: &Path, mut input: impl BufRead, mut output: impl Write) -> io::Result<()> {
    let mut session = None;
    let mut line = Vec::new();
    while input.read_until(b'\n', &mut line)? != 0 {
        handle_request(path, &line, &mut session, &mut output)?;
        line.clear();
    }
    Ok(())
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = std::env::args_os().skip(1);
    let path = args.next().ok_or("usage: simulation_bridge SCENARIO")?;
    if args.next().is_some() {
        return Err("usage: simulation_bridge SCENARIO".into());
    }
    serve(Path::new(&path), io::stdin().lock(), io::stdout().lock())?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{Value, json};

    fn exchange(scenario: &str, requests: impl IntoIterator<Item = impl AsRef<str>>) -> Vec<Value> {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../scenarios")
            .join(scenario);
        let requests = requests
            .into_iter()
            .map(|request| request.as_ref().to_owned())
            .collect::<Vec<_>>()
            .join("\n");
        let mut output = Vec::new();
        serve(&path, requests.as_bytes(), &mut output).unwrap();
        String::from_utf8(output)
            .unwrap()
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect()
    }

    #[test]
    fn protocol_errors_preserve_the_turn_and_reset_replaces_the_episode() {
        let step =
            r#"{"op":"step","request":{"turn":0,"nation_decisions":[],"settlement_decisions":[]}}"#;
        let reset = r#"{"op":"reset","seed":42}"#;
        let replies = exchange(
            "reference-trade.toml",
            [
                step,
                reset,
                "{",
                r#"{"op":"reset","seed":"bad-reset"}"#,
                r#"{"op":"step","request":{"turn":0,"nation_decisions":[]}}"#,
                r#"{"op":"step","request":{"version":2,"turn":0,"nation_decisions":[],"settlement_decisions":[]}}"#,
                r#"{"op":"step","request":{"turn":0,"nation_decisions":[{"nation_id":0,"actions":[{"type":"unknown"}]}],"settlement_decisions":[]}}"#,
                r#"{"op":"step","request":{"turn":1,"nation_decisions":[],"settlement_decisions":[]}}"#,
                step,
                reset,
            ],
        );

        assert_eq!(replies.len(), 10);
        assert_eq!(replies[0]["error"]["code"], "wrong_session");
        assert!(replies[0]["error"]["turn"].is_null());
        assert_eq!(replies[1]["result"]["turn"], 0);
        assert!(replies[1]["result"].get("version").is_none());
        for reply in &replies[2..7] {
            assert_eq!(reply["error"]["code"], "invalid_request");
            assert_eq!(reply["error"]["turn"], 0);
        }
        assert_eq!(replies[7]["error"]["code"], "stale_turn");
        assert_eq!(replies[7]["error"]["turn"], 0);
        assert_eq!(replies[8]["result"]["state"]["turn"], 1);
        assert_eq!(replies[8]["result"]["nation_decisions"], json!([]));
        assert_eq!(replies[8]["result"]["settlement_decisions"], json!([]));
        assert_eq!(replies[1], replies[9]);
    }

    #[test]
    fn forecast_is_opt_in_atomic_and_turn_scoped() {
        let replies = exchange(
            "ml-brains-smoke.toml",
            [
                r#"{"op":"reset","seed":42,"economic_context":true}"#,
                r#"{"op":"forecast","turn":0,"settlement_id":0,"variants":[{"type":"demolish","building_id":999}]}"#,
                r#"{"op":"forecast","turn":1,"settlement_id":0}"#,
                r#"{"op":"forecast","turn":0,"settlement_id":0}"#,
                r#"{"op":"reset","seed":42}"#,
            ],
        );
        let original = &replies[0]["result"]["settlement_observations"]["0"]["economic_forecast"];
        assert_eq!(original["version"], 1);
        assert_eq!(&replies[1]["result"]["economic_forecast"], original);
        assert_eq!(replies[1]["result"]["variants"], json!([null]));
        assert_eq!(replies[2]["error"]["code"], "stale_turn");
        assert_eq!(&replies[3]["result"]["economic_forecast"], original);
        assert!(
            replies[4]["result"]["settlement_observations"]["0"]
                .get("economic_forecast")
                .is_none()
        );
    }

    #[test]
    fn example_exchanges_match_the_bridge() {
        let exchanges: Vec<Value> = serde_json::from_str(include_str!(
            "../../../ml_brain/tests/fixtures/brains/turn_contract.json"
        ))
        .unwrap();
        let replies = exchange(
            "ml-brains-smoke.toml",
            exchanges
                .iter()
                .map(|exchange| exchange["request"].to_string()),
        );
        assert_eq!(replies.len(), exchanges.len());
        for (response, exchange) in replies.into_iter().zip(exchanges) {
            // serde reports parser columns against the exact wire formatting.
            if response["ok"] == true {
                assert_eq!(response, exchange["response"]);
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

    #[test]
    fn configured_limit_rejects_both_roles_before_running_a_turn() {
        let reset = json!({"op":"reset","decision_contract":{"version":1,"command_limit":1}});
        let configured_five =
            json!({"op":"reset","decision_contract":{"version":1,"command_limit":5}});
        let reset_with_default = json!({"op":"reset","decision_contract":{"version":1}});
        let reset_unsupported = json!({"op":"reset","decision_contract":{"version":u32::MAX}});
        let nation = |count| {
            json!({
                "op": "step",
                "request": {
                    "turn": 0,
                    "nation_decisions": [{
                        "nation_id": 0, "actions": vec![json!({"type": "subsidize", "settlement_id": 0, "gold": 1}); count]
                    }],
                    "settlement_decisions": []
                }
            })
        };
        let settlement = |count| {
            let actions: Vec<_> = (0..count)
                .map(|site| {
                    json!({
                        "type": "construct", "building_type": "bakery",
                        "position": {"x": site % 3, "y": site / 3}
                    })
                })
                .collect();
            json!({
                "op": "step",
                "request": {
                    "turn": 0,
                    "nation_decisions": [{"nation_id": 0, "actions": [{"type": "subsidize", "settlement_id": 0, "gold": 1}]}],
                    "settlement_decisions": [{
                        "settlement_id": 0, "actions": actions
                    }]
                }
            })
        };
        let replies = exchange(
            "ml-brains-smoke.toml",
            [
                reset.clone(),
                nation(2),
                settlement(2),
                reset_unsupported,
                settlement(1),
                reset,
                settlement(1),
                reset_with_default,
                settlement(5),
                configured_five,
                settlement(5),
            ]
            .into_iter()
            .map(|request| request.to_string()),
        );
        assert_eq!(
            replies[0]["result"]["decision_contract"]["nations"]["0"]["subsidize"],
            json!({"settlement_ids": [0, 1], "gold_max": 3})
        );
        for reply in [&replies[1], &replies[2], &replies[8]] {
            assert_eq!(reply["error"]["code"], "invalid_batch");
            assert_eq!(reply["error"]["turn"], 0);
        }
        assert_eq!(replies[3]["error"]["code"], "invalid_request");
        assert_eq!(replies[4], replies[6]);
        assert_eq!(replies[4]["result"]["state"]["turn"], 1);
        assert_eq!(
            replies[7]["result"]["decision_contract"]["command_limit"],
            4
        );
        let wide = &replies[10]["result"];
        assert_eq!(wide["state"]["decision_contract"]["command_limit"], 5);
        let results = wide["settlement_decisions"][0]["results"]
            .as_array()
            .unwrap();
        assert_eq!(results.len(), 5);
        assert!(
            results
                .iter()
                .all(|result| result["outcome"]["status"] == "applied")
        );
    }

    #[test]
    fn reset_can_override_the_configured_seed() {
        let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../scenarios/reference-trade.toml");
        assert_eq!(
            Scenario::load_without_opening_decisions(&path, None)
                .unwrap()
                .seed,
            2026
        );
        assert_eq!(
            Scenario::load_without_opening_decisions(path, Some(42))
                .unwrap()
                .seed,
            42
        );
    }
}
