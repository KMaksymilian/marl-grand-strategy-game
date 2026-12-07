"""The map viewer's server: one turn request per state line, agents from a configuration."""

from contextlib import ExitStack
from io import StringIO
import json
from pathlib import Path
import unittest

from ml_brain.viewer_server import ViewerBrains, from_config, serve
from ml_brain.policies.assignment import AssignmentPolicy

FIXTURE = Path(__file__).parent / "fixtures" / "brains" / "turn_contract.json"


def state_line(turn_limit=2**64 - 1):
    """The fixture's opening state as the viewer sends it: no turn limit of its own."""
    state = json.loads(FIXTURE.read_text(encoding="utf-8"))[0]["response"]["result"]
    state["turn_limit"] = turn_limit
    state["episode_ended"] = state["turn"] >= turn_limit
    return json.dumps(state)


def config(**overrides):
    """Reference agents for both roles, as in a run configuration without the scenario."""
    return {
        "version": 1, "policy_seed": 17,
        "actor_timeout_s": 5, "turn_decision_timeout_s": 10, "bridge_timeout_s": 5,
        "agents": {
            "nation_ref": {"kind": "reference_nation"},
            "settlement_ref": {"kind": "reference_settlement"},
            "idle": {"kind": "abstain", "role": "settlement"},
        },
        "assignment": {"defaults": {"nation": "nation_ref", "settlement": "settlement_ref"}},
        **overrides,
    }


class Failing:
    def decide(self, observation, context):
        """An agent whose backend is down."""
        raise RuntimeError("provider down")


class ViewerServerTest(unittest.TestCase):
    def answer(self, brains, *lines):
        """Serve the lines and return the decoded replies."""
        sink = StringIO()
        serve(brains, StringIO("".join(line + "\n" for line in lines)), sink)
        return [json.loads(line) for line in sink.getvalue().splitlines()]

    def test_every_state_line_gets_one_request_for_both_roles(self):
        """The configured agents decide; actors without actions are left out."""
        with ExitStack() as cleanup:
            brains = from_config(config(), cleanup)
            brains.log = StringIO()
            (reply,) = self.answer(brains, state_line())
        state = json.loads(state_line())
        self.assertEqual(reply.keys(), {"turn", "nation_decisions", "settlement_decisions"})
        self.assertEqual(reply["turn"], state["turn"])
        self.assertTrue(reply["settlement_decisions"], reply)
        for decision in reply["settlement_decisions"]:
            self.assertIn(str(decision["settlement_id"]), state["settlement_observations"])
            self.assertTrue(decision["actions"])
        self.assertIn("settlement decisions", brains.log.getvalue())

    def test_assignments_choose_the_agent_of_each_actor(self):
        """Idle settlements abstain while the nation keeps its agent."""
        with ExitStack() as cleanup:
            brains = from_config(config(assignment={
                "defaults": {"nation": "nation_ref", "settlement": "idle"},
            }), cleanup)
            brains.log = StringIO()
            (reply,) = self.answer(brains, state_line())
        self.assertEqual(reply["settlement_decisions"], [])

    def test_a_failing_agent_abstains_and_bad_lines_are_answered_with_errors(self):
        """One actor's failure does not stop the turn; a broken line gets an error reply."""
        log = StringIO()
        brains = ViewerBrains(
            AssignmentPolicy(defaults={"settlement": "down"}), {}, {"down": Failing()}, log=log,
        )
        replies = self.answer(brains, state_line(), "not json", json.dumps({"turn": 0}))
        self.assertEqual(replies[0]["settlement_decisions"], [])
        self.assertIn("provider down", log.getvalue())
        self.assertEqual([set(reply) for reply in replies[1:]], [{"error"}, {"error"}])

    def test_an_invalid_configuration_is_refused(self):
        """Unknown agents in the assignment are caught before serving."""
        with ExitStack() as cleanup, self.assertRaises(ValueError):
            from_config(config(assignment={"defaults": {"nation": "missing"}}), cleanup)


if __name__ == "__main__":
    unittest.main()
