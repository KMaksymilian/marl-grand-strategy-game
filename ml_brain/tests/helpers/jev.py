"""Offline Jev request fixtures and Choice responses."""

import json
from pathlib import Path
from time import monotonic

from ml_brain import DecisionContext


ROOT = Path(__file__).resolve().parents[3]
TEST_KEY = "local-jev-transport-test-key"
NATION = {"turn": 7, "nation_id": 1, "treasury": 0}
SETTLEMENT = {
    "turn": 7, "settlement_id": 1, "building_types": [], "territory": [], "next_project_id": 2, "projects": [],
    "buildings": [{"building_id": 4, "building_type": "Farm", "max_workers": 1},
                  {"building_id": 9, "building_type": "Farm", "max_workers": 2}],
    "inventory": {"Wood": 3},
    "workforce": {"available": 3},
}
STAFFING = {
    "set_building_workers": [
        [{"name": "building_id", "values": [4]}, {"name": "workers", "min": 0, "max": 1}],
        [{"name": "building_id", "values": [9]}, {"name": "workers", "min": 0, "max": 2}],
    ],
}


def make_context(role, actions, *, limit=1, timeout=2):
    candidates = {"subsidize": None} if role == "nation" else {"construct": [], "construction_limits": {}}
    return DecisionContext(
        7, 1, role, tuple(actions), 3, monotonic() + timeout, command_limit=limit,
        candidates={**candidates, "actions": actions}, decision_contract_version=3,
    )


def response(choices, **fields):
    """Allow explicit model, usage and deliberately malformed values."""
    if isinstance(choices, str):
        choices = {"decision": choices}
    answers = {name: {"type": "choice", "choice": value} for name, value in choices.items()}
    return json.dumps({"answers": answers, **fields}).encode()


def scripted_transport(commands, *, calls=None, **fields):
    """Consume one command per decision and choose the first option for parameters."""
    remaining = iter(commands)

    def respond(body, key, deadline):
        request = json.loads(body)
        if calls is not None:
            calls.append(request)
        choices = {}
        for name, question in request["questions"].items():
            options = question["criteria"]
            choices[name] = next(remaining) if "stop" in options else next(iter(options))
        return response(choices, **fields)

    return respond
