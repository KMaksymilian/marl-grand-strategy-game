"""Paired economic controls for reference-trade. No model fitting."""
import argparse
import csv
import json
from hashlib import sha256
from pathlib import Path

from ml_brain.training.batch_metrics import economy, welfare
from ml_brain.training.rewards import SettlementReward
from ml_brain.training.episode import Controller, DemoAgent, Mode, run_episode
from ..policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ..policies.sequential import DomainConfig
from ml_brain.training.td_online import TDFalconLearner
from ml_brain.training.batch import Plan, training_domains, derive, encoder_for, environment, read


class Control(DemoAgent):
    """Sample legal indices, abstain, or renew a standing grain sale."""

    def __init__(self, policy):
        self.policy = policy

    def select_action(self, state):
        head = state.head
        valid = head.valid_indices
        if self.policy == "random":
            return self.random.choice(valid)
        stage = head.stage
        params = dict(type="stop", resource="Grain", side="sell", price_per_unit=3,
                      more="add" if len(state.history) == 1 else "done")
        if self.policy == "manual" and not state.commands:
            obs = json.loads(state.observation)
            stock = obs["inventory"]["stored"].get("Grain", 0)
            if stage.parameter == "type" and stock and "publish_market_offers" in stage.options:
                params["type"] = "publish_market_offers"
            if stage.parameter == "units":
                limit = min(obs["trade"]["limits"]["open_offer_units"], stock)
                params["units"] = max(v for v in stage.options if v <= limit)
        return valid[stage.options.index(params[stage.parameter])]


def control(policy, index, turns, model=None, *, projected=True):
    p = Plan()
    seed = derive(p.seed, "validation", index)
    bots = derive(p.seed, "eval-bots", index)
    rows = []

    def reward(ctx):
        value = SettlementReward()(ctx)
        if (ctx.role, ctx.actor_id) == ("settlement", 0):
            after = ctx.after
            rows.append(dict(before=welfare(ctx.before), welfare=welfare(after),
                             economy=economy(after), inventory=after["inventory"]["stored"],
                             trade=after["trade"]["market_offers"], needs=ctx.before["needs_per_turn"],
                             last=after["last_turn"], reward=value.value))
        return value

    def emit(row):
        if row["event"] == "actor_turn" and (row["role"], row["actor_id"]) == ("settlement", 0):
            rows[-1].update({k: row[k] for k in (
                "turn", "actions", "results", "status", "voluntary", "stops", "fallbacks")})

    with environment(p) as env:
        start = env.reset(seed)
        opening = json.dumps(start.settlement_observations[0], sort_keys=True).encode()
        learner = (TDFalconLearner(model, encoder_for(p, start)) if policy == "cp50"
                   else Control(policy))

        def resolve(key, period):
            if key == ("settlement", 0) and policy != "reference":
                return Controller(learner=learner, mode=Mode.EVAL)
            return Controller(agent=ReferenceNationAgent() if key[0] == "nation"
                              else ReferenceSettlementAgent())

        report = run_episode(env, seed=seed, policy_seed=bots, resolve=resolve, max_turns=turns,
                             domains=training_domains(p.bins) if model is not None else DomainConfig(p.bins) if projected else None,
                             retain_trajectories=False,
                             reward=reward, emit=emit)
    if report.failure or len(rows) != turns or any(row["fallbacks"] for row in rows):
        raise RuntimeError((policy, seed, report.failure, len(rows), rows[-1:]))
    summary = dict(policy=policy, seed=seed, bots=bots, turns=turns,
                   opening_sha256=sha256(opening).hexdigest(),
                   welfare=rows[-1]["welfare"], delta=rows[-1]["welfare"]-rows[0]["before"],
                   discounted=sum(row["reward"] * p.gamma_turn**i for i, row in enumerate(rows)),
                   commands=sum(len(row["actions"]) for row in rows),
                   voluntary=sum(row["voluntary"] for row in rows),
                   final=rows[-1]["economy"])
    return summary, rows


def export(root):
    """Keep the per-seed outcomes separate from detailed local traces."""
    with (root / "results.csv").open("w", newline="", encoding="utf8") as out:
        writer = csv.writer(out)
        writer.writerow(["policy", "turns", "seed", "welfare", "discounted", "gold", "population",
                         "happiness", "commands", "applied", "rejected", "voluntary", "trades"])
        for line in (root / "summary.jsonl").read_text(encoding="utf8").splitlines():
            item = json.loads(line)
            name, turns, seed = item["policy"], item["turns"], item["seed"]
            index = next(i for i in range(3) if derive(Plan.seed, "validation", i) == seed)
            path = root / f"{turns}-{index}-{name}.jsonl"
            rows = [json.loads(row) for row in path.read_text(encoding="utf8").splitlines()]
            statuses = [r["outcome"]["status"] for row in rows for r in row["results"]]
            final = item["final"]
            writer.writerow([name, turns, seed, item["welfare"], item["discounted"], final["gold"],
                             final["population"], final["happiness"], item["commands"],
                             statuses.count("applied"), statuses.count("rejected"),
                             item["voluntary"] if name != "reference" else "",
                             sum(row["last"]["market_trades"] for row in rows)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--checkpoint", type=Path, help="Batch directory ending at cp-50")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    policies = ["stop", "random", "reference", "manual"]
    model = None
    if args.checkpoint:
        state, model = read(args.checkpoint)
        if state["episode"] != 50:
            raise ValueError("expected cp-50")
        model.mode = Mode.EVAL
        initial = model.get_metrics()
        policies.append("cp50")
    with (args.output / "summary.jsonl").open("w", encoding="utf8") as stream:
        for turns in (25, 100):
            for index in range(3):
                for policy in policies:
                    summary, rows = control(policy, index, turns, model)
                    trace = args.output / f"{turns}-{index}-{policy}.jsonl"
                    trace.write_text("".join(json.dumps(row)+"\n" for row in rows), encoding="utf8")
                    print(json.dumps(summary), file=stream, flush=True)
    if model is not None and model.get_metrics() != initial:
        raise RuntimeError("model changed during EVAL")
    export(args.output)


if __name__ == "__main__":
    main()
