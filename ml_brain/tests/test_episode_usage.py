"""Verify offline Jev accounting, including mixed assignments and partial usage."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.scripts.episode_usage import summarize


class EpisodeUsageTest(unittest.TestCase):
    def episode(self, name, *, partial=False, missing=False):
        directory = Path(self.enterContext(TemporaryDirectory())) / name
        directory.mkdir()
        call = dict(input_tokens=7, output_tokens=3, cached_tokens=2,
                    context_bytes=12, request_bytes=45, questions=2)
        provider = dict(model="private-sentinel", api_calls=1, calls=[call], catalog_hit=True)
        if partial:
            provider["api_calls"] += 1
            provider["calls"].append(dict(call, input_tokens=None, output_tokens=0, cached_tokens=None))
        bindings = [
            dict(role="nation", entity_id=1, agent_key="reference"),
            dict(role="settlement", entity_id=1, agent_key="remote"),
            dict(role="settlement", entity_id=2, agent_key="other"),
        ]
        choices = [dict(b, status="submitted", provider=provider) for b in bindings]
        if missing:
            choices[1].pop("provider")
            choices[1]["status"] = "timeout"
        applied = {"outcome": {"status": "applied"}}
        rejected = {"outcome": {"status": "rejected"}}
        events = [
            dict(kind="reset", turn=0),
            dict(kind="intent", turn=0, bindings=bindings, choices=choices),
            dict(kind="result", turn=1, result={
                "nation_decisions": [dict(nation_id=1, results=[applied])],
                "settlement_decisions": [
                    dict(settlement_id=1, results=[] if missing else [applied, rejected, applied]),
                    dict(settlement_id=2, results=[rejected]),
                ],
            }),
        ]
        payload = "".join(json.dumps(event) + "\n" for event in events).encode()
        (directory / "turns.jsonl").write_bytes(payload)
        (directory / "manifest.json").write_text(json.dumps({
            "status": "complete", "checksums": {"turns.jsonl": sha256(payload).hexdigest()}, "horizon": 1,
            "backends": {"a": {"provider": "typesafe"}, "b": {"provider": "other"}},
            "execution": {"agents": {
                "reference": {"kind": "reference_nation"},
                "remote": {"kind": "model", "backend": "a"},
                "other": {"kind": "model", "backend": "b"},
            }},
        }), encoding="utf-8")
        return directory

    def test_pool_only_typesafe_by_role_and_id(self):
        result = summarize([self.episode("a"), self.episode("b")])
        self.assertEqual((result["decisions"], result["requests"], result["questions"]), (2, 2, 4))
        self.assertEqual((result["applied"], result["rejected"], result["catalog_hits"]), (4, 2, 2))
        self.assertEqual((result["tokens_per_decision"], result["tokens_per_applied_action"]), (10, 5))
        self.assertEqual(result["by_role"]["settlement"]["commands"], 6)
        self.assertEqual(result["by_role"]["settlement"]["requests_per_command"], 1 / 3)
        self.assertEqual(result["by_role"]["nation"]["decisions"], 0)
        self.assertIsNone(result["by_role"]["nation"]["requests_per_command"])
        self.assertEqual(result["confirmed_cached_tokens"], 4)
        self.assertNotIn("private-sentinel", json.dumps(result))

    def test_unknown_usage_retains_confirmed_counts_but_no_ratios(self):
        result = summarize([self.episode("a", partial=True), self.episode("b", missing=True)])
        self.assertEqual((result["timeouts"], result["unreported_decisions"]), (1, 1))
        self.assertEqual((result["unknown_input_calls"], result["unknown_output_calls"]), (1, 0))
        self.assertEqual((result["confirmed_input_tokens"], result["confirmed_output_tokens"]), (7, 3))
        self.assertIsNone(result["tokens_per_decision"])
        self.assertIsNone(result["tokens_per_applied_action"])

    def test_modified_turns_rejected(self):
        directory = self.episode("tampered")
        (directory / "turns.jsonl").write_bytes(b"")
        with self.assertRaises(ValueError):
            summarize([directory])
