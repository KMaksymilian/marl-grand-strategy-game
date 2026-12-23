import unittest

from ml_brain.contracts import SettlementDecision, TurnRequest
from ml_brain.scripts.b5b_effects import omit


class OmissionTest(unittest.TestCase):
    def test_only_selected_command_is_removed_and_original_preserved(self):
        actions = tuple({"type": "upgrade", "building_id": i} for i in (0, 1, 2))
        source = TurnRequest(3, (), (SettlementDecision(0, actions), SettlementDecision(1, actions)))
        alternate = omit(source, 0, 1)
        self.assertEqual(alternate.turn, source.turn)
        self.assertEqual(alternate.settlement_decisions[0].actions, (actions[0], actions[2]))
        self.assertEqual(alternate.settlement_decisions[1], source.settlement_decisions[1])
        self.assertEqual(len(source.settlement_decisions[0].actions), 3)
