"""Replay the offer-refresh intervention and trace a paired holdout case."""

import argparse
import ast
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ml_brain.balancing import policies, runner

from . import continuity_trace as trace
from .throughput_controlled import references
from .throughput_validation import cases, generated_scenario, load_selection


def decide_from(source):
    tree = ast.parse(source)
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                 and node.name == 'SettlementHeuristic')
    method = next(node for node in owner.body if isinstance(node, ast.FunctionDef)
                  and node.name == 'decide')
    module = ast.Module(body=[method], type_ignores=[])
    namespace = vars(policies).copy()
    exec(compile(module, '<continuity control>', 'exec'), namespace)
    return namespace['decide']


def assert_first_difference(current_path, once_path, expected_reserved):
    with current_path.open(encoding='utf-8') as current, once_path.open(encoding='utf-8') as once:
        for before_line, after_line in zip(current, once, strict=True):
            before, after = json.loads(before_line), json.loads(after_line)
            if before['turn'] < 28:
                assert before == after, 'the intervention changed history before turn 28'
            elif before['province'] == 2:
                break
        else:
            raise AssertionError('missing turn 28 for province 2')
    assert before['turn'] == after['turn'] == 28
    assert before['opening'] == after['opening']
    original_actions = before['decision']['actions']
    changed_actions = after['decision']['actions']
    assert changed_actions[0]['type'] == 'publish_market_offers'
    assert changed_actions[1:] == original_actions[:-1]
    assert before['net']['Grain'] == after['net']['Grain']
    assert before['net']['Clay'] > 0 and after['net'].get('Clay', 0) == 0
    assert before['report']['trade_reserved']['Grain'] == expected_reserved
    assert after['report']['trade_reserved'].get('Grain', 0) == 0
    assert before['report']['population_consumed'].get('Grain', 0) == 0
    assert after['report']['population_consumed']['Grain'] == 7500
    assert (before['closing']['population'], after['closing']['population']) == (98, 101)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bridge', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--candidate-source', required=True, type=Path)
    parser.add_argument('--holdout-seed', type=int, help='trace a generated holdout seed in rotation 0')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    reference = decide_from(subprocess.check_output(
        ['git', 'show', '8530fd1:ml_brain/balancing/policies.py'], text=True, encoding='utf-8',
    ))
    candidate = decide_from(args.candidate_source.read_text(encoding='utf-8'))

    def intervene_once(self, observation, context):
        method = candidate if (observation['turn'], observation['province_id']) == (27, 2) else reference
        return method(self, observation, context)

    manifest_name = 'continuity-starts.json' if args.holdout_seed else 'throughput-starts.json'
    manifest = json.loads((trace.DOCS / manifest_name).read_text(encoding='utf-8'))
    seed = args.holdout_seed or 30142
    _, case, provinces = next(item for item in cases(manifest)
                              if item[1].seed == seed and item[1].rotation == 0 and item[2])
    summary = {}
    with TemporaryDirectory(dir=args.output) as directory:
        scratch = Path(directory)
        rules = references(Path.cwd(), scratch)
        experiments = [('current', reference), ('persistent', candidate)]
        if not args.holdout_seed:
            load_selection(trace.DOCS / 'throughput-selection.json', rules, scratch)
            experiments.insert(1, ('once', intervene_once))
        for label, rules_path in rules.items():
            scenario = generated_scenario(case.scenario, scratch / f'{label}.toml', rules_path, provinces)
            for mode, decide in experiments:
                with patch.object(policies.SettlementHeuristic, 'decide', decide):
                    stem = f'{label}-{mode}'
                    summary[stem] = trace.episode(
                        args.bridge, scenario, rules_path, case, args.output / f'{stem}.jsonl',
                    )
    if not args.holdout_seed:
        for label, grain in [('saved', 14106), ('finalist', 16926)]:
            assert_first_difference(args.output / f'{label}-current.jsonl',
                                    args.output / f'{label}-once.jsonl', grain)
    runner.write_json(args.output / 'summary.json', summary)


if __name__ == '__main__':
    main()
