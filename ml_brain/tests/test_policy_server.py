import io
import json
import unittest

from marl_env.policy_server import POLICIES, PolicyServer


class RecordingPolicy:
    """Sells one unit of whatever it is told, and remembers what it saw."""

    created = 0

    def __init__(self):
        RecordingPolicy.created += 1
        self.seen = []

    def actions(self, observation):
        self.seen.append(observation["settlement_id"])
        if observation["population"] == 0:
            return []
        return [{"type": "clear_market_offers"}]


def state(turn, *populations):
    return {
        "version": 1,
        "turn": turn,
        "observations": {
            str(index): {"settlement_id": index, "population": population}
            for index, population in enumerate(populations)
        },
    }


class PolicyServerTest(unittest.TestCase):
    def setUp(self):
        RecordingPolicy.created = 0

    def test_every_settlement_keeps_its_own_policy_and_sees_only_its_observation(self):
        server = PolicyServer(RecordingPolicy)
        first = server.answer(state(0, 10, 0, 5))
        self.assertEqual(first["version"], 1)
        self.assertEqual(first["turn"], 0)
        # Settlements without actions are left out of the request.
        self.assertEqual(
            first["decisions"],
            [
                {"settlement_id": 0, "actions": [{"type": "clear_market_offers"}]},
                {"settlement_id": 2, "actions": [{"type": "clear_market_offers"}]},
            ],
        )
        server.answer(state(1, 10, 0, 5))
        self.assertEqual(RecordingPolicy.created, 3)
        self.assertEqual([policy.seen for policy in server._policies.values()], [[0, 0], [1, 1], [2, 2]])

    def test_the_line_protocol_reports_errors_and_goes_on(self):
        source = io.StringIO(
            json.dumps(state(0, 1)) + "\n"
            + "{broken\n"
            + "\n"
            + json.dumps({"version": 2, "turn": 1, "observations": {}}) + "\n"
            + json.dumps(state(1, 1)) + "\n"
        )
        sink = io.StringIO()
        PolicyServer(RecordingPolicy).serve(source, sink)
        replies = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual(len(replies), 4)
        self.assertEqual(replies[0]["turn"], 0)
        self.assertIn("JSONDecodeError", replies[1]["error"])
        self.assertIn("unsupported turn contract version 2", replies[2]["error"])
        self.assertEqual(replies[3]["turn"], 1)

    def test_the_reference_policies_and_an_idle_one_are_available(self):
        self.assertEqual(sorted(POLICIES), ["fixed-rule", "idle", "shortage-aware"])
        self.assertEqual(PolicyServer(POLICIES["idle"]).answer(state(3, 100))["decisions"], [])


if __name__ == "__main__":
    unittest.main()
