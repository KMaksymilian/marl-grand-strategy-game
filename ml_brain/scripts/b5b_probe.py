"""Offline representation diagnostics on a fixed Rust opening, isolated from learning."""
from dataclasses import replace
from itertools import combinations
import json
from pathlib import Path

from ..backends.contextual import request_bytes
from ..contracts import DecisionContext, SettlementDecision, TurnRequest
from ..policies.context import family
from ..policies.encoding import Encoder
from ..policies.encoding.contextual import ContextEncoder
from ..policies.profiles import storage_orders
from ..policies.sequential import DomainConfig, build_packet
from ..policies.space import PolicySpace
from .batch import Plan, derive, environment


def context(turn):
    contract = turn.decision_contract
    return DecisionContext(turn.turn, 0, "settlement", turn.settlement_action_types,
                           0, float("inf"), contract.command_limit, contract.settlements[0], contract.version)


def packet(turn, kind, space=None, last=False):
    def select(state):
        stage = state.head.stage
        indices = state.head.valid_indices
        if stage.parameter == "type":
            return indices[stage.options.index("stop" if state.commands else kind)]
        if stage.parameter == "more":
            return indices[stage.options.index("add" if len(state.history) == 1 else "done")]
        return indices[-1 if last and stage.parameter in ("workers", "site") else 0]

    return build_packet(turn.settlement_observations[0], context(turn), turn.turn_limit-turn.turn,
                        select, domains=DomainConfig(space=space))


def heads(turn):
    seen = set()
    for kind in ("construct", "set_building_workers", "publish_market_offers", "order_caravan",
                 "set_building_recipe", "set_storage_order", "upgrade", "demolish"):
        _, trace = packet(turn, kind)
        for step in trace:
            state = step.state
            key = family(state), state.head.stage.parameter
            if key not in seen:
                yield state
                seen.add(key)


def collisions(state, vectors):
    options = state.head.stage.options
    same = distinct = 0
    for i, j in combinations(range(len(options)), 2):
        if options[i] == options[j]:
            same += 1
        elif vectors[i] == vectors[j]:
            distinct += 1
    return same, distinct


def alter(state, field, value):
    obs = json.loads(state.observation)
    if field == "lost":
        obs["last_turn"] = {"lost": value}
    else:
        obs[field] = value
    return replace(state, observation=json.dumps(obs, sort_keys=True))


def contrasts(encoder, storage, opening):
    # Synthetic rule: rescue the material with the highest recorded loss first.
    a, b = [alter(storage, "lost", {r: 12}) for r in ("Wood", "Grain")]
    variants = {"loss_identity": b, "different_population": alter(a, "population", 9000),
                "loss_magnitude": alter(a, "lost", {"Wood": 24}),
                "adjacent_high_gold": alter(opening, "gold", 2**63+1)}
    result = {}
    names = encoder.base_names + encoder.dynamic_names
    for name, right in variants.items():
        left = alter(opening, "gold", 2**63) if name == "adjacent_high_gold" else a
        delta = [k for k, x, y in zip(names, encoder.state(left), encoder.state(right), strict=True) if x != y]
        groups = sorted({k.split(".")[0] for k in delta})
        # Exact projection ablation. A pair aliases if nothing outside this group changes.
        result[name] = dict(changed=len(delta), groups=groups,
                            changed_without={g: sum(not k.startswith(g+".") and k != g for k in delta)
                                             for g in groups},
                            action_changed=encoder.legal(left) != encoder.legal(right))
    return result


def economic_effect(plan, seed, kind, last):
    with environment(plan) as env:
        turn = env.reset(seed)
        actions = packet(turn, kind, last=last)[0]["actions"]
        response = env.step(TurnRequest(turn.turn, (), (SettlementDecision(0, actions),)))
        outcome = response.settlement_decisions[0].results[0]["outcome"]
        if outcome["status"] != "applied":
            raise ValueError(outcome)
        obs = response.state.settlement_observations[0]
        return dict(actions=actions, projects=obs["projects"], produced=obs["last_turn"]["produced"],
                    lost=obs["last_turn"]["lost"], stored=obs["inventory"]["stored"])


def probe():
    plan = Plan()
    seed = derive(plan.seed, "validation", 1)
    with environment(plan) as env:
        turn = env.reset(seed)
    states = list(heads(turn))
    obs = turn.settlement_observations[0]
    profiles = {"compact": Encoder(states[0])}
    for variant in ("enriched", "contextual", "relative", "partitioned"):
        profiles[variant] = ContextEncoder(states[0], variant)
    rows = []
    for state in states:
        row = dict(context=family(state), parameter=state.head.stage.parameter,
                   raw=state.raw_count, offered=len(state.head.valid_indices),
                   **request_bytes(state), collisions={})
        for name, encoder in profiles.items():
            same, distinct = collisions(state, encoder.legal(state))
            row["repeated_options"] = same
            row["collisions"][name] = distinct
        rows.append(row)
    storage = next(s for s in states if family(s) == "storage" and s.head.stage.parameter == "resource")
    orders = storage_orders(obs, obs["inventory"]["storage_order"])
    site_counts = {}
    for k in (None, 8, 2, 1):
        trace = packet(turn, "construct", PolicySpace(top_k=k))[1]
        site = next(step.state for step in trace if step.state.head.stage.parameter == "site")
        site_counts[str(k)] = len(site.head.valid_indices)
    site = next(s for s in states if family(s) == "site")
    tiles = json.loads(site.observation)["territory"]
    tiles[site.head.stage.options[0]]["coastal"] = True
    mixed = alter(site, "territory", tiles)
    return dict(seed=seed, scenario=plan.scenario, heads=rows,
                storage_profiles=len(orders), unique_orders=len(set(orders.values())),
                top_k=site_counts, effects=[economic_effect(plan, seed, kind, last)
                                            for kind in ("set_building_workers", "construct")
                                            for last in (False, True)],
                profiles={key: dict(state=enc.state_dim, action=enc.action_dim,
                                    coast_pairs=collisions(mixed, enc.legal(mixed))[1],
                                    contrasts=contrasts(enc, storage, states[0])) for key, enc in profiles.items()})


if __name__ == "__main__":
    result = probe()
    Path("docs/rl/b5b-probe.json").write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")
    print(len(result["heads"]), "heads")
