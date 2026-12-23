"""Read-only ART diagnostics. Run on a completed C directory or a single trial."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from math import ceil, isclose
from pathlib import Path

from ..episodes.sequential import Controller, CreditAssignment, Discount, Mode, run_episode
from ..policies.context import family
from ..policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ..policies.sequential import DomainConfig
from ..policies.td_online import TDFalconLearner
from . import batch
from .b5b_probe import alter, heads


def summarize(rows):
    """Count active winners and return nearest-rank match quantiles conditional on hits."""
    counts = Counter()
    states, options = defaultdict(set), defaultdict(set)
    sm, am = [], []
    for cat, state_match, action_match, state, option in rows:
        if cat is None:
            continue
        counts[cat] += 1
        states[cat].add(state)
        options[cat].add(option)
        sm.append(state_match)
        am.append(action_match)
    result = dict(queries=len(rows), hits=sum(counts.values()), active=len(counts),
                  top_hits=max(counts.values(), default=0),
                  multi_state=sum(len(v) > 1 for v in states.values()),
                  multi_option=sum(len(v) > 1 for v in options.values()))
    for name, values in (("state", sm), ("action", am)):
        values.sort()
        for p in (10, 50, 90):
            result[f"{name}_p{p}"] = values[ceil(p*len(values)/100)-1] if values else None
    return result


def frozen(plan, model, encoder, env, seed, bots):
    actor = ("settlement", plan.actor)
    learner = TDFalconLearner(model, encoder, batch.Scale(plan.scale))

    def resolve(key, period):
        if key == actor and not period:
            return Controller(learner=learner, mode=Mode.EVAL)
        bot = ReferenceNationAgent if key[0] == "nation" else ReferenceSettlementAgent
        return Controller(agent=bot())

    report = run_episode(env, seed=seed, policy_seed=bots, resolve=resolve, max_turns=plan.turns,
                         domains=DomainConfig(plan.bins), discount=Discount(plan.gamma_internal, plan.gamma_turn),
                         credit_assignment=CreditAssignment(plan.credit_assignment))
    steps = report.trajectories.get(actor, ())
    if report.failure or report.turns != plan.turns or any(s.fallback for s in steps):
        raise ValueError(f"incomplete diagnostics: {report.failure}")
    return steps


def measure(path):
    saved, model = batch.read(path)
    plan = batch.Plan(**saved["plan"])
    if saved["episode"] != plan.episodes or (plan.actor, plan.bins) != (0, 16):
        raise ValueError("expected a complete reference-trade trial of settlement 0 with 16 bins")
    cfg, identity = batch.setup(plan)
    if cfg != model.config or identity != saved["identity"]:
        raise ValueError("trial contract changed")
    model.mode = Mode.EVAL
    before = model.get_metrics(), model._rng.getstate()
    seed = batch.derive(plan.validation_seed or plan.seed, "validation", 0)
    bots = batch.derive(plan.validation_seed or plan.seed, "eval-bots", 0)
    with batch.environment(plan) as env:
        turn = env.reset(seed)
        encoder = batch.encoder_for(plan, turn)
        steps = frozen(plan, model, encoder, env, seed, bots)
    selected = [(s.state, s.action.index) for s in steps if not s.forced and s.action is not None]
    original = next(row for row in map(json.loads, (path / "episodes.jsonl").read_text().splitlines())
                    if row["episode"] == plan.episodes and row["mode"] == "eval" and row["seed"] == seed)
    discounted = sum(s.reward * plan.gamma_turn ** (s.turn_id-turn.turn) for s in steps)
    if (original["policy_seed"] != bots or original["counts"]["voluntary"] != len(selected)
            or not isclose(discounted, original["discounted_return"], abs_tol=1e-12)):
        raise ValueError("frozen trajectory differs from recorded EVAL")

    groups = defaultdict(list)
    contrasts = defaultdict(Counter)

    def inspect(state, index):
        vector = encoder.state(state)
        action = encoder.action(state, index)
        category, sm, am, _ = model.inspect_action(vector, action)
        option = (state.head.stage.parameter, state.head.stage.options[state.head.local_index(index)])
        return category, sm, am, vector, option

    for state, index in selected:
        groups["eval", family(state)].append(inspect(state, index))
    for state in heads(turn):
        group = family(state)
        indices = state.head.valid_indices
        groups["opening", group].extend(inspect(state, i) for i in indices)
        if group not in ("command", "storage"):
            continue
        a, b = [alter(state, "lost", {r: 12}) for r in ("Bread", "Stone")]
        for index in indices:
            left, right = inspect(a, index), inspect(b, index)
            counts = contrasts[group]
            counts["pairs"] += 1
            counts["equal_state"] += left[3] == right[3]
            counts["both_hit"] += left[0] is not None and right[0] is not None
            counts["same_winner"] += left[0] is not None and left[0] == right[0]
    if before != (model.get_metrics(), model._rng.getstate()):
        raise RuntimeError("diagnostics modified model counters or RNG")
    for (sample, group), rows in sorted(groups.items()):
        counts = contrasts.get(group) if sample == "opening" else None
        yield dict(trial=path.name, profile=plan.profile, seed=plan.seed, rho=plan.state_vigilance,
                   validation=seed, sample=sample, context=group, **summarize(rows),
                   **{key: counts[key] if counts else None
                      for key in ("pairs", "equal_state", "both_hit", "same_winner")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--csv", type=Path, required=True)
    args = parser.parse_args()
    roots = [args.root] if (args.root / "latest").exists() else sorted(p.parent for p in args.root.glob("*/config.json"))
    if not roots:
        parser.error("no trials")
    rows = [row for root in roots for row in measure(root)]
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    with args.csv.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(len(roots), "trials,", len(rows), "context summaries")


if __name__ == "__main__":
    main()
