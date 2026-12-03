"""Drive one Rust episode over a persistent JSON Lines subprocess."""

import json
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any


Observation = dict[str, Any]
Action = Mapping[str, Any]
Outcome = dict[str, Any]

_TURN_CONTRACT_VERSION = 1
_LOCAL_FEATURES = (
    "population",
    "gold",
    "happiness",
    "happiness_available",
    "warehouse_capacity",
    "warehouse_stored",
    "workers_available",
    "workers_requested",
    "workers_employed",
    "building_count",
    "project_count",
    "caravans_in_transit",
    "caravans_returning",
    "known_market_count",
    "freshest_market_age",
    "last_turn_satisfaction",
    "last_turn_available",
)


class BridgeError(RuntimeError):
    """Rust rejected a message, or the subprocess could not reply."""


@dataclass(frozen=True)
class TurnResult:
    observations: dict[int, Observation]
    outcomes: dict[int, list[Outcome]]
    episode_ended: bool
    turn: int
    attempted_actions: int
    rejected_actions: int
    request_bytes: int
    response_bytes: int

    @property
    def rejection_rate(self) -> float:
        return self.rejected_actions / self.attempted_actions if self.attempted_actions else 0.0


class SettlementEnvironment:
    """One local observation per agent and one Rust turn per joint action batch.

    The calling policy runner owns the batch and supplies each policy only its
    own observation. Action dictionaries use the versioned Rust contract.
    """

    def __init__(self, binary_path: str | Path, scenario_path: str | Path):
        self._process = subprocess.Popen(
            [str(Path(binary_path).resolve()), str(Path(scenario_path).resolve())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        self._turn: int | None = None
        self._material_ids: tuple[str, ...] = ()
        self.agent_ids: tuple[int, ...] = ()
        self.action_types: tuple[str, ...] = ()
        self.feature_names: tuple[str, ...] = ()
        self.episode_ended = False
        self.attempted_actions = 0
        self.rejected_actions = 0

    def __enter__(self) -> "SettlementEnvironment":
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the command stream and reap the Rust process."""
        try:
            self._process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        finally:
            self._process.stdout.close()

    def reset(self, seed: int | None = None) -> dict[int, Observation]:
        if seed is not None and (type(seed) is not int or not 0 <= seed < 2**64):
            raise ValueError("seed must be an unsigned 64-bit integer")
        command = {"op": "reset"}
        if seed is not None:
            command["seed"] = seed
        state, _, _ = self._exchange(command)
        if state["version"] != _TURN_CONTRACT_VERSION:
            raise BridgeError(f"unsupported turn contract version {state['version']}")
        observations = self._observations(state)
        self._turn = state["turn"]
        self.episode_ended = state["episode_ended"]
        self.agent_ids = tuple(observations)
        self.action_types = tuple(state["action_types"])
        self._material_ids = tuple(sorted({
            material
            for observation in observations.values()
            for material in observation["inventory"]["storage_order"]
        }))
        self.feature_names = _LOCAL_FEATURES + tuple(
            f"{field}.{material}"
            for field in ("stored", "pending", "needs_per_turn")
            for material in self._material_ids
        )
        self.attempted_actions = 0
        self.rejected_actions = 0
        return observations

    def step(self, actions: Mapping[int, Sequence[Action]]) -> TurnResult:
        if self._turn is None:
            raise RuntimeError("reset must be called before step")
        if self.episode_ended:
            raise RuntimeError("episode has ended; reset before stepping again")

        for agent_id in actions:
            if type(agent_id) is not int or not 0 <= agent_id < 2**32:
                raise ValueError("settlement IDs must be unsigned 32-bit integers")
        decisions = [
            {"settlement_id": agent_id, "actions": [dict(action) for action in actions[agent_id]]}
            for agent_id in sorted(actions)
        ]
        reply, request_bytes, response_bytes = self._exchange({
            "op": "step",
            "request": {
                "version": _TURN_CONTRACT_VERSION,
                "turn": self._turn,
                "decisions": decisions,
            },
        })
        state = reply["state"]
        outcomes = {decision["settlement_id"]: decision["results"] for decision in reply["decisions"]}
        attempted = sum(len(results) for results in outcomes.values())
        rejected = sum(
            result["outcome"]["status"] == "rejected"
            for results in outcomes.values()
            for result in results
        )
        self._turn = state["turn"]
        self.episode_ended = state["episode_ended"]
        self.attempted_actions += attempted
        self.rejected_actions += rejected
        return TurnResult(
            self._observations(state), outcomes, self.episode_ended, self._turn,
            attempted, rejected, request_bytes, response_bytes,
        )

    def encode_observation(self, observation: Observation) -> tuple[float, ...]:
        """Return a fixed-order vector of local scalar and per-material features."""
        if self._turn is None:
            raise RuntimeError("reset must be called before encoding observations")
        inventory = observation["inventory"]
        workforce = observation["workforce"]
        trade = observation["trade"]
        happiness = observation.get("happiness")
        last_turn = observation["last_turn"]
        market_age = min(
            (observation["turn"] - market["observed_turn"] for market in trade["known_markets"]),
            default=0,
        )
        features = [
            observation["population"], observation["gold"], happiness or 0, happiness is not None,
            inventory["capacity"], inventory["stored_total"],
            workforce["available"], workforce["requested"], workforce["employed"],
            len(observation["buildings"]), len(observation["projects"]),
            trade["caravans_in_transit"], trade["caravans_returning"], len(trade["known_markets"]),
            market_age, last_turn["satisfaction_percent"] if last_turn else 0, last_turn is not None,
        ]
        for amounts in (inventory["stored"], inventory["pending"], observation["needs_per_turn"]):
            features.extend(amounts.get(material, 0) for material in self._material_ids)
        return tuple(map(float, features))

    @staticmethod
    def _observations(state: dict[str, Any]) -> dict[int, Observation]:
        return dict(sorted((int(key), value) for key, value in state["observations"].items()))

    def _exchange(self, command: dict[str, Any]) -> tuple[dict[str, Any], int, int]:
        if self._process.stdin.closed:
            raise BridgeError("settlement bridge is closed")
        request = json.dumps(command, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
        try:
            self._process.stdin.write(request)
            self._process.stdin.flush()
            line = self._process.stdout.readline()
        except OSError as error:
            raise BridgeError("could not exchange a message with the Rust bridge") from error
        if not line:
            raise BridgeError("Rust bridge closed its output before replying")
        try:
            reply = json.loads(line)
        except ValueError as error:
            raise BridgeError("Rust bridge returned invalid JSON") from error
        if not reply["ok"]:
            raise BridgeError(reply["error"])
        return reply["result"], len(request), len(line)
