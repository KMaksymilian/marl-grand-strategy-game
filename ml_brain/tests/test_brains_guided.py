"""The guided nation agent: the game's rules and a compact observation in the prompt."""

from contextlib import ExitStack
import json
from pathlib import Path
from time import monotonic
import unittest

from ml_brain import DecisionContext
from ml_brain.__main__ import _Runtime
from ml_brain.backends.base import ModelReply
from ml_brain.policies.agents import BackendError
from ml_brain.policies.codec import InvalidChoiceError
from ml_brain.policies.guided import GUIDE_VERSION, GuidedNationAgent, compact_nation
from ml_brain.viewer_server import from_config

FIXTURE = Path(__file__).parent / "fixtures" / "brains" / "turn_contract.json"
_CHOICE = {"kind": "actions", "actions": [{"type": "set_tax_rate", "rate": 0.12}]}
_TYPES = ("set_tax_rate", "propose_treaty", "recruit_units")


def observation():
    """The fixture's nation, with a neighbour, a proposal, an army and a sighting added."""
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))[0]["response"]["result"]
    nation = next(iter(state["nation_observations"].values()))
    nation["other_nations"] = [1]
    nation["military"]["conscription"]["1"]["available"] = 120
    nation["diplomacy"]["relations"] = {"1": {"relation": "neutral", "since_turn": 0}}
    nation["diplomacy"]["incoming_proposals"] = [{"proposer": 1, "treaty": "alliance"}]
    nation["military"]["armies"] = [{
        "army_id": 7, "province_id": 1, "movement": None, "destination": None,
        "soldiers": 100, "units": [],
    }]
    nation["troops"] = [
        {"province_id": 5, "observed_turn": 0, "source": "border", "troops": [{"nation_id": 1}]},
        {"province_id": 6, "observed_turn": 0, "source": "border", "troops": []},
    ]
    return nation


class Recording:
    """A backend that remembers its requests and answers with fixed replies."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def generate(self, request, deadline):
        self.requests.append(request)
        return self.replies.pop(0)


def context():
    return DecisionContext(3, 0, "nation", _TYPES, 17, monotonic() + 5)


class GuidedNationAgentTest(unittest.TestCase):
    def test_the_prompt_explains_the_goal_and_rules_and_carries_the_schema(self):
        """The guide, the turn, the shared reply schema and the compact state reach the model."""
        backend = Recording(ModelReply(json.dumps(_CHOICE)))
        agent = GuidedNationAgent(backend)
        replies = []
        self.assertEqual(agent.decide(observation(), context(), on_reply=replies.append), _CHOICE)
        (request,) = backend.requests
        self.assertEqual(len(replies), 1)
        self.assertEqual((request.role, request.policy_seed, request.prompt_version), ("nation", 17, GUIDE_VERSION))
        expected = agent.codec.build_prompt(observation(), context()).response_schema
        self.assertEqual(request.response_schema, expected)
        prompt = request.prompt
        for text in ("You rule nation 0", "turn 3", "above 10%", "incoming_proposals", "levy_units_possible", "50 gold", "accept it", "At most 4 actions"):
            self.assertIn(text, prompt)
        self.assertIn(json.dumps(expected, separators=(",", ":")), prompt)
        state = json.loads(prompt.rsplit("Your nation now:\n", 1)[1])
        self.assertEqual(state, compact_nation(observation()))

    def test_the_compact_observation_keeps_decisions_and_drops_repeated_rules(self):
        """Rules and empty fields are left out; conscription moves into the settlements."""
        compact = compact_nation(observation())
        self.assertNotIn("effects", json.dumps(compact))
        self.assertNotIn("stock_capacity", compact)
        self.assertEqual(compact["tax_rate"], 0.1)
        self.assertEqual(compact["treasury"], 3)
        self.assertEqual(compact["relations"], {"1": "neutral"})
        self.assertEqual(compact["incoming_proposals"], [{"proposer": 1, "treaty": "alliance"}])
        self.assertEqual(compact["decree_slots_free"], 2)
        self.assertEqual(compact["armies"], [{"army_id": 7, "province_id": 1, "soldiers": 100}])
        self.assertEqual(compact["troops_seen"], [{"province_id": 5, "seen_turn": 0, "armies": [{"nation_id": 1}]}])
        first, second = compact["settlements"]
        # Pools count soldiers; the model is told whole levy units of 50.
        self.assertNotIn("levy_units_possible", first)
        self.assertEqual(second["levy_units_possible"], 2)
        self.assertNotIn("under_attack", first)
        self.assertNotIn("war_weariness", compact)
        self.assertLess(len(json.dumps(compact)), len(json.dumps(observation())))

    def test_failed_or_invalid_replies_leave_no_decision(self):
        """A timeout, a provider error or an action the nation may not take is an error."""
        backend = Recording(
            ModelReply("", status="timeout"),
            ModelReply("", status="error"),
            ModelReply(json.dumps({"kind": "actions", "actions": [{"type": "declare_war", "target": 1}]})),
        )
        agent = GuidedNationAgent(backend)
        with self.assertRaises(TimeoutError):
            agent.decide(observation(), context())
        with self.assertRaises(BackendError):
            agent.decide(observation(), context())
        with self.assertRaises(InvalidChoiceError):
            agent.decide(observation(), context())

    def test_a_configuration_selects_the_guided_agent_for_nations_only(self):
        """The CLI and the viewer server build it with its backend; settlements are refused."""
        config = {
            "version": 1, "actor_timeout_s": 60, "turn_decision_timeout_s": 120, "bridge_timeout_s": 5,
            "backends": {"qwen": {"kind": "ollama", "model": "qwen2.5:7b"}},
            "agents": {
                "nation_guided": {"kind": "guided_model", "role": "nation", "backend": "qwen"},
                "settlement_ref": {"kind": "reference_settlement"},
            },
            "assignment": {"defaults": {"nation": "nation_guided", "settlement": "settlement_ref"}},
        }
        self.assertEqual(_Runtime.from_config(config).roles["nation_guided"], "nation")
        with ExitStack() as cleanup:
            brains = from_config(config, cleanup)
            self.assertIsInstance(brains.nation_agents["nation_guided"], GuidedNationAgent)
        for spec in (
            {"kind": "guided_model", "role": "settlement", "backend": "qwen"},
            {"kind": "guided_model", "role": "nation", "backend": "missing"},
            {"kind": "guided_model", "role": "nation", "backend": "qwen", "prompt": "x"},
        ):
            with self.assertRaises(ValueError, msg=spec):
                _Runtime.from_config({**config, "agents": {"nation_guided": spec}})

    def test_the_viewer_configuration_uses_the_guided_agent(self):
        """The shipped viewer configuration is valid and guides the nations."""
        import tomllib
        path = Path(__file__).parents[2] / "scenarios" / "experiments" / "viewer-llm.toml"
        config = tomllib.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(config["assignment"]["defaults"]["nation"], "nation_guided")
        self.assertEqual(_Runtime.from_config(config).roles["nation_guided"], "nation")


if __name__ == "__main__":
    unittest.main()
