"""Resumable paired TD-FALCON checkpoint selection and held-out comparisons."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from itertools import product
import os
from pathlib import Path
import platform
from statistics import fmean, median, stdev
import subprocess
import sys
from uuid import uuid4

from . import training as tr
from . import eval_protocol
from .journal import _file_sha256
from .marl import bridge, map_hash, seed_for
from .td_matrix import Game, MatrixJournal, atomic_json, digest, export_csv, freeze, read_json
from .td_metrics import SUCCESS, paired_bootstrap

_TRAIN = (2114, 2115, 2118)  # legacy calibration pool, not all trained on
_POLICIES = ('random', 'reference', 'before', 'trained', 'cross', 'against_reference')
_REWARD_MODES = ('balanced', 'gold', 'sum', 'geometric')
_BASELINES = frozenset(('random', 'reference', 'before', 'pass', 'economic_reference'))
_MEASURES = ('success', 'survived', 'mean_g', 'mean_n', 'mean_p', 'final_p',
             'population_ratio', 'critical_deficit_rate', 'production', 'material_loss_units',
             'market_trade_units', 'internal_trade_units', 'external_trade_units_host', 'external_import_units',
             'external_export_units', 'lost_settlements')
_ROOT = Path(__file__).resolve().parents[2]


def _maps(binary, validation, test, *, train=_TRAIN, settings=None):
    seeds = [*train, *validation, *test]
    if len(set(seeds)) != len(seeds):
        raise ValueError('duplicate or overlapping map seeds')
    hashes = {}
    for seed in seeds:
        opts = {} if settings is None else dict(scenario=_ROOT / settings.scenario)
        with bridge(binary, seed, **opts) as engine:
            shape = {} if settings is None else dict(horizon=settings.horizon, nations=settings.nations,
                                                      settlements=settings.settlements)
            digest_ = map_hash(engine.reset(2026), **shape)
        if digest_ in hashes.values():
            raise ValueError(f'duplicate map geometry for seed {seed}')
        hashes[seed] = digest_
    return hashes


def _fit(job):
    binary, folder, settings, episodes, expected_hashes = job
    checkpoints = sorted((int(p.stem.split('-')[1]), p) for p in folder.glob('checkpoint-*.json'))
    indices = [i for i, _ in checkpoints]
    if indices != list(range(1, len(indices) + 1)) or len(indices) > episodes:
        raise ValueError(f'incomplete or excessive checkpoint history: {folder}')
    for index, checkpoint in checkpoints:
        if not (folder / f'summary-{index-1}.json').is_file() or not (folder / f'train-{index-1}.jsonl').is_file():
            raise ValueError(f'missing artifacts for committed checkpoint: {checkpoint}')
    done = len(checkpoints)
    resume = checkpoints[-1][1] if done else None
    if resume:
        saved, models, history = tr.load(resume, binary)
        if saved != settings or len(history) != done:
            raise ValueError(f'checkpoint configuration or history mismatch: {resume}')
        for model in models:
            if model.steps < 1:
                raise ValueError(f'empty trained model: {resume}')
    if resume:
        if any(h['map_hash'] != expected_hashes[h['map_seed']] for h in history):
            raise ValueError(f'training map geometry mismatch: {resume}')
    if done == episodes:
        return
    # Preserve uncommitted episode outputs for diagnosis, never reuse their partial rows.
    leftovers = [folder / f'{prefix}-{i}.{ext}' for i in range(done, episodes)
                 for prefix, ext in (('train', 'jsonl'), ('summary', 'json'))]
    leftovers = [p for p in leftovers if p.exists()]
    if leftovers:
        quarantine = folder / 'interrupted' / uuid4().hex
        quarantine.mkdir(parents=True)
        for p in leftovers:
            p.replace(quarantine / p.name)
    tr.train_run(binary, folder, settings, episodes - done, resume=resume)
    actual, _, history = tr.load(folder / f'checkpoint-{episodes}.json', binary)
    if actual != settings or len(history) != episodes or any(
            h['map_hash'] != expected_hashes[h['map_seed']] for h in history):
        raise ValueError('training map geometry, schedule or settings mismatch')


@dataclass(frozen=True)
class Play:
    binary: Path
    settings: object
    terrain: int
    geometry: str
    world_seed: int
    policy_seed: int
    seat: int
    policy: str
    checkpoint: Path | None = None
    rival: Path | None = None
    checkpoint_sha: str | None = None
    rival_sha: str | None = None


def _play(job):
    settings = job.settings
    players = {}
    if job.policy == 'before':
        players[job.seat] = tr.initial(settings)[0]
    elif job.checkpoint:
        if _file_sha256(job.checkpoint) != job.checkpoint_sha:
            raise ValueError('checkpoint changed after planning')
        saved, models, _ = tr.load(job.checkpoint, job.binary, evaluation=True)
        if saved != settings:
            raise ValueError('checkpoint settings mismatch')
        players[job.seat] = models[0]
    if job.rival:
        if _file_sha256(job.rival) != job.rival_sha:
            raise ValueError('rival checkpoint changed after planning')
        saved, models, _ = tr.load(job.rival, job.binary, evaluation=True)
        if replace(saved, seed=settings.seed) != settings:
            raise ValueError('rival settings mismatch')
        players[(job.seat + 1) % settings.nations] = models[0]
    snapshots = [p.dump() for p in players.values()]
    refs = (job.seat,) if job.policy == 'reference' else ()
    if job.policy == 'against_reference':
        refs = tuple(i for i in range(settings.nations) if i != job.seat)
    kwargs = {}
    if job.policy == 'pass':
        kwargs['passes'] = (job.seat,)
    if job.policy == 'economic_reference':
        kwargs['economic_heuristics'] = (job.seat,)
    result = tr.episode(job.binary, job.terrain, job.world_seed, job.policy_seed, settings, players,
                        references=refs, **kwargs)
    if result['map_hash'] != job.geometry or result['turns'] != settings.horizon:
        raise RuntimeError('unexpected held-out map or episode length')
    if snapshots != [p.dump() for p in players.values()]:
        raise RuntimeError('frozen learner mutated')
    return result


def _physical(job):
    directory, game = job
    return MatrixJournal(directory).run(game, _play)


def _game(binary, settings, split, terrain, geometry, seat, policy, budget, identity, checkpoint=None,
          rival=None, *, namespace='legacy'):
    # Match the generated world and policy PRNG on map/rotation across ALL training seeds/modes.
    world_seed = seed_for(settings.evaluation_seed, namespace, split, 'world', terrain, seat)
    policy_seed = seed_for(settings.evaluation_seed, namespace, split, 'policy', terrain, seat)
    # No training data is used by these policies. Their mode/seed cannot affect decisions.
    physical_settings = replace(settings, seed=0, mode='balanced') if policy in _BASELINES else settings
    cp_sha = _file_sha256(checkpoint) if checkpoint else None
    rival_sha = _file_sha256(rival) if rival else None
    roster = ['random'] * settings.nations
    if policy in ('before', 'pass', 'reference', 'economic_reference'):
        roster[seat] = policy
    elif checkpoint:
        roster[seat] = dict(checkpoint=cp_sha, model=0)
    if rival:
        roster[(seat + 1) % settings.nations] = dict(checkpoint=rival_sha, model=0)
    if policy == 'against_reference':
        roster = [slot if i == seat else 'reference' for i, slot in enumerate(roster)]
    spec = dict(identity=identity, split=split, namespace=namespace, settings=asdict(physical_settings),
                profile=settings.profile, horizon=settings.horizon, budget=budget, map_seed=terrain,
                map_hash=geometry, world_seed=world_seed, policy_seed=policy_seed, rotation=seat,
                policy=policy, roster=roster, checkpoint_sha=cp_sha, rival_sha=rival_sha)
    payload = Play(binary, physical_settings, terrain, geometry, world_seed, policy_seed, seat, policy,
                   checkpoint, rival, cp_sha, rival_sha)
    cell = dict(seed=settings.seed, mode=settings.mode, seat=seat, policy=policy, game_id=digest(spec),
                checkpoint=str(checkpoint) if checkpoint else None, rival=str(rival) if rival else None,
                map_hash=geometry)
    return Game(spec, payload), cell


def _execute(directory, requests, dispatch):
    """Simulate each physical game once; preserve logical paired-cell references."""
    unique = {}
    cells = []
    logical = set()
    for game, cell in requests:
        if game.key != cell['game_id']:
            raise ValueError('cell does not reference its physical game')
        logical_id = digest(cell)
        if logical_id in logical:
            raise ValueError('duplicate logical comparison cell')
        logical.add(logical_id)
        cells.append(cell)
        unique.setdefault(game.key, game)
    games = list(unique.values())
    journal = MatrixJournal(directory / 'games')
    freeze(directory / 'cells.json', cells)
    missing = journal.missing(games)
    list(dispatch(_physical, [(journal.path, game) for game in missing]))
    records = journal.collect(games)
    records_by_id = {row['game_id']: row for row in records}
    projected = []
    for cell in cells:
        result = records_by_id[cell['game_id']]['result']
        result = dict(result, factions=[dict(row, **row['reward_modes'][cell['mode']])
                                        for row in result['factions']])
        projected.append(dict(cell, result=result))
    return records, cells, projected


def _rank(rows):
    focal = [r['result']['factions'][r['seat']] for r in rows]
    return tuple(fmean(r[k] for r in focal) for k in ('success', 'mean_n'))


def _comparisons(rows, modes, policies=_POLICIES):
    """Match focal seats within seed and map. Returns from different rewards are incomparable."""
    paired = {}
    for row in rows:
        result, seat = row['result'], row['seat']
        key = row['seed'], result['map_hash'], seat
        cell = row['mode'], row['policy']
        group = paired.setdefault(key, {})
        if cell in group:
            raise ValueError('duplicate paired comparison cell')
        group[cell] = result['factions'][seat]
    expected = {(mode, policy) for mode, policy in product(modes, policies)}
    if any(cells.keys() != expected for cells in paired.values()):
        raise ValueError('missing paired comparison cell')
    pairs = [((mode, 'trained'), (mode, other)) for mode in modes
             for other in ('random', 'before', 'reference', 'pass', 'economic_reference') if other in policies]
    pairs += [((mode, 'trained'), (modes[0], 'trained')) for mode in modes[1:]]
    report = {}
    for first, second in pairs:
        name = f'{first[0]}/{first[1]} - {second[0]}/{second[1]}'
        report[name] = {}
        for metric in _MEASURES:
            blocks = {}
            missing = 0
            for (seed, map_digest, rotation), cells in paired.items():
                a, b = cells[first][metric], cells[second][metric]
                if metric == 'population_ratio':
                    # No survivors after elimination; raw ratios in artifacts stay null.
                    a, b = a or 0, b or 0
                if a is None or b is None:
                    missing += 1
                    continue
                delta = a - b
                blocks.setdefault(seed, {}).setdefault(map_digest, {})[rotation] = delta
            report[name][metric] = (dict(available=False, missing_pairs=missing,
                                         reason='incomplete source telemetry') if missing else
                                    paired_bootstrap(blocks))
    return report



def _descriptive(rows):
    """Absolute values: count each unique physical game and focal seat once per contrast arm."""
    groups = {}
    for row in rows:
        group = groups.setdefault((row['mode'], row['policy']), {})
        group[(row['game_id'], row['seat'])] = row
    result = {}
    for (mode, policy), group in groups.items():
        summaries = [r['result']['factions'][r['seat']] for r in group.values()]
        metrics = {}
        for name in (*_MEASURES, 'mean_reward', 'total_return', 'discounted_return'):
            vals = [(0 if name == 'population_ratio' and not s['survived'] else s.get(name)) for s in summaries]
            observed = [v for v in vals if v is not None]
            metrics[name] = dict(n=len(observed), missing=len(vals)-len(observed),
                                 mean=fmean(observed) if observed else None,
                                 median=median(observed) if observed else None,
                                 sd=stdev(observed) if len(observed) > 1 else None)
        result[f'{mode}/{policy}'] = dict(unique_games=len({k[0] for k in group}), focal_cells=len(group),
                                         maps=len({r['map_hash'] for r in group.values()}), **metrics)
    return result

def _metadata(binary, settings):
    from importlib.metadata import version
    import numpy
    rev = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=_ROOT, check=True, capture_output=True, text=True).stdout.strip()
    source_paths = ['ml_brain/episodes/td_experiment.py', 'ml_brain/episodes/td_matrix.py',
                    'ml_brain/episodes/td_metrics.py', 'ml_brain/episodes/reward.py',
                    'ml_brain/episodes/eval_protocol.py', 'ml_brain/requirements-td.txt', 'Cargo.lock']
    return dict(revision=rev, source_hashes={p: _file_sha256(_ROOT / p) for p in source_paths},
                engine=tr.identity(binary, settings), software=dict(python=sys.version, numpy=numpy.__version__,
                numpy_distribution=version('numpy')), hardware=dict(platform=platform.platform(),
                machine=platform.machine(), processor=platform.processor(), logical_cpu=os.cpu_count()))


def _design(args):
    profile = getattr(args, 'profile', None)
    development = getattr(args, 'development', False)
    modes = args.modes
    if not modes or len(set(modes)) != len(modes):
        raise ValueError('expected distinct reward modes')
    if profile:
        config = eval_protocol.load()
        p = config['profiles'][profile]
        splits = p['maps']
        train = [r['seed'] for r in splits['train']]
        val_split = 'calibration' if development else 'validation'
        test_split = 'validation' if development else 'test'
        available_val = [r['seed'] for r in splits[val_split]]
        available_test = [r['seed'] for r in splits[test_split]]
        validation = args.validation or available_val
        test = args.test or available_test
        if not set(validation) <= set(available_val) or not set(test) <= set(available_test):
            raise ValueError('requested maps outside preregistered split')
        if not development and set(test) != set(available_test):
            raise ValueError('sealed test must contain the entire preregistered set')
        seeds = args.seeds or config['training_seeds']
        if not set(seeds) <= set(config['target_training_seeds']):
            raise ValueError('unregistered training seeds')
        episodes = config['budget']['episodes'] if args.episodes is None else args.episodes
        rotations = args.rotations or len(config['rotations'])
        anchors = [i for i in config['budget']['validation_checkpoints'] if i <= episodes]
        if episodes not in anchors:
            anchors.append(episodes)
        settings = tr.Settings(scenario=p['scenario'], horizon=p['horizon'], train_maps=tuple(train),
                               train_world_seed=None, profile=getattr(args, 'plan_profile', 'faction-v2'),
                               evaluation_seed=getattr(args, 'evaluation_seed', 99))
        hashes = {r['seed']: r['geometry'] for _, maps in splits.items() for r in maps}
        namespace = f'{profile}-development' if development else profile
        protocol_hash = _file_sha256(eval_protocol.CONFIG)
        policies = (*_POLICIES, 'pass')
        if settings.profile == 'faction-economy-v1':
            policies += ('economic_reference',)
        if not development and getattr(args, 'allow_sealed_test', False):
            if (len(seeds) < len(config['training_seeds']) or not set(config['training_seeds']) <= set(seeds)
                    or rotations != len(config['rotations']) or episodes != config['budget']['episodes']
                    or set(validation) != set(available_val)):
                raise ValueError('sealed evaluation requires the preregistered seeds, budget, validation maps and rotations')
    else:
        if development:
            raise ValueError('development split requires a named profile')
        train, validation, test = list(_TRAIN), args.validation or [2119], args.test or [2120]
        sealed = {r['seed'] for profile_cfg in eval_protocol.load()['profiles'].values()
                  for r in profile_cfg['maps']['test']}
        if sealed.intersection((*train, *validation, *test)):
            raise ValueError('preregistered sealed maps require a named profile and sealed-test gate')
        seeds, episodes, rotations = args.seeds or [42, 43], 2 if args.episodes is None else args.episodes, args.rotations or 1
        anchors = list(range(1, episodes + 1))
        settings = tr.Settings(profile=getattr(args, 'plan_profile', 'faction-v2'),
                               evaluation_seed=getattr(args, 'evaluation_seed', 99))
        hashes = _maps(args.binary, validation, test, train=train, settings=settings)
        namespace, protocol_hash = 'legacy', None
        policies = _POLICIES
    if len(seeds) < 2 or len(set(seeds)) != len(seeds) or not 1 <= rotations <= settings.nations or episodes < 1:
        raise ValueError('expected independent seeds, positive episodes and valid rotations')
    overrides = {name: getattr(args, name) for name in ('vigilance', 'q_init', 'epsilon_start', 'epsilon_end',
                 'decay', 'candidate_limit', 'updates') if getattr(args, name, None) is not None}
    settings = replace(settings, **overrides)
    all_seeds = [*train, *validation, *test]
    if not validation or not test or len(set(all_seeds)) != len(all_seeds):
        raise ValueError('duplicate/empty/overlapping map splits')
    if len({hashes[s] for s in all_seeds}) != len(all_seeds):
        raise ValueError('duplicate map geometry')
    metadata = _metadata(args.binary, settings)
    design = dict(namespace=namespace, protocol_sha=protocol_hash, seeds=seeds, modes=modes, train=train,
                  actual_train=list(settings.train_maps), validation=validation, test=test, hashes=hashes,
                  success=SUCCESS, rotations=rotations, episodes=episodes, selection=['success','mean_n','earliest'],
                  validation_checkpoints=anchors, settings=asdict(settings), policies=policies, **metadata)
    return design, settings


def run(args, dispatch=map):
    design, base = _design(args)
    out = args.output
    if out.exists() and any(out.iterdir()) and not (out / 'design.json').exists():
        raise FileExistsError('nonempty output without resumable design')
    freeze(out / 'design.json', design)
    identity = digest(design)
    seeds, modes, episodes = design['seeds'], design['modes'], design['episodes']
    runs = list(product(modes, seeds))
    folders = {(m, s): out / m / str(s) for m, s in runs}
    settings = {(m, s): replace(base, seed=s, mode=m) for m, s in runs}
    list(dispatch(_fit, [(args.binary, folders[key], settings[key], episodes, design['hashes']) for key in runs]))
    print('Training complete', flush=True)
    requests = []
    budget = dict(episodes=episodes, training_world_steps=episodes * base.horizon,
                  training_decisions_per_learner=episodes * base.horizon)

    def request(split, key, terrain, seat, policy, checkpoint=None, rival=None):
        return _game(args.binary, settings[key], split, terrain, design['hashes'][terrain], seat,
                     policy, budget, identity, checkpoint, rival, namespace=design['namespace'])

    for key in runs:
        for i, terrain, seat in product(design['validation_checkpoints'], design['validation'], range(design['rotations'])):
            requests.append(request('validation', key, terrain, seat, 'trained', folders[key] / f'checkpoint-{i}.json'))
    records, cells, validation = _execute(out / 'validation-games', requests, dispatch)
    atomic_json(out / 'validation.json', records)
    atomic_json(out / 'validation-cells.json', cells)
    export_csv(out / 'validation.csv', records)
    selected = {}
    for key in runs:
        candidates = [folders[key] / f'checkpoint-{i}.json' for i in design['validation_checkpoints']]
        selected[key] = max(candidates, key=lambda p: _rank([r for r in validation if r['checkpoint'] == str(p)]))
    freeze(out / 'selected.json', {m: {str(s): dict(path=str(selected[m, s]), sha256=_file_sha256(selected[m, s]))
                                        for s in seeds} for m in modes})
    print('Selection frozen', flush=True)
    if getattr(args, 'validation_only', False):
        return
    if getattr(args, 'profile', None) and not getattr(args, 'development', False) and not getattr(args, 'allow_sealed_test', False):
        raise ValueError('sealed test requires --allow-sealed-test after freezing the selection')
    requests = []
    for key, terrain, seat, policy in product(runs, design['test'], range(design['rotations']), design['policies']):
        mode, seed = key
        checkpoint = selected[key] if policy in ('cross', 'trained', 'against_reference') else None
        rival_seed = seeds[(seeds.index(seed) + 1) % len(seeds)]
        rival = selected[mode, rival_seed] if policy == 'cross' else None
        requests.append(request('test', key, terrain, seat, policy, checkpoint, rival))
    records, cells, projected = _execute(out / 'test-games', requests, dispatch)
    atomic_json(out / 'test.json', records)
    atomic_json(out / 'test-cells.json', cells)
    export_csv(out / 'test.csv', records)
    atomic_json(out / 'paired.json', _comparisons(projected, modes, design['policies']))
    atomic_json(out / 'descriptive.json', _descriptive(projected))
    print(f'Results saved in {out}: {len(records)} unique games for {len(cells)} logical paired cells')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binary', type=Path, default=Path('target/release/simulation_bridge.exe'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--profile', choices=('reference100', 'thesis500'))
    parser.add_argument('--plan-profile', default='faction-v2')
    parser.add_argument('--development', action='store_true', help='use development calibration/validation maps only')
    parser.add_argument('--validation-only', action='store_true')
    parser.add_argument('--allow-sealed-test', action='store_true')
    parser.add_argument('--evaluation-seed', type=int, default=99)
    parser.add_argument('--seeds', type=int, nargs='+')
    parser.add_argument('--episodes', type=int)
    parser.add_argument('--validation', type=int, nargs='+')
    parser.add_argument('--test', type=int, nargs='+')
    parser.add_argument('--rotations', type=int, choices=range(1, 6))
    parser.add_argument('--modes', nargs='+', choices=_REWARD_MODES, default=['balanced'])
    parser.add_argument('--vigilance', type=float, nargs=3)
    parser.add_argument('--q-init', type=float)
    parser.add_argument('--epsilon-start', type=float)
    parser.add_argument('--epsilon-end', type=float)
    parser.add_argument('--decay', type=int)
    parser.add_argument('--candidate-limit', type=int)
    parser.add_argument('--no-updates', action='store_false', dest='updates', default=None)
    parser.add_argument('--jobs', type=int, default=1)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('expected positive jobs')
    if args.jobs == 1:
        run(args)
    else:
        with ProcessPoolExecutor(args.jobs) as pool:
            run(args, pool.map)


if __name__ == '__main__':
    main()
