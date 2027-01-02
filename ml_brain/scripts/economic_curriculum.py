"""CUDA curriculum for the predeclared continental training and validation starts."""
import argparse
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import torch

from ml_brain.algorithms.td_falcon import Config, Mode, Scale, TDFalcon
from ml_brain.policies.discretization import training_domains
from ml_brain.policies.reference import ReferenceNationAgent, ReferenceSettlementAgent
from ml_brain.policies.sequential import build_packet
from ml_brain.scripts.continental_protocol import MenuCamp
from ml_brain.encoding.rl.production import encoder_for
from ml_brain.training import batch
from ml_brain.training.batch_metrics import welfare
from ml_brain.training.episode import Controller, Discount, run_episode
from ml_brain.training.rewards import SettlementReward
from ml_brain.training.td_online import TDFalconLearner


MANIFEST = Path("scenarios/experiments/continental-variants.json")
SCENARIOS = Path("target/economic-protocol/scenarios")
ACTOR = ("settlement", 0)


def potential(observation):
    """Bounded potential for wood output confirmed on the previous Rust turn."""
    output = (observation.get("last_turn") or {}).get("produced", {}).get("Wood", 0)
    return 0.2 * output / (output + 1000)


class Staffing:
    """One bandit decision on the regular workers head after a scripted camp opening."""

    def __init__(self, model, encoder, forecast, decisions):
        self.model = model
        self.encoder = encoder
        self.forecast = forecast
        self.decisions = decisions
        self.pair = None

    def decide(self, observation, context):
        if observation["turn"] == 0:
            return MenuCamp().decide(observation, context)
        if observation["turn"] != 1:
            return {"kind": "abstain"}

        def choose(state):
            head = state.head
            options = head.stage.options
            if head.stage.parameter == "type":
                value = "stop" if state.commands else "set_building_workers"
                return head.valid_indices[options.index(value)]
            if head.stage.parameter == "building_id":
                camp = next(b for b in observation["buildings"]
                            if b["active"] and b["building_type"] == "logging_camp")
                return head.valid_indices[options.index(camp["building_id"])]
            if head.stage.parameter != "workers":
                raise ValueError(f"unexpected voluntary staffing head {head.stage.parameter}")
            encoded, actions = self.encoder.state(state), self.encoder.legal(state)
            scores = self.model.score_actions(encoded, actions)
            position = self.model.select_index(encoded, actions)
            self.pair = encoded, actions[position]
            self.decisions.append(dict(turn=1, parameter="workers", options=list(options),
                                       q=scores, selected=options[position]))
            return head.valid_indices[position]

        packet, _ = build_packet(observation, context, 99, choose,
                                 domains=training_domains(16), forecast=self.forecast)
        return packet


class FullLearner(TDFalconLearner):
    def __init__(self, model, encoder, decisions, guided=False):
        super().__init__(model, encoder, Scale(1), lambda_environment=.98, trace_horizon_turns=20)
        self.decisions = decisions
        self.guided = guided

    def select_action(self, state):
        head = state.head
        turn = json.loads(state.observation)["turn"]
        vector, actions = self.encoder.state(state), self.encoder.legal(state)
        scores = self.model.score_actions(vector, actions)
        position = self.model.select_index(vector, actions)
        if self.mode == Mode.TRAIN and self.guided:
            # Guided behavior samples a complete production trajectory so its actual
            # rewards can reach the early choices through the normal SARSA update.
            options = head.stage.options
            parameter = head.stage.parameter
            value = None
            if parameter == "type":
                value = "stop" if state.commands or turn >= 2 else (
                    "construct" if turn == 0 else "set_building_workers")
            elif parameter == "building_type" and self.model._rng.random() < .9:
                value = "logging_camp"
            elif parameter == "site" and self.model._rng.random() < .9:
                column = self.encoder.action_names.index("site.productivity")
                position = max(range(len(actions)), key=lambda i: actions[i][column])
            elif parameter == "workers" and self.model._rng.random() < .9:
                position = max(range(len(scores)), key=scores.__getitem__)
            if value in options:
                position = options.index(value)
        elif self.mode == Mode.TRAIN and self.model._rng.random() < .7:
            # Oversample scarce command families. The learner explores the building,
            # site and worker alternatives within the selected legal family.
            if head.stage.parameter == "type":
                preferred = ("stop" if state.commands else "set_building_workers"
                             if "set_building_workers" in head.stage.options else "construct")
                if preferred in head.stage.options:
                    position = head.stage.options.index(preferred)
        if turn < 3:
            self.decisions.append(dict(turn=turn, parameter=head.stage.parameter,
                                       options=list(head.stage.options), q=scores,
                                       selected=head.stage.options[position]))
        return head.valid_indices[position]


def run(root, stage, variant, model, training, episode, guided=False, compact=False):
    definition = json.loads(MANIFEST.read_text())
    split = "train" if training else "validation"
    variants = [v for v, d in definition["variants"].items() if d["split"] == split]
    index = variants.index(variant)
    seed = batch.derive(definition["seed"], split, index)
    bots = batch.derive(definition["seed"], split + "-bots", index)
    plan = batch.Plan(scenario=str(SCENARIOS / f"{variant}.toml"))
    model.mode = Mode.TRAIN if training else Mode.EVAL
    metrics_before = model.get_metrics()
    decisions, turns, packets = [], [], []
    start = perf_counter()
    with batch.environment(plan) as env:
        encoder = encoder_for(plan, env.reset(seed), compact)
        if stage == "staff":
            actor = Staffing(model, encoder, env.forecast, decisions)
            controller = Controller(agent=actor)
        else:
            actor = FullLearner(model, encoder, decisions, guided)
            controller = Controller(learner=actor, mode=model.mode)

        def resolve(key, period):
            if key == ACTOR:
                if period:
                    raise RuntimeError("controlled settlement changed owner")
                return controller
            return Controller(agent=(ReferenceNationAgent if key[0] == "nation" else ReferenceSettlementAgent)())

        def reward(ctx):
            value = SettlementReward()(ctx)
            if (ctx.role, ctx.actor_id) != ACTOR:
                return value
            after = ctx.after
            last = after["last_turn"]
            turns.append(dict(turn=after["turn"], welfare=welfare(after),
                              produced=last["produced"], missing=last["missing_needs"],
                              reward=value.value, production_potential=potential(after)))
            shaped = value.value + .99 * potential(after) - potential(ctx.before)
            return replace(value, value=shaped)

        def emit(event):
            if event["event"] == "actor_turn" and (event["role"], event["actor_id"]) == ACTOR:
                packets.append(dict(turn=event["turn"], actions=event["actions"], results=event["results"]))

        horizon = 2 if stage == "staff" else 14 if training else 100
        report = run_episode(env, seed=seed, policy_seed=bots, resolve=resolve, max_turns=horizon,
                             domains=training_domains(16), reward=reward, discount=Discount(1., .99),
                             retain_trajectories=False, emit=emit)
    fallbacks = sum(row.fallbacks for row in report.metrics)
    if report.failure or report.turns != horizon or fallbacks:
        raise RuntimeError((report.failure, report.turns, horizon, fallbacks, decisions, packets))
    if stage == "staff":
        if actor.pair is None:
            raise RuntimeError("missing staffing decision")
        if training:
            target = Scale(1).encode(turns[-1]["production_potential"])
            model.learn(*actor.pair, target)
    if not training and model.get_metrics() != metrics_before:
        raise RuntimeError("frozen policy changed")
    result = dict(episode=episode, stage=stage, variant=variant, training=training,
                  schema=encoder.schema()["id"], guided=guided, compact=compact,
                  world_seed=seed, policy_seed=bots, elapsed_s=perf_counter()-start,
                  peak_vram=torch.cuda.max_memory_allocated(), metrics=model.get_metrics(),
                  welfare=turns[-1]["welfare"], wood=sum(t["produced"].get("Wood", 0) for t in turns),
                  fallbacks=fallbacks, decisions=decisions, turns=turns, packets=packets)
    (root / f"{stage}-{episode}-{variant}.json").write_text(json.dumps(result), encoding="utf8")
    print(stage, episode, variant, result["wood"], result["welfare"], flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stage", choices=("staff", "full"))
    parser.add_argument("--episodes", type=int, required=True)
    parser.add_argument("--rho", type=float, default=.97)
    parser.add_argument("--action-rho", type=float, default=.999)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--guided", action="store_true", help="sample production paths during training")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    args.root.mkdir(parents=True, exist_ok=True)
    plan = batch.Plan(scenario=str(SCENARIOS / "train-0.toml"))
    if args.source:
        model = TDFalcon.load(args.source)
        if (model.config.state_vigilance, model.config.action_vigilance) != (args.rho, args.action_rho):
            raise ValueError("resume requires the original vigilance")
    else:
        if args.stage != "staff":
            raise ValueError("full curriculum requires a staffing checkpoint")
        with batch.environment(plan) as env:
            encoder = encoder_for(plan, env.reset(42), args.compact)
        model = TDFalcon(Config(encoder.state_dim, encoder.action_dim, seed=42, backend="cuda",
                                state_vigilance=args.rho, action_vigilance=args.action_rho, max_categories=8192,
                                epsilon_start=.8, epsilon_end=.1, epsilon_steps=600))
    variants = json.loads(MANIFEST.read_text())["variants"]
    train = [v for v,d in variants.items() if d["split"] == "train"]
    validation = [v for v,d in variants.items() if d["split"] == "validation"]
    first = 1
    if args.source and args.source.stem.startswith(args.stage + "-cp-"):
        first += int(args.source.stem.rsplit("-", 1)[1])
    for n in range(first, args.episodes+1):
        cp = args.root / f"{args.stage}-cp-{n}.json"
        if cp.exists():
            raise FileExistsError(cp)
        run(args.root, args.stage, train[(n-1) % len(train)], model, True, n, args.guided, args.compact)
        model.save(cp)
        if n == args.episodes:
            frozen = TDFalcon.load(cp)
            digest = sha256(cp.read_bytes()).hexdigest()
            for variant in validation:
                run(args.root, args.stage, variant, frozen, False, n, compact=args.compact)
            if sha256(cp.read_bytes()).hexdigest() != digest:
                raise RuntimeError("evaluation mutated checkpoint")


if __name__ == "__main__":
    main()
