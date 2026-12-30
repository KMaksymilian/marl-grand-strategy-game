"""Bounded lookahead over the same packet used by numeric policies."""

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from time import monotonic

from ml_brain.connection.contracts import CandidateValue, NationObservation, SettlementObservation
from ..policies.candidates import CandidateStage, InvalidChoiceError
from ..policies.profiles import STORAGE_DESCRIPTIONS
from ml_brain.encoding.rl.numeric import discretize, model_value
from ml_brain.encoding.observations import compact, compress_state, details, overview, table

_GROUP_WIDTH = 16

# Follow-up decisions reuse the chosen parameters and only the opening data
# relevant to the active command, such as the workforce for a staffing order.
_COMMAND_CONTEXT = {
    "break_alliance": ("diplomacy",),
    "break_trade_agreement": ("diplomacy",),
    "cancel_project": ("projects",),
    "construct": ("building_types", "inventory", "workforce"),
    "declare_embargo": ("diplomacy",),
    "declare_war": ("diplomacy", "military"),
    "demolish": ("buildings", "inventory", "workforce"),
    "disband_army": ("military",),
    "enact_decree": ("decrees",),
    "lift_embargo": ("diplomacy",),
    "merge_armies": ("military",),
    "move_army": ("military", "diplomacy"),
    "order_caravan": ("inventory", "gold", "trade", "trade_partners"),
    "propose_treaty": ("diplomacy",),
    "publish_market_offers": ("inventory", "gold", "trade"),
    "recruit_units": ("military", "settlements", "treasury"),
    "respond_to_proposal": ("diplomacy",),
    "revoke_decree": ("decrees",),
    "set_building_recipe": ("buildings", "building_types", "inventory"),
    "set_building_workers": ("buildings", "workforce"),
    "set_storage_order": ("inventory", "needs_per_turn"),
    "set_tax_rate": ("tax_rate", "treasury"),
    "split_army": ("military",),
    "subsidize": ("stock", "treasury", "settlements"),
    "upgrade": ("buildings", "building_types", "inventory"),
}


def _describe(
    parameter: str, value: CandidateValue, observation: NationObservation | SettlementObservation,
) -> str:
    if parameter == "storage_strategy":
        return f"{value}: {STORAGE_DESCRIPTIONS[value]}"
    if parameter == "rate_bits":
        return f"{model_value(parameter, value):.9g} tax fraction"
    if parameter == "site":
        return f"Site {value} at {json.dumps(observation['territory'][value]['position'])}"
    return json.dumps(value, ensure_ascii=False)


def _select(
    stage: CandidateStage, describe: Callable[[CandidateValue], str],
    ask: Callable[[str, Mapping[str, str]], str],
    direct_limit: int = _GROUP_WIDTH,
) -> CandidateValue:
    options = stage.options
    lower, upper = 0, len(options)
    if upper == 0:
        raise InvalidChoiceError("the V3 candidate parameter has no available values")
    if upper == 1:
        return options[0]
    if stage.parameter == "type":
        criteria = {
            kind: "Finish the packet without adding a command" if kind == "stop" else kind.replace("_", " ")
            for kind in options
        }
        return ask("Which available command should the actor add next? Choose stop when the packet should end.", criteria)

    while upper - lower > direct_limit:
        size = upper - lower
        width = (size + _GROUP_WIDTH - 1) // _GROUP_WIDTH
        groups = {
            f"group_{index}": (start, min(start + width, upper))
            for index, start in enumerate(range(lower, upper, width))
        }
        criteria = {
            key: f"{end - start} allowed values, from {describe(options[start])} through {describe(options[end - 1])}"
            for key, (start, end) in groups.items()
        }
        lower, upper = groups[ask(f"Which group contains the best allowed value for {stage.parameter}?", criteria)]
    if upper - lower == 1:
        return options[lower]
    criteria = {f"value_{index}": describe(options[index]) for index in range(lower, upper)}
    question = (
        "Should the actor add another item or finish this command?"
        if stage.parameter == "more" else f"Which allowed value should the actor use for {stage.parameter}?"
    )
    return options[int(ask(question, criteria).removeprefix("value_"))]


def question(instructions, criteria):
    return {"type": "choice", "instructions": instructions, "criteria": criteria}


def _pairs(packet, stage, bins, deadline, trade=False):
    """Only try two-level suffixes. Never assume equal domains across parents."""
    if not trade and stage.parameter not in ("building_type", "building_id", "settlement_id", "receiver_id"):
        return None
    if not 2 <= len(stage.options) <= (64 if trade else 24):
        return None
    branches = []
    size = 0
    for value in stage.options:
        if monotonic() >= deadline:
            return None
        if trade:
            child = packet.trade_child(value)
        else:
            branch = deepcopy(packet)
            branch.choose(value)
            child = branch.stage
        if child is None or child.parameter == "type" or (trade and child.parameter == "more"):
            return None
        child = discretize(child, bins)
        size += len(child.options)
        if not child.options or len(child.options) > 64 or size > (64 if trade else 192):
            return None
        branches.append((value, child))
    return branches


def _trade_label(name, parent, child, side):
    if name == "resource":
        return f"{child} {parent}"
    if name == "receiver_id":
        return f"to {parent}: {child}"
    bound = "max" if side == "buy" else "min"
    return f"{side} {parent} units @ {bound} {child} gold/unit"


def _worth_pairing(state, stage, branches, questions, last_request):
    """Compare approximate input tokens. Assume a repeated state and uniform parent."""
    if last_request:
        return True
    def tokens(value):
        return len(compact(value).encode()) / 4

    def options(values):
        return tokens({f"value_{i}": str(v) for i, v in enumerate(values)})

    children = sum(options(child.options) if len(child.options) > 1 else 0 for _, child in branches)
    fraction = sum(len(child.options) > 1 for _, child in branches) / len(branches)
    extra = fraction * (tokens(state) + 32) + children / len(branches)
    return tokens(questions) < options(stage.options) + 32 + extra


def _paired_questions(stage, branches, observation, flat, trade=False, side=None):
    if flat:
        paths = [(parent, child.parameter, v) for parent, child in branches for v in child.options]
        criteria = {
            f"path_{i}": (_trade_label(stage.parameter, parent, v, side) if trade else
                          f"{stage.parameter}={parent}, {name}={_describe(name, v, observation)}")
            for i, (parent, name, v) in enumerate(paths)
        }

        def resolve(answers):
            parent, _, value = paths[int(answers["decision"].removeprefix("path_"))]
            return parent, value
        prompt = "Choose a trade combination." if trade else "Choose a complete command suffix."
        return {"decision": question(prompt, criteria)}, resolve

    questions = {"decision": question(f"Choose {stage.parameter}.", {
        f"value_{i}": _describe(stage.parameter, parent, observation)
        for i, (parent, _) in enumerate(branches)
    })}
    for i, (parent, child) in enumerate(branches):
        if len(child.options) > 1:
            questions[f"branch_{i}"] = question(
                f"If {stage.parameter}={parent}, choose {child.parameter}.",
                {f"value_{j}": _describe(child.parameter, v, observation) for j, v in enumerate(child.options)},
            )

    def resolve(answers):
        i = int(answers["decision"].removeprefix("value_"))
        parent, child = branches[i]
        j = 0 if len(child.options) == 1 else int(answers[f"branch_{i}"].removeprefix("value_"))
        return parent, child.options[j]
    return questions, resolve


def resolve_packet(packet, observation, context, catalog, dynamic, strategy, bins, ask, requests_left,
                   space=None, on_stage=None):
    selected = []
    depth = 0
    summary = overview(dynamic) if catalog is not None else observation
    while (stage := packet.stage) is not None:
        if monotonic() >= context.deadline:
            raise TimeoutError
        stage = discretize(stage, bins)
        if on_stage is not None:
            on_stage(stage)
        if stage.parameter == "type":
            selected.clear()
        if len(stage.options) == 1:
            packet.choose(stage.options[0])
            selected.append((stage.parameter, stage.options[0]))
            depth += 1
            continue

        actions = packet.choice().get("actions", ())
        state = dict(role=context.role, actor_id=context.entity_id, turn=context.turn,
                     commands_remaining=context.command_limit - len(actions), ordered_commands=actions)
        if not selected:
            state["opening_observation"] = summary
        else:
            fields = _COMMAND_CONTEXT.get(selected[0][1], ())
            state["selected_parameters"] = selected
            state["opening_observation"] = (
                details(dynamic, catalog, stage, selected, fields) if catalog is not None
                else {k: observation[k] for k in fields if k in observation}
            )

        if space and space.compress:
            state = compress_state(state, observation)
        branches = None
        # A speculative question costs input even when its branch is discarded.
        # Spend the wider batch only in explicit batch mode or at the last request.
        width = 24 if strategy == "batch" or requests_left() == 1 else 8
        trade = bool(space and space.trade_pairs and selected
                     and selected[0][1] in ("order_caravan", "publish_market_offers")
                     and stage.parameter in ("receiver_id", "resource", "units"))
        if (strategy != "sequential" and len(stage.options) <= (64 if trade else width)
                and context.deadline - monotonic() > 0.01
                and not (selected and selected[0][1] == "upgrade")):
            branches = _pairs(packet, stage, bins, context.deadline, trade)
        if branches and space and space.top_k and branches[0][1].parameter == "site":
            if len({site for _, child in branches for site in child.options}) > space.top_k:
                branches = None
        if branches and any(len(child.options) > 1 for _, child in branches):
            count = sum(len(child.options) for _, child in branches)
            # These suffixes close a command. Other pairs may open a compound item.
            flat = trade or (strategy == "adaptive" and count <= 16 and
                    all(child.parameter in ("site", "workers", "recipe_id") for _, child in branches))
            questions, resolve = _paired_questions(
                stage, branches, observation, flat, trade, dict(selected).get("side"),
            )
            if branches[0][1].parameter == "site":
                sites = sorted({i for _, child in branches for i in child.options})
                state["sites"] = table([dict(observation["territory"][i], site=i) for i in sites])
            if (len(compact(questions).encode()) + len(compact(state).encode()) <= 24000
                    and (not trade or _worth_pairing(state, stage, branches, questions, requests_left() == 1))):
                first, second = resolve(ask(state, questions, "flat" if flat else "batch", depth, count))
                packet.choose(first)
                selected.append((stage.parameter, first))
                if on_stage is not None:
                    on_stage(discretize(packet.stage, bins))
                selected.append((packet.stage.parameter, second))
                packet.choose(second)
                depth += 2
                continue
            state.pop("sites", None)

        def single(instructions, criteria):
            return ask(state, {"decision": question(instructions, criteria)},
                       "sequential", depth, len(stage.options))["decision"]

        direct = 64 if strategy == "adaptive" else _GROUP_WIDTH
        value = _select(stage, lambda v: _describe(stage.parameter, v, observation), single, direct)
        packet.choose(value)
        selected.append((stage.parameter, model_value(stage.parameter, value)))
        depth += 1
    return packet.choice()
