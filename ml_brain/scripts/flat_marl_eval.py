"""Paired physical-settlement benchmark for frozen shared TD-FALCON policies."""
import argparse
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
from statistics import median, mean
from tempfile import TemporaryDirectory
from time import perf_counter

from ml_brain.algorithms.td_falcon import Mode, TDFalcon
from ml_brain.connection.orchestrator import EpisodeOrchestrator
from ml_brain.encoding.rl.frozen_production import FrozenProjection
from ml_brain.encoding.rl.production import encoder_for
from ml_brain.policies.assignment import AssignmentPolicy
from ml_brain.policies.discretization import training_domains
from ml_brain.policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ml_brain.scripts.economic_holdout import FrozenPolicy
from ml_brain.training import batch
from ml_brain.training.batch_metrics import welfare
from ml_brain.training.rewards import RewardContext, SettlementReward

PROTOCOL = Path("scenarios/experiments/flat-marl-protocol.json")
SCENARIOS = Path("target/economic-protocol/scenarios")
SOURCE = Path("target/economic-compact/full-cp-4.json")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf8")
    temporary.replace(path)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def roster(arm):
    labels = ["reference"] * 20
    if arm in ("single", "single_source"):
        labels[0] = "selected" if arm == "single" else "source"
    elif arm == "all":
        labels = ["selected"] * 20
    elif arm.startswith(("mixed_", "duel_")):
        parity = int(arm.endswith("odd"))
        labels = ["selected" if i % 2 == parity else "previous" if arm.startswith("duel") else "reference"
                  for i in range(20)]
    elif arm != "reference":
        raise ValueError(f"unknown arm {arm}")
    return labels


def run_arm(root, variant, arm, paths):
    protocol = read(PROTOCOL)
    definitions = read(Path(protocol["variants"]))
    split = definitions["variants"][variant]["split"]
    index = protocol[split].index(variant)
    seed = batch.derive(definitions["seed"], split, index)
    bots = batch.derive(definitions["seed"], split+"-bots", index)
    scenario = SCENARIOS / f"{variant}.toml"
    labels = roster(arm)
    hashes = {label: digest(paths[label]) for label in set(labels) if label != "reference"}
    identity = dict(variant=variant, arm=arm, labels=labels, model_hashes=hashes,
                    scenario_sha256=digest(scenario), world_seed=seed, bots_seed=bots,
                    protocol_sha256=digest(PROTOCOL))
    folder = root / variant
    folder.mkdir(parents=True, exist_ok=True)
    summary = folder / f"{arm}.json"
    trace = folder / f"{arm}.jsonl"
    if summary.exists():
        saved = read(summary)
        if saved["identity"] != identity or saved["trace_sha256"] != digest(trace):
            raise ValueError(f"conflicting or incomplete run at {summary}")
        return saved
    models = {k: TDFalcon.load(paths[k]) for k in hashes}
    for model in models.values():
        model.mode = Mode.EVAL
    plan = batch.Plan(scenario=str(scenario))
    domains = training_domains(plan.bins)
    all_rows = defaultdict(list)
    periods = [0]*20
    clock = perf_counter()
    with TemporaryDirectory() as tmp, batch.environment(plan) as env:
        def fingerprints():
            result = {}
            for name, model in models.items():
                path = Path(tmp) / (name+".json")
                model.save(path)
                result[name] = digest(path)
            return result
        before = fingerprints()
        state = env.reset(seed)
        opening = batch.digest(asdict(state))
        if set(state.settlement_observations) != set(range(20)) or len(state.nation_observations) != 5:
            raise ValueError("unexpected continent roster")
        starts = state.settlement_observations.copy()

        frozen = {label: FrozenProjection(model) for label, model in models.items()}
        schema = read(SOURCE.parent / "selection.json")["schema"]
        def policy(i):
            label = labels[i]
            if label == "reference":
                return ReferenceSettlementAgent()
            encoder = encoder_for(replace(plan, actor=i), state, compact=True)
            if encoder.schema()["id"] != schema:
                raise ValueError("unexpected production projection")
            return FrozenPolicy(frozen[label], models[label], env, domains)

        assignments = AssignmentPolicy(nation={i: str(i) for i in state.nation_observations},
                                       settlement={i: str(i) for i in state.settlement_observations})
        agents = {str(i): policy(i) for i in state.settlement_observations}
        def runner():
            return EpisodeOrchestrator(env, assignments, policy_seed=bots,
                  nation_agents={str(i): ReferenceNationAgent() for i in state.nation_observations},
                  settlement_agents=agents, actor_workers=1, actor_timeout_s=60, turn_decision_timeout_s=150)
        joint = runner()
        tmp_trace = trace.with_suffix(".jsonl.tmp")
        with tmp_trace.open("w", encoding="utf8") as output:
            while not state.episode_ended:
                record = joint.run_turn(state)
                if record.failure:
                    raise RuntimeError(record.failure)
                result = record.result
                after = result.state
                outcomes = {r.settlement_id: r.results for r in result.settlement_decisions}
                changed = {r["settlement_id"] for r in result.lifecycle["owner_changes"]}
                for decision in record.intent.choices:
                    if decision.role != "settlement":
                        continue
                    i = decision.entity_id
                    obs = after.settlement_observations[i]
                    old = state.settlement_observations[i]
                    last = obs["last_turn"]
                    visible = {"population": obs["population"]} if i in changed else obs
                    reward = SettlementReward()(RewardContext("settlement", i, starts[i], old, visible,
                             outcomes.get(i, ()), after.episode_ended or i in changed, i in changed))
                    row = dict(id=i, turn=after.turn, policy=labels[i], period=periods[i],
                               owner=old["nation"]["nation_id"], owner_changed=i in changed,
                               welfare=welfare(obs), welfare_open=welfare(old), population=obs["population"],
                               produced=last["produced"], missing=last["missing_needs"],
                               actions=decision.actions, results=outcomes.get(i, ()), status=decision.status,
                               local_reward=reward.value)
                    output.write(json.dumps(row)+"\n")
                    all_rows[i].append(row)
                state = after
                if changed:
                    for i in changed:
                        periods[i] += 1
                        starts[i] = after.settlement_observations[i]
                        agents[str(i)] = policy(i)
                    joint = runner()
            if state.turn != 100 or any(len(rows) != 100 for rows in all_rows.values()):
                raise ValueError("expected 100 physical settlement turns")
        if fingerprints() != before or any(digest(paths[k]) != h for k,h in hashes.items()):
            raise RuntimeError("evaluation mutated a model")
        tmp_trace.replace(trace)
    settlements = []
    for i, rows in sorted(all_rows.items()):
        closing = rows[-1]
        production = Counter()
        for row in rows:
            production.update(row["produced"])
        controller = []
        for p in range(periods[i]+1):
            segment = [r for r in rows if r["period"] == p]
            if segment:
                controller.append(dict(period=p, policy=labels[i], owner=segment[0]["owner"],
                                       first_turn=segment[0]["turn"], last_turn=segment[-1]["turn"],
                                       return_local=sum(r["local_reward"] for r in segment)))
        settlements.append(dict(id=i, policy=labels[i], welfare=closing["welfare"], population=closing["population"],
                            wood_shortage=sum("Wood" in r["missing"] for r in rows),
                            bread_shortage=sum("Bread" in r["missing"] for r in rows),
                            production=dict(production), transfers=periods[i], periods=controller,
                            rejected=sum(x["outcome"]["status"]=="rejected" for r in rows for x in r["results"]),
                            fallbacks=sum(r["status"] not in ("submitted","abstain") for r in rows)))
    result = dict(identity=identity, opening=opening, settlements=settlements,
                  frozen_state_sha256=before, trace_sha256=digest(trace), elapsed_s=perf_counter()-clock)
    write(summary, result)
    print(variant, arm, round(result["elapsed_s"], 1), flush=True)
    return result


def compare(rows, reference):
    pair_keys = ("scenario_sha256", "world_seed", "bots_seed")
    if rows["opening"] != reference["opening"] or any(
            rows["identity"][k] != reference["identity"][k] for k in pair_keys):
        raise ValueError("paired state or actor seeds differ")
    baseline = {r["id"]:r["welfare"] for r in reference["settlements"]}
    return [dict(row, reference_welfare=baseline[row["id"]], delta=row["welfare"]-baseline[row["id"]])
            for row in rows["settlements"]]


def stats(rows):
    ds = [row["delta"] for row in rows]
    return dict(n=len(ds), median=median(ds), mean=mean(ds), minimum=min(ds), maximum=max(ds),
                spread=max(ds)-min(ds), worst_ids=[row["id"] for row in rows if row["delta"] == min(ds)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("reference", "candidate", "select", "test", "summarize"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--variant")
    parser.add_argument("--arm", choices=read(PROTOCOL)["test_arms"])
    parser.add_argument("--episode", type=int, choices=(1,2))
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--initial", type=Path, default=SOURCE)
    args = parser.parse_args()
    protocol = read(PROTOCOL)
    root = args.root
    root.mkdir(exist_ok=True, parents=True)
    lock = root / "selection.json"
    if args.operation in ("reference","candidate"):
        if args.variant not in protocol["validation"]:
            parser.error("validation variant required")
        if args.operation == "reference":
            run_arm(root / "validation", args.variant, "reference", {})
        else:
            if args.episode is None or not args.checkpoint:
                parser.error("--episode and --checkpoint required")
            folder = root / f"candidate-{args.episode}"
            run_arm(folder, args.variant, "all", {"selected":args.checkpoint})
            write(folder / f"{args.variant}-checkpoint.json", dict(path=str(args.checkpoint),sha256=digest(args.checkpoint)))
    elif args.operation == "select":
        candidates = []
        for n in protocol["candidate_episodes"]:
            folder = root / f"candidate-{n}"
            paired = []
            for v in protocol["validation"]:
                meta = read(folder / f"{v}-checkpoint.json")
                row = read(folder / v / "all.json")
                if digest(Path(meta["path"])) != meta["sha256"] or row["identity"]["model_hashes"]["selected"] != meta["sha256"]:
                    raise ValueError("candidate checkpoint changed")
                paired.extend(compare(row,read(root/"validation"/v/"reference.json")))
            if len({read(folder/f"{v}-checkpoint.json")["sha256"] for v in protocol["validation"]}) != 1:
                raise ValueError("candidate validation used different weights")
            candidates.append(dict(episode=n, **meta, **stats(paired)))
        winner = max(candidates,key=lambda x:(x["mean"],x["minimum"],x["episode"]))
        previous = candidates[0] if winner["episode"]==2 else dict(episode=0,path=str(args.initial),sha256=digest(args.initial))
        result = dict(winner=winner, previous=previous, candidates=candidates, protocol_sha256=digest(PROTOCOL),
                      source=dict(path=str(SOURCE),sha256=digest(SOURCE)))
        if lock.exists() and read(lock) != result:
            raise ValueError("selection already locked")
        write(lock,result)
        print(json.dumps(result),flush=True)
    elif args.operation == "test":
        selection = read(lock)
        if selection["protocol_sha256"] != digest(PROTOCOL) or args.variant not in protocol["test"] or args.arm is None:
            parser.error("locked selection, registered test variant and arm required")
        paths = {}
        for label, key in (("selected","winner"),("previous","previous"),("source","source")):
            model = selection[key]
            paths[label] = Path(model["path"])
            if digest(paths[label]) != model["sha256"]:
                raise ValueError("frozen hash mismatch")
        run_arm(root/"test",args.variant,args.arm,paths)
    else:
        results = []
        for v in protocol["test"]:
            folder = root/"test"/v
            reference = read(folder/"reference.json")
            for arm in protocol["test_arms"]:
                rows = compare(read(folder/f"{arm}.json"), reference)
                groups = {k:stats([r for r in rows if r["policy"]==k]) for k in sorted({r["policy"] for r in rows})}
                results.append(dict(variant=v,arm=arm,aggregate=stats(rows),groups=groups,settlements=rows))
        write(root/"paired-results.json",results)


if __name__ == "__main__":
    main()
