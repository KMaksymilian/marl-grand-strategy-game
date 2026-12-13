"""Verify offline Jev accounting, including mixed assignments and partial usage."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ml_brain.scripts.episode_usage import main, summarize


class EpisodeUsageTest(unittest.TestCase):
    def episode(self, name, *, partial=False, missing=False, status="submitted"):
        directory = Path(self.enterContext(TemporaryDirectory())) / name
        directory.mkdir()
        call = dict(input_tokens=7, output_tokens=3, cached_tokens=2,
                    context_bytes=12, request_bytes=45, questions=2, transport_s=0.25)
        if status == "backend_error":
            call.update(input_tokens=None, output_tokens=0, cached_tokens=None, transport_s=None)
        provider = dict(model="private-sentinel", api_calls=1, calls=[call], catalog_hit=True, elapsed_s=0.5)
        if partial:
            provider["api_calls"] += 1
            provider["calls"].append(dict(call, input_tokens=None, output_tokens=0, cached_tokens=None))
        bindings = [
            dict(role="nation", entity_id=1, agent_key="reference"),
            dict(role="settlement", entity_id=1, agent_key="remote"),
            dict(role="settlement", entity_id=2, agent_key="other"),
        ]
        choices = [dict(b, status=status, provider=provider) for b in bindings]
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
                    dict(settlement_id=1, results=[] if missing or status != "submitted" else [applied, rejected, applied]),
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
        self.assertEqual((result["decision_seconds"], result["transport_seconds"]), (1, 0.5))
        self.assertIsNone(result["estimated_usd"])
        self.assertNotIn("private-sentinel", json.dumps(result))

    def test_unknown_usage_retains_confirmed_counts_but_no_ratios(self):
        result = summarize([self.episode("a", partial=True), self.episode("b", missing=True)])
        self.assertEqual((result["timeouts"], result["unreported_decisions"]), (1, 1))
        self.assertEqual((result["unknown_input_calls"], result["unknown_output_calls"]), (1, 0))
        self.assertEqual((result["confirmed_input_tokens"], result["confirmed_output_tokens"]), (7, 3))
        self.assertIsNone(result["tokens_per_decision"])
        self.assertIsNone(result["tokens_per_applied_action"])

    def test_rates_use_reported_tokens_only(self):
        output = StringIO()
        with redirect_stdout(output):
            main([str(self.episode("a")), "--input-rate", "2", "--output-rate", "5"])
        report = json.loads(output.getvalue())
        self.assertTrue(report["usage_complete"])
        self.assertAlmostEqual(report["estimated_usd"], (7 * 2 + 3 * 5) / 1e6)
        self.assertIsNone(report["billed_usd"])
        self.assertNotIn("private-sentinel", output.getvalue())
        partial = summarize([self.episode("b", partial=True)], input_rate=2, output_rate=5)
        self.assertFalse(partial["usage_complete"])
        self.assertIsNone(partial["estimated_usd"])

    def test_error_with_unknown_input_and_confirmed_zero_output(self):
        result = summarize([self.episode("a", status="backend_error")], input_rate=0, output_rate=0)
        self.assertEqual((result["errors"], result["backend_errors"], result["invalid_outputs"]), (1, 1, 0))
        self.assertEqual(result["confirmed_output_tokens"], 0)
        for field in ("confirmed_input_tokens", "confirmed_cached_tokens", "transport_seconds", "estimated_usd"):
            self.assertIsNone(result[field], field)

    def test_rates_require_a_finite_nonnegative_pair(self):
        for rates in ((None, 1), (1, None), (float("nan"), 2), (1, float("inf")), (-1, 2)):
            with self.subTest(rates=rates), self.assertRaises(ValueError):
                summarize([], input_rate=rates[0], output_rate=rates[1])

    def test_modified_turns_rejected(self):
        directory = self.episode("tampered")
        (directory / "turns.jsonl").write_bytes(b"")
        with self.assertRaises(ValueError):
            summarize([directory])
