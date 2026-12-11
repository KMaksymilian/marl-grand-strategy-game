"""Replay the offer-priority fix and its construction regression from matched openings."""

import argparse
import ast
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from functools import lru_cache
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ml_brain.balancing import policies, runner

from . import continuity_trace as trace
from .continuity_control import decide_from
from .continuity_validation import REFERENCE
from .throughput_controlled import references
from .throughput_validation import cases, generated_scenario, load_selection


EVENTS = {30142: (28, 2), 32309: (22, 0)}
MODES = ('current', 'rejected-once', 'rejected-persistent', 'candidate-once', 'candidate-persistent')


def module_without_decide(source):
    tree = ast.parse(source)
    owner = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                 and node.name == 'SettlementHeuristic')
    owner.body = [node for node in owner.body
                  if not isinstance(node, ast.FunctionDef) or node.name != 'decide']
    return ast.dump(tree)


@lru_cache(maxsize=1)
def reference_source():
    base = subprocess.check_output(['git', 'show', f'{REFERENCE}:ml_brain/balancing/policies.py'],
                                   text=True, encoding='utf-8')
    checkout = Path(policies.__file__).read_text(encoding='utf-8')
    if module_without_decide(checkout) != module_without_decide(base):
        raise ValueError(f'checkout changes extend beyond SettlementHeuristic.decide since {REFERENCE}')
    return base


@lru_cache(maxsize=3)
def policy_decisions(method_source):
    base = reference_source()
    alternative = base if method_source is None else method_source.read_text(encoding='utf-8')
    if module_without_decide(alternative) != module_without_decide(base):
        raise ValueError(f'{method_source} changes code beyond SettlementHeuristic.decide')
    return decide_from(base), decide_from(alternative)


def episode(bridge, scenario, rules, case, trace_path, method_source, once):
    turn, province = EVENTS[case.seed]
    reference, candidate = policy_decisions(method_source)
    original_rows = trace.trace_rows

    def choose(self, observation, context):
        if once and (observation['turn'], observation['province_id']) != (turn - 1, province):
            return reference(self, observation, context)
        return candidate(self, observation, context)

    def rows(record, opening_basket):
        for row in original_rows(record, opening_basket):
            if row['turn'] == turn and row['province'] == province:
                row['state_at_opening'] = runner.digest_json(asdict(record.intent.opening))
            yield row

    with patch.object(policies.SettlementHeuristic, 'decide', choose), patch.object(trace, 'trace_rows', rows):
        return trace.episode(bridge, scenario, rules, case, trace_path)


def run_case(bridge, output, rules, label, case, provinces, mode, source):
    stem = f'{case.seed}-r{case.rotation}-{label}-{mode}'
    with TemporaryDirectory(dir=output) as directory:
        scenario = generated_scenario(case.scenario, Path(directory) / 'scenario.toml', rules, provinces)
        result = episode(bridge, scenario, rules, case, output / f'{stem}.jsonl', source, mode.endswith('-once'))
    return stem, result


def first_event(current_path, alternative_path, seed, once):
    turn, province = EVENTS[seed]
    first_decision = None
    event = None
    with current_path.open(encoding='utf-8') as current, alternative_path.open(encoding='utf-8') as alternative:
        for before_line, after_line in zip(current, alternative, strict=True):
            before, after = json.loads(before_line), json.loads(after_line)
            if (before['turn'], before['province']) != (after['turn'], after['province']):
                raise ValueError(f'unmatched trace rows for {alternative_path}')
            if once and before['turn'] < turn and before != after:
                raise ValueError(f'{alternative_path} diverged before the intervention')
            if first_decision is None and before['decision']['actions'] != after['decision']['actions']:
                first_decision = {'turn': before['turn'], 'province': before['province']}
            if (before['turn'], before['province']) == (turn, province):
                event = {'same_opening': before['state_at_opening'] == after['state_at_opening'],
                         'reference': before, 'alternative': after}
                if once and not event['same_opening']:
                    raise ValueError(f'{alternative_path} changed the intervention opening')
    if event is None:
        raise ValueError(f'missing intervention turn for {alternative_path}')
    return {'first_changed_decision': first_decision, **event}


def check_history(summary, events):
    signatures = {
        '30142-r0-saved-current': (3099700, 441000, 609),
        '30142-r0-mix-150-current': (1563050, 221400, 475),
        '32309-r0-saved-current': (655100, 0, 259),
        '32309-r0-saved-rejected-persistent': (251678, 68288, 200),
    }
    for stem, expected in signatures.items():
        row = summary[stem]
        actual = (row['tail']['net_Grain'], row['tail']['net_Bread'], row['final_population'])
        if actual != expected:
            raise ValueError(f'{stem} produced {actual}, expected {expected}')

    for stem, old_reserved, old_consumed, new_consumed in (
        ('30142-r0-saved-rejected-once', 14106, 0, 7500),
        ('30142-r0-mix-150-rejected-once', 16926, 0, 7500),
        ('32309-r0-saved-rejected-once', 5626, 900, 6526),
    ):
        before, after = (events[stem][side]['report'] for side in ('reference', 'alternative'))
        actual = (before['trade_reserved']['Grain'], after['trade_reserved'].get('Grain', 0),
                  before['population_consumed'].get('Grain', 0), after['population_consumed']['Grain'])
        expected = (old_reserved, 0, old_consumed, new_consumed)
        if actual != expected:
            raise ValueError(f'{stem} allocated {actual}, expected {expected}')


def check_candidate(events):
    for stem, consumed in (
        ('30142-r0-saved-candidate-once', 7500),
        ('30142-r0-mix-150-candidate-once', 7500),
        ('32309-r0-saved-candidate-once', 6526),
        ('32309-r0-saved-candidate-persistent', 6526),
    ):
        event = events[stem]
        before, after = event['reference'], event['alternative']
        original_actions = before['decision']['actions']
        changed_actions = after['decision']['actions']
        results = after['decision']['results']
        if (not event['same_opening'] or len(results) != 4
                or any(result['outcome']['status'] != 'applied' for result in results)
                or original_actions[0]['type'] != 'set_storage_order'
                or changed_actions[:-1] != original_actions[1:]
                or changed_actions[-1]['type'] != 'publish_market_offers'):
            raise ValueError(f'{stem} did not replace only the storage command with an applied refresh')
        report = after['report']
        if (report['trade_reserved'].get('Grain', 0) != 0
                or report['population_consumed'].get('Grain', 0) != consumed
                or after['net']['Grain'] != before['net']['Grain']
                or (before['closing']['population'], after['closing']['population']) != (98, 101)):
            raise ValueError(f'{stem} did not release Grain to the household')
        if stem.startswith('30142'):
            staffed = [building['current_workers'] for building in after['closing']['buildings']
                       if building['building_type'] == 'plantation']
            if staffed != [25, 25]:
                raise ValueError(f'{stem} did not keep both plantations staffed')
        else:
            construction = changed_actions[2]
            effect = results[2]['outcome']['effect']
            if (construction != {'type': 'construct', 'building_type': 'plantation',
                                 'position': {'x': 27, 'y': 20}}
                    or effect['effect'] != 'project_queued'
                    or after['closing']['projects'] != before['closing']['projects']):
                raise ValueError(f'{stem} did not queue the same plantation')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bridge', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--rejected-source', required=True, type=Path)
    parser.add_argument('--candidate-source', type=Path)
    parser.add_argument('--workers', type=int, default=5)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    examples = []
    for seed, filename in ((30142, 'throughput-starts.json'), (32309, 'continuity-starts.json')):
        manifest = json.loads((trace.DOCS / filename).read_text(encoding='utf-8'))
        examples.append(next((case, provinces) for _, case, provinces in cases(manifest)
                             if case.seed == seed and case.rotation == 0))
    modes = dict(zip(MODES, (None, args.rejected_source, args.rejected_source,
                            args.candidate_source, args.candidate_source), strict=True))
    if args.candidate_source is None:
        modes = {mode: source for mode, source in modes.items() if not mode.startswith('candidate')}
    with TemporaryDirectory(dir=args.output) as directory, ProcessPoolExecutor(args.workers) as pool:
        scratch = Path(directory)
        rules = references(Path.cwd(), scratch)
        finalist = load_selection(trace.DOCS / 'throughput-selection.json', rules, scratch)
        rules[finalist] = rules.pop('finalist')
        jobs = [pool.submit(run_case, args.bridge, args.output, path, label, case, provinces, mode, source)
                for case, provinces in examples for label, path in rules.items()
                if case.seed == 30142 or label != finalist for mode, source in modes.items()]
        summary = dict(job.result() for job in jobs)
    events = {}
    for case, _ in examples:
        for label in rules:
            if case.seed != 30142 and label == finalist:
                continue
            prefix = f'{case.seed}-r{case.rotation}-{label}'
            current = args.output / f'{prefix}-current.jsonl'
            for mode in modes.keys() - {'current'}:
                stem = f'{prefix}-{mode}'
                events[stem] = first_event(current, args.output / f'{stem}.jsonl', case.seed, mode.endswith('-once'))
    check_history(summary, events)
    if args.candidate_source is not None:
        check_candidate(events)
    runner.write_json(args.output / 'summary.json', summary)
    runner.write_json(args.output / 'key-turns.json', events)


if __name__ == '__main__':
    main()
