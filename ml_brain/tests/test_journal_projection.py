"""Protect result hashes and replay ordering when optimizing journal projection."""

from dataclasses import asdict
from hashlib import sha256
import unittest

from ml_brain.connection.contracts import (
    DecisionContract, NationDecisionResult, SettlementDecisionResult, TurnResponse, TurnState,
)
from ml_brain.connection.environment import _json_line, _load_json
from ml_brain.evaluation.journal import _result_payload


def response(contract):
    state = TurnState(
        1, 2, False,
        {i: {"nation_id": i, "tax_rate": -0.0} for i in (2, 10)},
        {i: {"settlement_id": i, "buildings": [{"name": "Młyn"}]} for i in (2, 10)},
        ("set_tax_rate",), ("construct",), contract,
    )
    return TurnResponse(
        state,
        (NationDecisionResult(10, ({"index": 0, "kind": "set_tax_rate", "outcome": {
            "status": "applied", "effect": {"rate": 0.125},
        }},)),),
        (SettlementDecisionResult(2, ({"index": 0, "kind": "construct", "outcome": {
            "status": "rejected", "error": {"code": "invalid_site"},
        }},)),),
        {"owner_changes": [], "extinct_nation_ids": []},
    )


class JournalProjectionTest(unittest.TestCase):
    def test_exact_canonical_bytes_with_and_without_contract(self):
        candidates = DecisionContract(
            3, 4, {i: {"subsidize": None} for i in (2, 10)},
            {i: {"construct": [], "construction_limits": {}} for i in (2, 10)},
        )
        for contract in (None, candidates):
            with self.subTest(contract=contract):
                result = response(contract)
                expected = _json_line(_load_json(_json_line(asdict(result))))
                actual = _result_payload(result)
                result.state.settlement_observations[10]["buildings"].clear()
                self.assertEqual(_json_line(actual), expected)
                self.assertEqual(sha256(_json_line(actual)[:-1]).digest(), sha256(expected[:-1]).digest())

    def test_invalid_floats_still_fail_before_writing(self):
        result = response(None)
        result.state.nation_observations[2]["tax_rate"] = float("nan")
        with self.assertRaises(ValueError):
            _result_payload(result)
