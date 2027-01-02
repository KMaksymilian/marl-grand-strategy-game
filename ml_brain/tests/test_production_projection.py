"""Regression checks for the semantic projection used in the production experiment."""
from types import SimpleNamespace
import unittest

from ml_brain.encoding.rl.production import ProductionEncoder


class Base:
    base_names = ("context.site", "population")
    action_names = ("parameter.0", "site.relative", "site.travel")

    def state(self, state):
        return (1., state.population)

    def action(self, state, index):
        return (1., state.relative[index], state.travel[index])


class ProductionProjectionTests(unittest.TestCase):
    def make_state(self, options, yields, travel):
        head = SimpleNamespace(valid_indices=range(len(options)), local_index=lambda i: i,
                               stage=SimpleNamespace(parameter="site", options=options))
        return SimpleNamespace(head=head, relative=yields, travel=travel, population=.2,
                               commands=(), observation='{"buildings": []}')

    def test_productive_site_transfers_across_ids_order_and_irrelevant_context(self):
        encoder = ProductionEncoder(Base())
        train = self.make_state([18, 19], [1., 0.], [.2, .4])
        relocated = self.make_state([11, 57], [0., 1.], [.3, .9])
        relocated.population = .8
        self.assertEqual(encoder.state(train), encoder.state(relocated))
        self.assertEqual(encoder.legal(train), encoder.legal(relocated)[::-1])
        self.assertNotEqual(*encoder.legal(train))

    def test_stages_separate_after_first_command_construction_and_staffing(self):
        encoder = ProductionEncoder(Base())
        state = self.make_state([4], [1.], [0.])
        empty = encoder.state(state)
        state.commands = ("command",)
        self.assertNotEqual(empty, encoder.state(state))
        state.commands = ()
        state.observation = '{"buildings":[{"active":true,"current_workers":0}]}'
        active = encoder.state(state)
        self.assertNotEqual(empty, active)
        state.observation = '{"buildings":[{"active":true,"current_workers":20}]}'
        self.assertNotEqual(active, encoder.state(state))
