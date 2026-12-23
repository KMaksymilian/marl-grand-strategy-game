"""Offline one-command omissions on the first frozen validation stream."""
import argparse
from collections import Counter
import csv
from dataclasses import replace
import json
from pathlib import Path

from ..episodes.batch_metrics import welfare
from . import batch
from .b5b_matches import frozen


class Recorded:
    def __init__(self, env):
        self.env = env
        self.turns = []

    def reset(self, seed):
        self.turns.clear()
        return self.env.reset(seed)

    def step(self, request):
        result = self.env.step(request)
        self.turns.append((request, result))
        return result


def omit(request, actor, index):
    return replace(request, settlement_decisions=tuple(
        replace(d, actions=tuple(a for i, a in enumerate(d.actions) if i != index))
        if d.settlement_id == actor else d for d in request.settlement_decisions))


def measure(path):
    saved, model = batch.read(path)
    plan = batch.Plan(**saved["plan"])
    if saved["episode"] != plan.episodes or batch.setup(plan) != (model.config, saved["identity"]):
        raise ValueError("incomplete or incompatible run")
    model.mode = batch.Mode.EVAL
    original = next(row for row in map(json.loads, (path / "episodes.jsonl").read_text().splitlines())
                    if row["episode"] == plan.episodes and row["mode"] == "eval")
    seed, actor = original["seed"], plan.actor
    counts, commands = Counter(), Counter()
    production, losses = Counter(), Counter()
    with batch.environment(plan) as env:
        trace = Recorded(env)
        encoder = batch.encoder_for(plan, env.reset(seed))
        frozen(plan, model, encoder, trace, seed, original["policy_seed"])
        for t, (request, result) in enumerate(trace.turns):
            after = result.state.settlement_observations[actor]
            last = after["last_turn"]
            production.update(last["produced"])
            losses.update(last["lost"])
            counts["satisfaction"] += last["satisfaction_percent"]
            rows = next((d.results for d in result.settlement_decisions if d.settlement_id == actor), ())
            actions = next((d.actions for d in request.settlement_decisions if d.settlement_id == actor), ())
            if sorted(r["index"] for r in rows) != list(range(len(actions))):
                raise ValueError("unmatched command results")
            for row in rows:
                if actions[row["index"]]["type"] != row["kind"]:
                    raise ValueError("unexpected command ordering")
                commands[row["kind"]] += 1
                status = row["outcome"]["status"]
                counts[status] += 1
                if status != "applied":
                    continue
                env.reset(seed)
                for earlier, recorded in trace.turns[:t]:
                    replay = env.step(earlier)
                    if replay.state.settlement_observations[actor] != recorded.state.settlement_observations[actor]:
                        raise ValueError("nondeterministic opening for command omission")
                alt = env.step(omit(request, actor, row["index"])).state.settlement_observations[actor]
                counts["changed" if alt != after else "unchanged"] += 1
                counts["welfare_changed"] += welfare(alt) != welfare(after)
        if sum(commands.values()) != original["counts"]["commands"] or welfare(after) != original["welfare_end"]:
            raise ValueError("frozen evaluation mismatch")
    return dict(stage=path.parent.name, trial=path.name, seed=seed, commands=sum(commands.values()),
                applied=counts["applied"], rejected=counts["rejected"], changed=counts["changed"],
                unchanged=counts["unchanged"], welfare_changed=counts["welfare_changed"],
                empty=original["counts"]["empty"], stops=original["counts"]["stops"],
                voluntary=original["counts"]["voluntary"], satisfaction=counts["satisfaction"]/plan.turns,
                missing=json.dumps(last["missing_needs"]), production=json.dumps(production),
                losses=json.dumps(losses), kinds=json.dumps(commands))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    paths = [args.root] if (args.root / "latest").exists() else sorted(
        p.parent for p in args.root.glob("[DE]/*/config.json"))
    if not paths:
        parser.error("no complete trials")
    rows = []
    for path in paths:
        print(path, flush=True)
        rows.append(measure(path))
    with args.output.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
