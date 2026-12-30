"""Verify bounded actor scheduling against one fixed opening state."""

from threading import Barrier, Event
import unittest

from ml_brain.backends.base import CallMetrics, ModelReply
from ml_brain.connection.orchestrator import EpisodeOrchestrator
from ml_brain.policies.agents import NationModelAgent, SettlementModelAgent
from ml_brain.policies.assignment import AssignmentPolicy
from ml_brain.tests.test_brains_orchestrator import ABSTAIN, Agent, StubEnvironment, actions, opening_state


class SharedBackend:
    def __init__(self, *, concurrent=False):
        self.concurrent_decisions = concurrent
        self.barrier = Barrier(3) if concurrent else None
        self.calls = []

    def decide_candidates(self, observation, context, *, on_reply):
        self.calls.append((context.role, context.entity_id, context.policy_seed))
        if self.barrier:
            self.barrier.wait(timeout=2)
        if context.role == "nation":
            return actions({"type": "set_tax_rate", "rate": 0.2})
        return actions({"type": "clear_market_offers"})

    def identity(self):
        raise AssertionError("unexpected identity lookup")

    def close(self):
        pass


def collect(backend, workers):
    return EpisodeOrchestrator(
        StubEnvironment(), AssignmentPolicy(defaults={"nation": "n", "settlement": "s"}),
        nation_agents={"n": NationModelAgent(backend)}, settlement_agents={"s": SettlementModelAgent(backend)},
        actor_workers=workers, policy_seed=31,
    ).run_episode().turns[0].intent


class SchedulerTests(unittest.TestCase):
    def test_explicit_concurrency_preserves_request_bytes_and_seeds(self):
        serial, parallel = SharedBackend(), SharedBackend(concurrent=True)
        expected, actual = collect(serial, 1), collect(parallel, 3)
        self.assertEqual([row.status for row in actual.choices], ["submitted"] * 3)
        self.assertEqual(actual.request_bytes, expected.request_bytes)
        self.assertEqual(actual.choices, expected.choices)
        self.assertCountEqual(serial.calls, parallel.calls)

    def test_shared_backend_is_serial_across_roles_by_default(self):
        serial, shared = SharedBackend(), SharedBackend()
        self.assertEqual(collect(serial, 1).request_bytes, collect(shared, 3).request_bytes)
        self.assertEqual(shared.calls, serial.calls)

    def test_worker_limit(self):
        for invalid in (False, 0, 65, 1.5):
            with self.assertRaises(ValueError):
                collect(SharedBackend(), invalid)

    def test_timed_out_workers_hold_slots_and_queue_time_consumes_budget(self):
        release = Event()
        self.addCleanup(release.set)
        nation, first, last = Agent(lambda *_: release.wait(5)), Agent(lambda *_: release.wait(5)), Agent(ABSTAIN)
        summary = EpisodeOrchestrator(
            StubEnvironment(opening_state(turn_limit=2)),
            AssignmentPolicy(defaults={"nation": "n"}, settlement={0: "a", 1: "b"}),
            nation_agents={"n": nation}, settlement_agents={"a": first, "b": last},
            actor_workers=2, actor_timeout_s=0.15,
        ).run_episode()
        self.assertEqual([len(x.calls) for x in (nation, first, last)], [1, 1, 0])
        self.assertGreater(summary.turns[0].intent.choices[-1].queue_s, 0.1)
        for turn in summary.turns:
            self.assertEqual([choice.status for choice in turn.intent.choices], ["timeout"] * 3)

    def test_timeout_keeps_confirmed_usage_and_unknown_call(self):
        calls = (
            CallMetrics("greedy", 0, 4, 1, 10, 30, 0, 0, input_tokens=8, output_tokens=1),
            CallMetrics("greedy", 1, 3, 1, 8, 24, 0, 0),
        )

        class Partial(SharedBackend):
            def decide_candidates(self, observation, context, *, on_reply):
                on_reply(ModelReply(
                    "", status="pending", model="fixture", api_calls=2, input_tokens=8,
                    output_tokens=1, calls=calls, catalog_hit=False,
                ))
                raise TimeoutError

        for choice in collect(Partial(), 2).choices:
            self.assertEqual(choice.status, "timeout")
            self.assertEqual((choice.model, choice.api_calls, choice.catalog_hit), ("fixture", 2, False))
            self.assertEqual((choice.input_tokens, choice.output_tokens), (8, 1))
            self.assertEqual(choice.calls, calls)
