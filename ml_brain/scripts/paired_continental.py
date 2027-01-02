"""Evaluate a continental checkpoint against the reference on paired held-out seeds."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean

from ml_brain.algorithms.td_falcon import Scale
from ml_brain.policies.discretization import training_domains
from ml_brain.policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ml_brain.training import batch
from ml_brain.training.batch_metrics import welfare
from ml_brain.training.episode import Controller, Mode, run_episode
from ml_brain.training.model_registry import ModelRegistry
from ml_brain.training.td_online import TDFalconLearner


class _ObservedEpisode:
    """Keep the physical settlement's outcome, including after a change of owner."""

    def __init__(self, env, actor):
        self.env = env
        self.actor = actor
        self.control_lost = False
        self.forecast = env.forecast

    def reset(self, seed):
        self.opening = self.state = self.env.reset(seed)
        return self.state

    def step(self, request):
        result = self.env.step(request)
        self.control_lost |= (self.actor not in result.state.settlement_observations or
                              any(row["settlement_id"] == self.actor for row in result.lifecycle["owner_changes"]))
        self.state = result.state
        return result


def _arm(plan, registry, schema, seed, policy_seed, *, frozen, timeout):
    with batch.environment(plan) as bridge:
        env = _ObservedEpisode(bridge, plan.actor)
        actor = ("settlement", plan.actor)
        actions = Counter()
        outcomes = Counter()
        decisions = Counter()
        packets = {}

        def observe(row):
            if row["event"] == "actor_turn" and (row["role"], row["actor_id"]) == actor:
                packet = row["actions"]
                actions.update(a["type"] for a in packet)
                outcomes.update(r["outcome"]["status"] for r in row["results"])
                packets[row["turn"]] = sha256(json.dumps(packet, sort_keys=True).encode()).hexdigest()

        def decision(row):
            if row["event"] == "decision":
                decisions["total"] += 1
                decisions["category_hit"] += int(row["category"] is not None)
                decisions["first_legal"] += int(row["index"] == row["indices"][0])
                decisions["nonprior_value"] += int(row["prediction"] != model.config.initial_q)
        if frozen:
            model = registry.snapshot_model(plan.model_id)
            before = model.get_metrics()

        def resolve(key, period):
            if frozen and key == actor and period == 0:
                encoder = batch.encoder_for(plan, env.opening)
                if encoder.schema()["id"] != schema:
                    raise ValueError("checkpoint and test scenario have different encoder schemas")
                learner = TDFalconLearner(model, encoder, Scale(plan.scale), **batch.trace_options(plan),
                                          emit=decision, trace=True)
                return Controller(learner=learner, mode=Mode.EVAL)
            bot = ReferenceNationAgent if key[0] == "nation" else ReferenceSettlementAgent
            return Controller(agent=bot())

        report = run_episode(env, seed=seed, policy_seed=policy_seed, resolve=resolve,
                             domains=training_domains(plan.bins), retain_trajectories=False,
                             actor_timeout_s=timeout, emit=observe)
        if report.reason != "terminated" or report.turns != env.opening.turn_limit:
            raise RuntimeError(report.failure or "evaluation did not reach the scenario horizon")
        if frozen and model.get_metrics() != before:
            raise RuntimeError("evaluation mutated model metrics")
        opening = env.opening.settlement_observations[plan.actor]
        closing = env.state.settlement_observations.get(plan.actor)
        start = welfare(opening)
        end = welfare(closing)
        if start is None or end is None:
            raise ValueError("settlement welfare components unavailable")
        return dict(turns=report.turns, welfare_start=start, welfare_end=end, welfare_delta=end-start,
                    gold_start=opening.get("gold"), gold_end=closing.get("gold") if closing else None,
                    population_end=closing.get("population") if closing else None,
                    happiness_end=closing.get("happiness") if closing else None,
                    control_lost=env.control_lost, action_counts=actions, action_outcomes=outcomes,
                    decision_counts=decisions,
                    packet_hashes=packets,
                    actor_fallbacks=sum(row.fallbacks for row in report.metrics if row.actor == actor),
                    total_fallbacks=sum(row.fallbacks for row in report.metrics))


def evaluate(root, pairs=3, seed=42, actor_timeout=30, split="test", checkpoint=None):
    if pairs < 1 or seed < 0 or actor_timeout <= 0:
        raise ValueError("positive pairs and timeout and nonnegative seed required")
    if split not in ("validation", "test"):
        raise ValueError("expected validation or test split")
    state, model = batch.read(root, checkpoint=checkpoint)
    plan = batch.Plan(**state["plan"])
    scenario = Path(plan.scenario)
    if scenario.resolve() != Path("scenarios/continental-training.toml").resolve():
        raise ValueError("expected a continental-training checkpoint")
    identity = state["identity"]
    if sha256(scenario.read_bytes()).hexdigest() != identity["scenario_sha"]:
        raise ValueError("checkpoint scenario changed")
    registry = ModelRegistry()
    registry.register(plan.model_id, "settlement", identity["schema"], model)
    rows = []
    for index in range(pairs):
        world = batch.derive(seed, split, index)
        bots = batch.derive(seed, "eval-bots" if split == "validation" else "test-bots", index)
        common = (plan, registry, identity["schema"], world, bots)
        frozen = _arm(*common, frozen=True, timeout=actor_timeout)
        reference = _arm(*common, frozen=False, timeout=actor_timeout)
        if frozen["welfare_start"] != reference["welfare_start"]:
            raise ValueError("paired openings differ in settlement welfare")
        packets = frozen["packet_hashes"]
        refs = reference["packet_hashes"]
        differing = sum(packets.get(turn) != refs.get(turn) for turn in packets.keys() | refs.keys())
        rows.append(dict(seed=world, policy_seed=bots, frozen=frozen, reference=reference,
                         differing_packet_turns=differing,
                         welfare_difference=frozen["welfare_end"] - reference["welfare_end"]))
    return dict(model_id=plan.model_id, checkpoint_episode=state["episode"],
                model_hash=state["model_hash"], scenario=str(scenario), actor=plan.actor,
                split=split, **{split + "_seed": seed}, pairs=rows,
                mean_welfare_difference=mean(row["welfare_difference"] for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--pairs", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--split", choices=("validation", "test"), default="test")
    parser.add_argument("--checkpoint", type=int)
    parser.add_argument("--actor-timeout", type=float, default=30)
    args = parser.parse_args()
    print(json.dumps(evaluate(**vars(args)), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
