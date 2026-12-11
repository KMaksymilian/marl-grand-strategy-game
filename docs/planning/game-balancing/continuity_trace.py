"""Trace the diagnosed throughput cases at the settlement turn boundary."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ml_brain import AssignmentPolicy, EpisodeOrchestrator
from ml_brain.balancing import policies, runner
from ml_brain.balancing.parameters import materialize_scenario
from ml_brain.environment import DualRoleEnvironment

from .throughput_controlled import references
from .throughput_validation import (
    Measurements, TURNS, cases, generated_scenario, load_selection, opening_id, site_quality,
)


DOCS = Path(__file__).parent
STARTS = (('generated', 30023, 0), ('generated', 30142, 0), ('asymmetric', 31001, 1))
OBSERVED = ('population', 'needs_per_turn', 'inventory', 'workforce', 'buildings', 'projects',
            'trade', 'trade_partners', 'nation', 'gold')
CHAIN = ('logging_camp', 'plantation', 'bakery')


def vacant_sites(observation):
    land = [tile for tile in observation['territory'] if tile['elevation'] != 'ocean']
    vacant = [tile for tile in land if tile['buildable']]
    deposits = {tile.get('deposit') for tile in land}
    blueprints = {entry['building_type']: entry for entry in observation['building_types']}
    result = {}
    for kind in CHAIN:
        blueprint = blueprints[kind]
        best = policies._best_site(vacant, blueprint, deposits, None)
        result[kind] = {'cost': blueprint['construction_resources'],
                        'best': None if best is None else {
                            'position': best[0]['position'], 'yield_factor': best[1],
                        }}
    return result


def trace_rows(record, opening_basket):
    after_state = record.result.state
    result_by_seat = {entry.settlement_id: entry.results for entry in record.result.settlement_decisions}
    choices = {entry.entity_id: entry for entry in record.intent.choices if entry.role == 'settlement'}
    for seat, before in record.intent.opening.settlement_observations.items():
        after = after_state.settlement_observations[seat]
        report = after['last_turn']
        yield {
            'turn': after_state.turn,
            'seat': seat,
            'province': before['province_id'],
            'fixed_needs': opening_basket[seat],
            'opening': {key: before[key] for key in OBSERVED},
            'vacant_chain_sites': vacant_sites(before),
            'closing': {key: after[key] for key in OBSERVED},
            'decision': {'status': choices[seat].status, 'actions': choices[seat].actions,
                         'results': result_by_seat.get(seat, ())},
            'net': {good: amount - report['production_tax'].get(good, 0)
                    for good, amount in report['produced'].items()},
            'report': report,
        }


def episode(bridge, scenario, rules, case, trace_path, make_agents=policies.make_agents):
    with DualRoleEnvironment(bridge, scenario) as environment:
        state = environment.reset(case.seed)
        if state.turn != 0 or state.turn_limit != TURNS:
            raise ValueError(f'invalid opening: {case.identity}')
        opening = opening_id(state)
        geometry = site_quality(state) if case.scenario.stem == 'generated' else None
        capitals = runner._capital_positions(scenario, state.settlement_observations)
        nations, settlements = make_agents(rules, capital_positions=capitals)
        assignments = AssignmentPolicy(
            runner._seat_profiles(state.nation_observations, case.nation, case.rotation),
            runner._seat_profiles(state.settlement_observations, case.settlement, case.rotation),
            {'nation': 'balanced', 'settlement': 'balanced'},
        )
        agent = EpisodeOrchestrator(environment, assignments, nation_agents=nations,
                                    settlement_agents=settlements, policy_seed=case.policy_seed)
        readings = Measurements(state)
        invalid = 0
        with trace_path.open('w', encoding='utf-8', newline='\n') as stream:
            while not state.episode_ended:
                record = agent.run_turn(state)
                if record.result is None or record.outcome_hook_errors:
                    raise RuntimeError(f'{case.identity}, turn {state.turn}: {record.failure}')
                for choice in record.intent.choices:
                    if choice.status not in {'submitted', 'abstain', 'invalid_output'}:
                        raise RuntimeError(f'{case.identity}, turn {state.turn}: {choice}')
                    invalid += choice.status == 'invalid_output'
                readings.collect(state, record.result.state)
                for row in trace_rows(record, readings.basket):
                    stream.write(json.dumps(row, separators=(',', ':')) + '\n')
                state = record.result.state
        if state.turn != TURNS:
            raise ValueError(f'{case.identity} ended at {state.turn}')
        profiles = {'nation': dict(assignments.nation), 'settlement': dict(assignments.settlement)}
        return {'opening': opening, 'assignments': profiles, 'geometry': geometry,
                'invalid_choices': invalid, **readings.summary(state)}


def run_case(bridge, output, rules, label, case, provinces):
    stem = f'{case.scenario.stem}-{case.seed}-r{case.rotation}-{label}'
    with TemporaryDirectory(dir=output) as directory:
        dest = Path(directory) / 'scenario.toml'
        if provinces:
            scenario = generated_scenario(case.scenario, dest, rules, provinces)
        else:
            scenario = materialize_scenario(case.scenario, dest, rules, turn_limit=TURNS)
        return stem, episode(bridge, scenario, rules, case, output / f'{stem}.jsonl')


def verify_previous(results, finalist):
    with (DOCS / 'throughput-pairs.tsv').open(encoding='utf-8', newline='') as stream:
        previous = csv.DictReader(stream, delimiter='\t')
        matched = set()
        for expected in previous:
            label = finalist if expected['rules'] == 'finalist' else expected['rules']
            name = f"{Path(expected['scenario']).stem}-{expected['seed']}-r{expected['rotation']}-{label}"
            if name not in results:
                continue
            measured = results[name]
            assert measured['opening'] == expected['opening'], name
            for key in ('final_population', 'minimum_population', 'invalid_choices'):
                assert measured[key] == int(expected[key]), (name, key)
            for window in ('full', 'tail'):
                for key in ('Grain', 'Bread', 'basket', 'nonfood', 'net_Grain', 'net_Bread',
                            'lost_Grain', 'lost_Bread', 'net_produced', 'lost'):
                    assert measured[window].get(key, 0) == float(expected[f'{window}_{key}']), (name, window, key)
            matched.add(name)
    if matched != results.keys():
        raise ValueError(f'previous results missing: {results.keys() - matched}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bridge', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((DOCS / 'throughput-starts.json').read_text(encoding='utf-8'))
    diagnosis = [(case, provinces) for _, case, provinces in cases(manifest)
                 if (case.scenario.stem, case.seed, case.rotation) in STARTS]
    if len(diagnosis) != len(STARTS):
        raise ValueError('diagnosis cases do not match the previous study')
    with TemporaryDirectory(dir=args.output) as directory, ProcessPoolExecutor(args.workers) as pool:
        scratch = Path(directory)
        rules = references(Path.cwd(), scratch)
        finalist = load_selection(DOCS / 'throughput-selection.json', rules, scratch)
        rules[finalist] = rules.pop('finalist')
        jobs = [pool.submit(run_case, args.bridge, args.output, path, label, case, provinces)
                for case, provinces in diagnosis for label, path in rules.items()]
        results = dict(job.result() for job in jobs)
    for name in {key.rsplit('-', 1)[0] for key in results if key.endswith('-base')}:
        reference = results[f'{name}-base']
        if any(results[f'{name}-{label}'][key] != reference[key]
               for label in ('saved', finalist) for key in ('opening', 'assignments')):
            raise ValueError(f'opening or assignments differ in {name}')
    verify_previous(results, finalist)
    runner.write_json(args.output / 'summary.json', results)


if __name__ == '__main__':
    main()
