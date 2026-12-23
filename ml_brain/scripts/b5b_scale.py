"""Serial inference scaling on legal construction-site heads from Rust."""
from copy import deepcopy
from dataclasses import replace
import json
from time import perf_counter

from . import batch
from ..algorithms.td_falcon import Mode
from ..contracts import DecisionContext
from ..policies.sequential import DomainConfig, build_packet
from ..policies.space import PolicySpace


def site(turn, actor, bins, space=None):
    contract = turn.decision_contract
    candidates = contract.settlements[actor]
    context = DecisionContext(turn.turn, actor, "settlement", turn.settlement_action_types,
                              0, float("inf"), contract.command_limit, candidates, contract.version)
    obs = turn.settlement_observations[actor]
    counts = {row["building_type"]: len(row["sites"]) for row in candidates["construct"]}

    def choose(s):
        stage = s.head.stage
        if stage.parameter == "type":
            value = "stop" if s.commands else "construct"
            return s.head.valid_indices[stage.options.index(value)]
        if stage.parameter == "building_type":
            value = max(stage.options, key=counts.get)
            return s.head.valid_indices[stage.options.index(value)]
        return s.head.valid_indices[0]

    _, trace = build_packet(obs, context, turn.turn_limit - turn.turn, choose,
                            domains=DomainConfig(bins, space=space))
    return next(d.state for d in trace if d.state.head.stage.parameter == "site")


def samples(plan, schema):
    result = []
    with batch.environment(plan) as env:
        for seed in range(42, 48):
            turn = env.reset(seed)
            for actor, obs in turn.settlement_observations.items():
                actor_plan = replace(plan, actor=actor)
                opening = batch._start(turn, ("settlement", actor), DomainConfig(plan.bins))
                if "construct" not in opening.head.stage.options:
                    continue
                enc = batch.encoder_for(actor_plan, turn)
                if enc.schema()["id"] != schema:
                    raise ValueError("incompatible frozen model schema")
                head = site(turn, actor, plan.bins)
                reduced = site(turn, actor, plan.bins, PolicySpace())
                row = dict(seed=seed, actor=actor, territory=len(obs["territory"]),
                           raw=head.raw_count, policy=head.policy_count,
                           scored=len(head.head.valid_indices),
                           separate_top8=len(reduced.head.valid_indices))
                result.append((enc, head, row))
                if len(result) == 25:
                    return result
    raise ValueError("not enough construction decisions")


def measure(folder, profile):
    import torch

    source = folder.parent / "B" / f"{profile}-v999-s42-cuda"
    state, model = batch.read(source)
    model.mode = Mode.EVAL
    plan = replace(batch.Plan(**state["plan"]), scenario="scenarios/continental-training.toml")
    heads = samples(plan, state["identity"]["schema"])
    rows = []
    agents = []
    for count in (1, 5, 25):
        while len(agents) < count:
            enc, head, _ = heads[len(agents)]
            agent = deepcopy(model)
            enc.select_index(agent, head)
            agents.append((agent, enc, head))
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
        start = perf_counter()
        repeats = 10
        for _ in range(repeats):
            for agent, enc, head in agents:
                enc.select_index(agent, head)
        torch.cuda.synchronize()
        seconds = perf_counter() - start
        row = dict(instances=count, seconds=seconds, decisions_per_s=repeats*count/seconds,
                   vram_with_source=torch.cuda.max_memory_allocated(),
                   rss=batch.psutil.Process().memory_info().rss if batch.psutil else None)
        print(row, flush=True)
        rows.append(row)
    data = dict(scenario=plan.scenario, source=str(source), model_hash=state["model_hash"],
                mode="serial_frozen_replay", repeats=repeats, rows=rows,
                heads=[row for _, _, row in heads])
    (folder / "scale.json").write_text(json.dumps(data, indent=2))
