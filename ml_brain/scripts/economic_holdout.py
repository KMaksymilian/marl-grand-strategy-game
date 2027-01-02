"""Evaluate one validation-selected economic policy on paired continental starts."""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ml_brain.algorithms.td_falcon import Mode
from ml_brain.policies.discretization import training_domains
from ml_brain.policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ml_brain.policies.sequential import build_packet
from ml_brain.scripts.continental_controls import POLICIES
from ml_brain.scripts.continental_protocol import MANIFEST, MenuCamp
from ml_brain.encoding.rl.production import ProductionEncoder
from ml_brain.training import batch
from ml_brain.training.batch_metrics import welfare
from ml_brain.training.episode import Controller, run_episode
from ml_brain.training.rewards import SettlementReward


class FrozenPolicy:
    def __init__(self, encoder, model, env, domains):
        self.encoder = encoder
        self.model = model
        self.env = env
        self.domains = domains

    def decide(self, observation, context):
        packet, _ = build_packet(
            observation, context, 100 - observation["turn"],
            lambda state: self.encoder.select_index(self.model, state),
            domains=self.domains, forecast=self.env.forecast)
        return packet


def arm(plan, policy, seed, bots, model=None, schema=None):
    rows = []
    packets = []
    actor = ("settlement", plan.actor)
    with batch.environment(plan) as env:
        start = env.reset(seed)
        opening = start.settlement_observations[plan.actor]
        if policy == "frozen":
            encoder = batch.encoder_for(plan, start)
            if schema != encoder.schema()["id"]:
                encoder = ProductionEncoder(encoder)
            if schema != encoder.schema()["id"] or model.mode != Mode.EVAL:
                raise ValueError("unexpected encoder or model mode")
            agent = FrozenPolicy(encoder, model, env, training_domains(plan.bins))
        else:
            agent = MenuCamp() if policy == "logging_camp" else POLICIES[policy]()

        def resolve(key, period):
            if key == actor:
                if period:
                    raise RuntimeError("controlled settlement changed owner")
                return Controller(agent=agent)
            bot = ReferenceNationAgent if key[0] == "nation" else ReferenceSettlementAgent
            return Controller(agent=bot())

        def observe(ctx):
            if (ctx.role, ctx.actor_id) == actor:
                if not rows and batch.digest(ctx.before) != batch.digest(opening):
                    raise RuntimeError("opening changed at reset")
                if ctx.after is None or ctx.owner_changed:
                    raise RuntimeError("controlled settlement lost")
                obs = ctx.after
                camps = [b for b in obs["buildings"] if b["building_type"] == "logging_camp"]
                rows.append(dict(turn=obs["turn"], camps=camps, welfare=welfare(obs),
                                 wood=obs["last_turn"]["produced"].get("Wood", 0),
                                 missing=obs["last_turn"]["missing_needs"]))
            return SettlementReward()(ctx)

        def emit(event):
            if event["event"] == "actor_turn" and (event["role"], event["actor_id"]) == actor:
                packets.append({k: event[k] for k in ("actions", "results", "fallbacks")})

        report = run_episode(env, seed=seed, policy_seed=bots, resolve=resolve, reward=observe,
                             emit=emit, retain_trajectories=False, actor_timeout_s=30)
    if report.failure or report.reason != "terminated" or len(rows) != 100:
        raise RuntimeError(report.failure or "incomplete evaluation")
    for row, packet in zip(rows, packets, strict=True):
        row.update(packet)
    first_camp = next((r["turn"] for r in rows if any(b["active"] for b in r["camps"])), None)
    staffing = next(((r["turn"], sum(b["current_workers"] for b in r["camps"]))
                     for r in rows if any(b["current_workers"] for b in r["camps"])), (None, 0))
    return dict(policy=policy, opening=batch.digest(opening), seed=seed, bots=bots,
                first_active_camp=first_camp, first_staffed=staffing[0], first_workers=staffing[1],
                first_production=next((r["turn"] for r in rows if r["wood"]), None),
                wood=sum(r["wood"] for r in rows), shortage_turns=sum(bool(r["missing"]) for r in rows),
                shortages=dict(Counter(k for r in rows for k in r["missing"])),
                welfare=rows[-1]["welfare"], rejected=sum(result["outcome"]["status"] == "rejected"
                    for r in rows for result in r["results"]),
                fallbacks=sum(m.fallbacks for m in report.metrics), trace=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path, help="frozen policy model JSON")
    parser.add_argument("plan", type=Path)
    parser.add_argument("schema", help="encoder schema ID saved during training")
    parser.add_argument("output", type=Path)
    parser.add_argument("scenarios", type=Path, nargs="+")
    args = parser.parse_args()
    from ml_brain.algorithms.td_falcon import TDFalcon
    model = TDFalcon.load(args.checkpoint)
    model.mode = Mode.EVAL
    config = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    args.output.mkdir(parents=True, exist_ok=False)
    summary = {}
    with TemporaryDirectory() as tmp:
        before, after = (Path(tmp) / name for name in ("before.json", "after.json"))
        model.save(before)
        definition = json.loads(MANIFEST.read_text())
        held_out = [v for v, spec in definition["variants"].items() if spec["split"] == "test"]
        for scenario in args.scenarios:
            index = held_out.index(scenario.stem)
            plan = batch.Plan(**dict(config, scenario=str(scenario)))
            seed = batch.derive(definition["seed"], "test", index)
            bots = batch.derive(definition["seed"], "test-bots", index)
            results = []
            for policy in ("frozen", "idle", "reference", "logging_camp"):
                result = arm(plan, policy, seed, bots, model, args.schema)
                trace = args.output / f"{scenario.stem}-{policy}.jsonl"
                trace.write_text("".join(json.dumps(r) + "\n" for r in result.pop("trace")), encoding="utf8")
                results.append(result)
            if len({r["opening"] for r in results}) != 1:
                raise RuntimeError("different paired openings")
            summary[scenario.stem] = results
        model.save(after)
        if before.read_bytes() != after.read_bytes():
            raise RuntimeError("frozen checkpoint changed")
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")


if __name__ == "__main__":
    main()
