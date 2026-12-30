import hashlib
import json
from dataclasses import replace
from pathlib import Path
from threading import Event
import unittest

from ml_brain.policies.agents import NationModelAgent, SettlementModelAgent
from ml_brain.policies.assignment import AssignmentPolicy
from ml_brain.backends.base import BackendIdentity, ModelReply
from ml_brain.encoding.language_models.codec import DecisionCodec, InvalidChoiceError
from ml_brain.connection.contracts import (
    NationDecisionResult, SettlementDecisionResult, TurnResponse, _decode_state,
)
from ml_brain.connection.environment import StepOutcomeUnknown, StepRejected
from ml_brain.connection.orchestrator import EpisodeOrchestrator


FIXTURE = Path(__file__).parent / "fixtures" / "brains" / "turn_contract.json"
ABSTAIN = {"kind": "abstain"}


def actions(*values):
    """Wrap the supplied actions in an agent decision."""
    return {"kind": "actions", "actions": list(values)}


def opening_state(turn_limit=1):
    """Decode the recorded opening and override its turn limit for the test."""
    messages = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return replace(_decode_state(messages[0]["response"]["result"]), turn_limit=turn_limit)


def advance(state):
    """Advance the fixture state and update both roles' observations to the next turn."""
    turn = state.turn + 1
    return replace(
        state, turn=turn, episode_ended=turn == state.turn_limit,
        nation_observations={
            entity_id: dict(observation, turn=turn)
            for entity_id, observation in state.nation_observations.items()
        },
        settlement_observations={
            entity_id: dict(observation, turn=turn)
            for entity_id, observation in state.settlement_observations.items()
        },
    )


class Agent:
    def __init__(self, choose, record=None):
        """Set up a scripted agent with optional shared event recording."""
        self.choose = choose
        self.record = record
        self.calls = []
        self.outcomes = []

    def decide(self, observation, context):
        """Record the observation and context before invoking or returning the scripted decision."""
        self.calls.append((observation, context))
        if self.record is not None:
            self.record.append(("decide", context.role, context.entity_id))
        return self.choose(observation, context) if callable(self.choose) else self.choose

    def on_outcome(self, result):
        """Save the outcome delivered to the fixture agent."""
        self.outcomes.append(result)


class StubEnvironment:
    def __init__(self, state=None, fail=None, transition=advance, rejected_action=None, record=None):
        """Configure a simulated environment with optional failure, transition and action rejection."""
        self.opening = opening_state() if state is None else state
        self.fail = fail
        self.transition = transition
        self.rejected_action = rejected_action
        self.record = record
        self.requests = []
        self.closed = False

    def reset(self, seed=None):
        """Restore and return the configured fixture opening."""
        self.state = self.opening
        return self.state

    def step(self, request):
        """Record the request and return the configured transition and command outcomes unless a failure was injected."""
        self.requests.append(request)
        if self.record is not None:
            self.record.append(("step", request.turn))
        if self.fail is not None:
            raise self.fail
        self.state = self.transition(self.state)

        def outcomes(action_list):
            """Return indexed command outcomes with a rejection for the configured action kind."""
            return tuple({
                "index": index,
                "kind": action["type"],
                "outcome": (
                    {"status": "rejected", "error": {"reason": "insufficient_gold"}}
                    if action["type"] == self.rejected_action
                    else {"status": "applied", "effect": {"effect": "test_only"}}
                ),
            } for index, action in enumerate(action_list))

        return TurnResponse(
            self.state,
            tuple(NationDecisionResult(row.nation_id, outcomes(row.actions)) for row in request.nation_decisions),
            tuple(SettlementDecisionResult(row.settlement_id, outcomes(row.actions)) for row in request.settlement_decisions),
            {"owner_changes": [], "extinct_nation_ids": []},
        )

    def close(self):
        """Mark the fixture environment as closed."""
        self.closed = True


class Journal:
    def __init__(self, events):
        """Save the event list shared with the other test doubles."""
        self.events = events

    def start(self, opening):
        """Record the opening turn in the shared event list."""
        self.events.append(("opening", opening.turn))

    def append_intent(self, intent):
        """Record the intent bytes and mutate its copy to exercise request isolation."""
        self.events.append(("intent", intent.request_bytes))
        if intent.request.nation_decisions:
            intent.request.nation_decisions[0].actions[0]["type"] = "mutation"

    def append_result(self, result):
        """Record the confirmed closing turn in the shared event list."""
        self.events.append(("result", result.state.turn))

    def append_metrics(self, metrics):
        """Record the computed metrics in the shared event list."""
        self.events.append(("metrics", metrics))

    def append_failure(self, failure):
        """Record the step failure status in the shared event list."""
        self.events.append(("failure", failure.status))

    def finalize(self):
        """Record that the orchestrator finalized the journal."""
        self.events.append(("finalize",))


class Evaluator:
    def evaluate(self, intent, result):
        """Return the intent and result turn numbers as a minimal metrics fixture."""
        return [{"opening": intent.opening.turn, "closing": result.state.turn}]


class RecordingBackend:
    def __init__(self, replies):
        """Store the reply iterator and prepare to record backend requests."""
        self.replies = iter(replies)
        self.calls = []

    def generate(self, request, deadline):
        """Record a model request and return the next scripted reply."""
        self.calls.append((request, deadline))
        return next(self.replies)

    def identity(self):
        """Return the fixed identity of the scripted model backend."""
        return BackendIdentity("test", "scripted")

    def close(self):
        """Provide a no-op close method for the scripted backend."""
        pass


class OrchestratorTest(unittest.TestCase):
    def test_one_opening_one_batch_and_outcomes_for_three_bindings(self):
        """Verify one shared opening and batch for three bindings, with isolated outcome hooks and ordered journaling."""
        events = []
        offer = {"resource": "Wood", "side": "buy", "units": 1, "price_per_unit": 3}

        def choose_subsidy(observation, context):
            """Mutate the agent's observation copy before choosing a subsidy."""
            observation["settlements"][0]["gold"] = 100
            return actions({"type": "subsidize", "settlement_id": 0, "gold": 3})

        class BrokenHook(Agent):
            def on_outcome(self, result):
                """Record the outcome and then mutate the copy and raise to test hook isolation."""
                super().on_outcome(result)
                result.results[0]["kind"] = "mutation"
                raise RuntimeError()

        nation = Agent(choose_subsidy, events)
        caravan = Agent(actions({"type": "order_caravan", "receiver_id": 1, "offers": [offer]}), events)
        market = BrokenHook(actions({"type": "clear_market_offers"}), events)
        environment = StubEnvironment(record=events)
        runner = EpisodeOrchestrator(
            environment,
            AssignmentPolicy(nation={0: "tax"}, settlement={0: "trade", 1: "market"}),
            nation_agents={"tax": nation}, settlement_agents={"trade": caravan, "market": market},
            journal=Journal(events), evaluator=Evaluator(), policy_seed=17,
        )
        summary = runner.run_episode(seed=2026)
        self.assertTrue(summary.completed)
        self.assertEqual(len(environment.requests), 1)
        self.assertEqual(environment.requests[0].nation_decisions[0].actions[0]["type"], "subsidize")
        turn, = summary.turns
        self.assertEqual(turn.result.state.turn, 1)
        request = json.loads(turn.intent.request_bytes)
        self.assertEqual((request["op"], request["request"]["turn"]), ("step", 0))
        self.assertEqual([binding.agent_key for binding in turn.intent.bindings], ["tax", "trade", "market"])
        key = b'[17,"nation",0,0]'
        expected_seed = int.from_bytes(hashlib.sha256(key).digest()[:8], "big")
        self.assertEqual(nation.calls[0][1].policy_seed, expected_seed)
        self.assertEqual([calls[0][1].turn for calls in (nation.calls, caravan.calls, market.calls)], [0, 0, 0])
        self.assertNotIn("treasury", caravan.calls[0][0])
        self.assertNotIn("trade", nation.calls[0][0])
        self.assertEqual(caravan.calls[0][0]["gold"], 0)
        self.assertEqual(turn.intent.opening.nation_observations[0]["settlements"][0]["gold"], 0)
        self.assertEqual([row.status for row in turn.intent.choices], ["submitted"] * 3)
        self.assertEqual([nation.outcomes[0].nation_id, caravan.outcomes[0].settlement_id, market.outcomes[0].settlement_id], [0, 0, 1])
        self.assertEqual(turn.outcome_hook_errors[0].binding.agent_key, "market")
        self.assertEqual(turn.result.settlement_decisions[1].results[0]["kind"], "clear_market_offers")
        self.assertEqual(events, [
            ("opening", 0), ("decide", "nation", 0), ("decide", "settlement", 0),
            ("decide", "settlement", 1), ("intent", turn.intent.request_bytes), ("step", 0),
            ("result", 1), ("metrics", ({"opening": 0, "closing": 1},)), ("finalize",),
        ])

    def test_abstain_unassigned_bad_output_backend_error_and_domain_rejection(self):
        """Verify that abstention, missing assignments, invalid output, backend failure and Rust rejection remain distinct."""
        state = opening_state()
        state.settlement_observations.update({
            entity_id: dict(state.settlement_observations[1], settlement_id=entity_id)
            for entity_id in (2, 3)
        })

        def failed(observation, context):
            """Raise a fixture error during policy selection."""
            raise OSError("provider unavailable")

        environment = StubEnvironment(state, rejected_action="order_caravan")
        runner = EpisodeOrchestrator(
            environment, AssignmentPolicy(nation={0: "silent"}, settlement={0: "caravan", 1: "bad", 2: "failed"}),
            nation_agents={"silent": Agent(ABSTAIN)},
            settlement_agents={
                "caravan": Agent(actions({
                    "type": "order_caravan", "receiver_id": 1,
                    "offers": [{"resource": "Wood", "side": "buy", "units": 1, "price_per_unit": 3}],
                })),
                "bad": Agent({"kind": "actions", "settlement_id": 0, "actions": [{"type": "clear_market_offers"}]}),
                "failed": Agent(failed),
            },
        )
        summary = runner.run_episode()
        turn, = summary.turns
        self.assertEqual([row.status for row in turn.intent.choices], [
            "abstain", "submitted", "invalid_output", "backend_error", "unassigned",
        ])
        self.assertEqual(len(turn.result.nation_decisions), 0)
        self.assertEqual(len(turn.result.settlement_decisions), 1)
        self.assertEqual(turn.result.settlement_decisions[0].results[0]["outcome"], {
            "status": "rejected", "error": {"reason": "insufficient_gold"},
        })
        self.assertTrue(summary.completed)

    def test_late_agent_cannot_submit_or_overlap_later_calls(self):
        """Verify that a timed-out call cannot submit or overlap a later call to the agent."""
        release = Event()
        started = Event()
        completed = Event()
        self.addCleanup(release.set)

        def late(observation, context):
            """Block the fixture agent until released and then return its scripted actions."""
            started.set()
            release.wait()
            completed.set()
            return actions({"type": "set_tax_rate", "rate": 0.2})

        nation = Agent(late)
        settlement = Agent(actions({"type": "clear_market_offers"}))
        environment = StubEnvironment(opening_state(turn_limit=2))
        summary = EpisodeOrchestrator(
            environment, AssignmentPolicy(defaults={"nation": "late", "settlement": "on_time"}),
            nation_agents={"late": nation}, settlement_agents={"on_time": settlement},
            actor_timeout_s=0.1, turn_decision_timeout_s=2,
        ).run_episode()
        self.assertTrue(started.is_set())
        self.assertFalse(completed.is_set())
        release.set()
        self.assertTrue(completed.wait(1))
        self.assertEqual(len(nation.calls), 1)
        for turn in summary.turns:
            self.assertEqual([row.status for row in turn.intent.choices], ["timeout", "submitted", "submitted"])
            self.assertEqual(len(turn.intent.request.nation_decisions), 0)

    def test_turn_deadline_does_not_invoke_later_actors(self):
        """Verify that the turn deadline prevents remaining actors from being called."""
        release = Event()
        self.addCleanup(release.set)
        nation = Agent(lambda observation, context: release.wait())
        settlement = Agent(ABSTAIN)
        environment = StubEnvironment()
        summary = EpisodeOrchestrator(
            environment, AssignmentPolicy(defaults={"nation": "first", "settlement": "later"}),
            nation_agents={"first": nation}, settlement_agents={"later": settlement},
            actor_timeout_s=2, turn_decision_timeout_s=0.05,
        ).run_episode()
        self.assertEqual([row.status for row in summary.turns[0].intent.choices], ["timeout"] * 3)
        self.assertEqual(settlement.calls, [])
        self.assertEqual(len(environment.requests), 1)

    def test_reassigns_from_live_roster_and_routes_captured_outcomes(self):
        """Verify that new ownership changes subsequent assignments while outcomes use the original bindings."""
        def transfer(state):
            """Transfer ownership in the fixture state before the next binding pass."""
            closing = advance(state)
            if state.turn == 0:
                del closing.nation_observations[0]
                closing.nation_observations[1] = dict(state.nation_observations[0], nation_id=1, turn=1)
                for observation in closing.settlement_observations.values():
                    observation["nation"] = dict(observation["nation"], nation_id=1)
            return closing

        extinct = Agent(actions({"type": "set_tax_rate", "rate": 0.2}))
        replacement = Agent(ABSTAIN)
        settlement = Agent(actions({"type": "clear_market_offers"}))
        environment = StubEnvironment(opening_state(turn_limit=2), transition=transfer)
        summary = EpisodeOrchestrator(
            environment, AssignmentPolicy(nation={0: "first", 1: "replacement"}, settlement={0: "town"}),
            nation_agents={"first": extinct, "replacement": replacement}, settlement_agents={"town": settlement},
        ).run_episode()

        self.assertEqual(extinct.outcomes[0].nation_id, 0)
        self.assertEqual([context.turn for _, context in extinct.calls], [0])
        self.assertEqual([context.turn for _, context in replacement.calls], [1])
        self.assertEqual([observation["nation"]["nation_id"] for observation, _ in settlement.calls], [0, 1])
        self.assertEqual([result.settlement_id for result in settlement.outcomes], [0, 0])
        self.assertEqual([turn.intent.bindings[-1].agent_key for turn in summary.turns], ["town", "town"])

    def test_unconfirmed_step_stops_episode_and_keeps_intent(self):
        """Verify that an unconfirmed step halts the episode while retaining its intent."""
        for error, status, closed in [
            (StepOutcomeUnknown("lost connection"), "step_unknown", True),
            (StepRejected("invalid_batch", "bad batch", 0), "step_rejected", False),
        ]:
            with self.subTest(status=status):
                events = []
                environment = StubEnvironment(fail=error, record=events)
                summary = EpisodeOrchestrator(
                    environment, AssignmentPolicy(), nation_agents={}, settlement_agents={},
                    journal=Journal(events),
                ).run_episode()
                self.assertFalse(summary.completed)
                self.assertEqual(summary.final_state.turn, 0)
                self.assertEqual(summary.failure.status, status)
                self.assertEqual(environment.closed, closed)
                self.assertEqual(len(environment.requests), 1)
                turn, = summary.turns
                self.assertIsNone(turn.result)
                self.assertEqual(events, [
                    ("opening", 0), ("intent", turn.intent.request_bytes), ("step", 0), ("failure", status),
                ])

    def test_shared_backend_receives_role_view_and_decodes_role_schema(self):
        """Verify that one backend receives each role's own observation and action schema."""
        backend = RecordingBackend([
            ModelReply('{"kind":"actions","actions":[{"type":"set_tax_rate","rate":0.2}]}',
                       input_tokens=25, output_tokens=12),
            ModelReply('{"kind":"actions","actions":[{"type":"set_tax_rate","rate":0.2}]}',
                       input_tokens=32, output_tokens=12),
            ModelReply("", status="refused", input_tokens=33, output_tokens=0),
        ])
        environment = StubEnvironment()
        summary = EpisodeOrchestrator(
            environment, AssignmentPolicy(defaults={"nation": "model", "settlement": "model"}),
            nation_agents={"model": NationModelAgent(backend)},
            settlement_agents={"model": SettlementModelAgent(backend)},
        ).run_episode()
        self.assertEqual([request.role for request, _ in backend.calls], ["nation", "settlement", "settlement"])
        nation_req, settlement_req, _ = [request for request, _ in backend.calls]
        self.assertIn("set_tax_rate", json.dumps(nation_req.response_schema))
        self.assertNotIn("set_tax_rate", json.dumps(settlement_req.response_schema))
        self.assertIn("treasury", json.loads(nation_req.prompt.split("Observation: ", 1)[1]))
        self.assertNotIn("treasury", json.loads(settlement_req.prompt.split("Observation: ", 1)[1]))
        intent = summary.turns[0].intent
        self.assertEqual([row.status for row in intent.choices], [
            "submitted", "invalid_output", "backend_error",
        ])
        self.assertEqual([(row.input_tokens, row.output_tokens) for row in intent.choices], [
            (25, 12), (32, 12), (33, 0),
        ])
        self.assertGreater(intent.elapsed_s, 0)
        for choice in intent.choices:
            self.assertGreater(choice.elapsed_s, 0)

    def test_validates_agent_registries_by_role_before_reset(self):
        """Verify that role registries are validated before the environment resets."""
        with self.assertRaisesRegex(ValueError, "nation.*unavailable"):
            EpisodeOrchestrator(
                StubEnvironment(), AssignmentPolicy(defaults={"nation": "settlement_only"}),
                nation_agents={}, settlement_agents={"settlement_only": Agent(ABSTAIN)},
            )

    def test_codec_rejects_malformed_role_output_without_truncating(self):
        """Verify that the codec rejects malformed role-specific output without truncating it."""
        codec = DecisionCodec()
        types = opening_state().settlement_action_types
        replies = [
            '"abstain"',
            '{"kind":"abstain","kind":"abstain"}',
            '{"kind":"abstain"}{}',
            '{"kind":"abstain"}' + " " * (16 * 1024),
            '{"kind":"abstain","value":' + "9" * 4500 + "}",
            json.dumps(actions(*[{"type": "clear_market_offers"}] * 5)),
            json.dumps(actions({"type": "order_caravan", "receiver_id": 1})),
            json.dumps(actions({"type": "set_building_workers", "building_id": 1, "workers": True})),
            json.dumps(actions({"type": "construct", "building_type": "hut", "position": {"x": 0}})),
        ]
        for reply in replies:
            with self.subTest(reply=reply[:64]):
                with self.assertRaises(InvalidChoiceError):
                    codec.decode_settlement(reply, types)
        # Structurally valid resource and target IDs still reach Rust for rule checks.
        action = {"type": "order_caravan", "receiver_id": 999, "offers": [
            {"resource": "Labour", "side": "buy", "units": 0, "price_per_unit": 0},
        ]}
        self.assertEqual(codec.decode_settlement(json.dumps(actions(action)), types), actions(action))
