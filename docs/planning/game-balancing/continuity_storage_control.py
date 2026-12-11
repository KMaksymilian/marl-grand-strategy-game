"""Change one storage order before the first bread loss on asymmetric 31001/1."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ml_brain.balancing import policies, runner
from ml_brain.balancing.parameters import materialize_scenario

from . import continuity_trace as trace
from .throughput_controlled import references
from .throughput_validation import TURNS, cases, load_selection


CONTROL_TURN = 82
CONTROL_PROVINCE = 1
UNCHANGED_FLOWS = ('produced', 'production_tax', 'population_consumed', 'production_consumed',
                   'project_consumed', 'trade_reserved', 'trade_received')


class RecordedAgent:
    def __init__(self, agent, decisions, intervene):
        self.agent = agent
        self.decisions = decisions
        self.intervene = intervene

    def decide(self, observation, context):
        choice = self.agent.decide(observation, context)
        if context.turn >= CONTROL_TURN:
            return choice
        self.decisions[context.role, context.entity_id, context.turn] = (
            runner.digest_json(observation), choice,
        )
        if (self.intervene and context.role == 'settlement' and context.turn == CONTROL_TURN - 1
                and observation['province_id'] == CONTROL_PROVINCE):
            assert 'set_storage_order' in context.allowed_action_types
            actions = choice.get('actions', ())
            assert len(actions) < policies.MAX_ACTIONS
            assert all(action['type'] != 'set_storage_order' for action in actions)
            order = observation['inventory']['storage_order']
            assert 'Bread' in order and order.index('Grain') < order.index('Bread')
            new_order = ['Bread', *(good for good in order if good != 'Bread')]
            return {'kind': 'actions', 'actions': [{'type': 'set_storage_order', 'order': new_order}, *actions]}
        return choice


def run_episode(bridge, scenario, rules, case, path, intervene):
    decisions = {}

    def make_agents(rules, **kwargs):
        nations, settlements = policies.make_agents(rules, **kwargs)
        return (
            {name: RecordedAgent(agent, decisions, intervene) for name, agent in nations.items()},
            {name: RecordedAgent(agent, decisions, intervene) for name, agent in settlements.items()},
        )

    summary = trace.episode(bridge, scenario, rules, case, path, make_agents=make_agents)
    return summary, decisions


def verify_intervention(current_path, once_path):
    key_turn = None
    with current_path.open(encoding='utf-8') as current, once_path.open(encoding='utf-8') as once:
        for original_line, intervention_line in zip(current, once, strict=True):
            original, intervention = json.loads(original_line), json.loads(intervention_line)
            assert (original['turn'], original['seat']) == (intervention['turn'], intervention['seat'])
            if original['turn'] < CONTROL_TURN:
                assert original == intervention
            elif original['turn'] == CONTROL_TURN:
                assert original['opening'] == intervention['opening']
                for field in UNCHANGED_FLOWS:
                    assert original['report'][field] == intervention['report'][field], field
                if original['province'] != CONTROL_PROVINCE:
                    assert original == intervention
                    continue
                action, *remaining = intervention['decision']['actions']
                assert action['type'] == 'set_storage_order' and action['order'][0] == 'Bread'
                assert remaining == original['decision']['actions']
                result, *_ = intervention['decision']['results']
                assert result['kind'] == 'set_storage_order' and result['outcome']['status'] == 'applied'
                assert original['report']['lost'] == {'Bread': 1534, 'Wood': 17625, 'Beer': 181}
                assert intervention['report']['lost'] == {'Grain': 1534, 'Wood': 17625, 'Beer': 181}
                key_turn = {'current': original, 'once': intervention}
    assert key_turn is not None
    return key_turn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bridge', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((trace.DOCS / 'throughput-starts.json').read_text(encoding='utf-8'))
    _, case, _ = next(item for item in cases(manifest)
                      if (item[0], item[1].seed, item[1].rotation) == ('asymmetric', 31001, 1))
    current_path, once_path = (args.output / f'{label}.jsonl' for label in ('current', 'once'))
    with TemporaryDirectory(dir=args.output) as directory:
        scratch = Path(directory)
        rules = references(Path.cwd(), scratch)
        finalist = load_selection(trace.DOCS / 'throughput-selection.json', rules, scratch)
        assert finalist == 'mix-150'
        scenario = materialize_scenario(case.scenario, scratch / 'asymmetric.toml', rules['finalist'], turn_limit=TURNS)
        current, current_decisions = run_episode(args.bridge, scenario, rules['finalist'], case, current_path, False)
        once, once_decisions = run_episode(args.bridge, scenario, rules['finalist'], case, once_path, True)
    assert current_decisions == once_decisions
    assert sum(role == 'settlement' for role, _, _ in current_decisions) == CONTROL_TURN * 2
    assert {turn for role, _, turn in current_decisions if role == 'nation'} == set(range(CONTROL_TURN))
    trace.verify_previous({'asymmetric-31001-r1-mix-150': current}, finalist)
    key_turn = verify_intervention(current_path, once_path)
    assert once['full']['lost_Bread'] == 0
    runner.write_json(args.output / 'summary.json', {'turn_82': key_turn, 'current': current, 'once': once})
    print(f"Bread lost in 500 turns: {current['full']['lost_Bread']} -> {once['full']['lost_Bread']}")
    print(f"All inventory losses: {current['full']['lost']} -> {once['full']['lost']}")


if __name__ == '__main__':
    main()
