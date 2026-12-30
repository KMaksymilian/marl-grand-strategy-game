"""Verify the Jev transport and shared V3 packet resolution offline."""

from functools import partial
import json
import os
import unittest
from math import copysign
from threading import Event
from unittest.mock import patch

from ml_brain import NationModelAgent, SettlementModelAgent
from ml_brain.backends.jev import DEFAULT_JEV_MODEL, JevBackend
from ml_brain.policies.agents import BackendError
from ml_brain.encoding.language_models.codec import DecisionCodec
from ml_brain.tests.helpers.jev import NATION, SETTLEMENT, STAFFING, make_context, response


_KEY = "typesafe-test-key-sentinel"
_response = partial(response, model=DEFAULT_JEV_MODEL, usage={"input_tokens": 17, "output_tokens": 5})


class JevBackendTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"TYPESAFE_API_KEY": _KEY})
        env.start()
        self.addCleanup(env.stop)

    def _backend(self, chooser):
        requests = []

        def transport(body, key, deadline):
            request = json.loads(body)
            requests.append((request, key, deadline))
            return _response(chooser(request))

        backend = JevBackend(transport=transport, strategy="sequential", compact=False)
        self.addCleanup(backend.close)
        return backend, requests

    def test_choice_wire_model_and_stop(self):
        scripted = iter(("clear_market_offers", "stop"))
        backend, requests = self._backend(lambda _: next(scripted))
        agent = SettlementModelAgent(backend)
        replies = []
        ctx = make_context("settlement", {"clear_market_offers": [[]]}, limit=3)

        self.assertEqual(agent.decide(SETTLEMENT, ctx, on_reply=replies.append), {
            "kind": "actions", "actions": [{"type": "clear_market_offers"}],
        })
        self.assertEqual(backend.identity().revision, DEFAULT_JEV_MODEL)
        request, key, deadline = requests[0]
        self.assertEqual(request["model"], DEFAULT_JEV_MODEL)
        self.assertEqual(key, _KEY)
        self.assertNotIn(_KEY, json.dumps(request))
        self.assertEqual(deadline, ctx.deadline)
        state = json.loads(request["state"])
        self.assertEqual(state["opening_observation"], SETTLEMENT)
        question = request["questions"]["decision"]
        self.assertEqual(question["type"], "choice")
        self.assertEqual(set(question["criteria"]), {"stop", "clear_market_offers"})
        self.assertEqual(json.loads(requests[1][0]["state"])["ordered_commands"], [{"type": "clear_market_offers"}])
        self.assertEqual([(reply.status, reply.api_calls) for reply in replies], [
            ("pending", 1), ("pending", 1), ("pending", 2), ("pending", 2), ("ok", 2),
        ])
        reply = replies[-1]
        self.assertEqual((reply.status, reply.model, reply.api_calls), ("ok", DEFAULT_JEV_MODEL, 2))
        self.assertEqual((reply.input_tokens, reply.output_tokens), (34, 10))
        self.assertGreater(reply.elapsed_s, 0)

        backend, _ = self._backend(lambda _: "stop")
        self.assertEqual(SettlementModelAgent(backend).decide(SETTLEMENT, ctx), {"kind": "abstain"})

    def test_invalid_choice_id_preserves_usage_and_discards_partial_packet(self):
        scripted = iter(("clear_market_offers", _KEY))
        backend, _ = self._backend(lambda _: next(scripted))
        agent = SettlementModelAgent(backend)
        replies = []
        ctx = make_context("settlement", {"clear_market_offers": [[]]}, limit=3)

        with self.assertRaisesRegex(BackendError, "^invalid TypeSafe Choice response$"):
            agent.decide(SETTLEMENT, ctx, on_reply=replies.append)
        reply = replies[-1]
        self.assertEqual((reply.status, reply.api_calls, reply.input_tokens, reply.output_tokens), ("error", 2, 34, 10))
        self.assertNotIn(_KEY, repr(reply))

    def test_dependent_choice_uses_only_eligible_values_and_needed_observation(self):
        scripted = iter(("set_building_workers", "value_1", "value_2"))
        backend, requests = self._backend(lambda _: next(scripted))
        ctx = make_context("settlement", STAFFING)
        result = SettlementModelAgent(backend).decide(SETTLEMENT, ctx)

        expected = DecisionCodec().decode_candidates(json.dumps({
            "kind": "selections",
            "selections": [{"type": "set_building_workers", "building_id": 9, "workers": 2}],
        }), SETTLEMENT, ctx)
        self.assertEqual(result, expected)
        state = json.loads(requests[-1][0]["state"])
        self.assertEqual(state["selected_parameters"], [["type", "set_building_workers"], ["building_id", 9]])
        self.assertEqual(set(state["opening_observation"]), {"buildings", "workforce"})
        self.assertEqual(requests[-1][0]["questions"]["decision"]["criteria"], {
            "value_0": "0", "value_1": "1", "value_2": "2",
        })

    def test_wide_disjoint_domain_stays_bounded_and_can_select_the_final_value(self):
        actions = {"set_tax_rate": [
            [{"name": "rate_bits", "min": 0, "max": 1065353216}],
            [{"name": "rate_bits", "values": [2147483648]}],
        ]}

        def chooser(request):
            criteria = request["questions"]["decision"]["criteria"]
            return "set_tax_rate" if "set_tax_rate" in criteria else next(reversed(criteria))

        backend, requests = self._backend(chooser)
        ctx = make_context("nation", actions)
        result = NationModelAgent(backend).decide(NATION, ctx)

        self.assertEqual(result["actions"][0]["rate"], 0)
        self.assertEqual(copysign(1, result["actions"][0]["rate"]), -1)
        self.assertGreater(len(requests), 2)
        self.assertLessEqual(len(requests), 10)
        for request, _, deadline in requests:
            self.assertLessEqual(len(request["questions"]["decision"]["criteria"]), 16)
            self.assertLess(len(json.dumps(request)), 4096)
            self.assertEqual(deadline, ctx.deadline)

    def test_timeout_applies_to_the_entire_decision(self):
        release = Event()
        finished = Event()
        self.addCleanup(release.set)
        requests = []

        def transport(body, key, deadline):
            requests.append(deadline)
            if len(requests) == 1:
                return _response("set_building_workers")
            release.wait(5)
            finished.set()
            return _response("value_0")

        backend = JevBackend(transport=transport, strategy="sequential", compact=False)
        self.addCleanup(backend.close)
        ctx = make_context("settlement", STAFFING, timeout=0.25)
        replies = []

        with self.assertRaises(TimeoutError):
            SettlementModelAgent(backend).decide(SETTLEMENT, ctx, on_reply=replies.append)
        pending = replies[-2]
        self.assertEqual((pending.status, pending.api_calls, pending.model), ("pending", 2, DEFAULT_JEV_MODEL))
        self.assertEqual(pending.input_tokens, 17)
        self.assertEqual(pending.output_tokens, 5)
        self.assertFalse(finished.is_set())
        reply = replies[-1]
        self.assertEqual(requests, [ctx.deadline, ctx.deadline])
        self.assertEqual((reply.status, reply.api_calls), ("timeout", 2))
        self.assertEqual(reply.input_tokens, 17)
        self.assertEqual(reply.output_tokens, 5)
        self.assertIsNone(reply.calls[-1].input_tokens)


if __name__ == "__main__":
    unittest.main()
