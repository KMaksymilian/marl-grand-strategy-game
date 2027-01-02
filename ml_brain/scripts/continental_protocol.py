"""Materialize the preregistered continental split and verify it through the learner's legal menus."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tomllib

from ml_brain.connection.contracts import DecisionContext
from ml_brain.policies.discretization import policy_packet, training_domains
from ml_brain.policies.sites import describe
from ml_brain.scripts.continental_controls import control
from ml_brain.training import batch

MANIFEST = Path("scenarios/experiments/continental-variants.json")
PLACEMENT = re.compile(r"(?m)^province = \d+\ncapital = \{[^\n]+\}")


def materialize(output):
    manifest = json.loads(MANIFEST.read_text(encoding="utf8"))
    base = Path(manifest["base"]).resolve()
    source = base.read_text(encoding="utf8")
    config = tomllib.loads(source)
    rules = (base.parent / config["rules_directory"]).resolve()
    profile = tomllib.loads((rules / config["settlement_start"]).read_text(encoding="utf8"))
    placements = PLACEMENT.findall(source)
    if len(placements) != len(config["settlements"]) or len(set(placements)) != 20:
        raise ValueError("expected 20 distinct settlement placements")
    folder = output / "scenarios"
    folder.mkdir(parents=True, exist_ok=True)
    records = []
    counts = {}
    for name, spec in manifest["variants"].items():
        other = spec["swap_with"]
        sites = placements.copy()
        sites[0], sites[other] = sites[other], sites[0]
        stock = dict(profile["materials"], wood=spec["wood"])
        materials = ", ".join(f"{key} = {value}" for key, value in stock.items())
        sites[0] += (f'\n[settlements.start]\npopulation = {spec["population"]}\n'
                     f'gold = {profile["gold"]}\nwarehouse_capacity = {profile["warehouse_capacity"]}\n'
                     f'materials = {{ {materials} }}')
        iterator = iter(sites)
        scenario = PLACEMENT.sub(lambda _: next(iterator), source)
        rel = Path(os.path.relpath(rules, folder)).as_posix()
        scenario = scenario.replace('rules_directory = ".."', f'rules_directory = "{rel}"', 1)
        path = folder / f"{name}.toml"
        path.write_text(scenario, encoding="utf8")
        split = spec["split"]
        index = counts.get(split, 0)
        counts[split] = index + 1
        records.append(dict(name=name, scenario=str(path), split=split, index=index,
                            world=batch.derive(manifest["seed"], split, index),
                            bots=batch.derive(manifest["seed"], split+"-bots", index),
                            scenario_sha256=sha256(path.read_bytes()).hexdigest()))
    return records


def camp_menu(obs, ctx):
    packet = policy_packet(obs, ctx, training_domains().space)
    packet.choose("construct")
    packet.choose("logging_camp")
    sites = packet.stage.options
    groups = packet.raw.construction_sites()
    data = describe(obs, "logging_camp", groups["logging_camp"], groups)
    return packet, sites, data


def opening(record):
    with batch.environment(batch.Plan(scenario=record["scenario"])) as env:
        state = env.reset(record["world"])
        contract = state.decision_contract
        obs = state.settlement_observations[0]
        if (len(state.settlement_observations), len(state.nation_observations), state.turn_limit) != (20, 5, 100):
            raise ValueError("unexpected continent size or episode length")
        ctx = DecisionContext(state.turn, 0, "settlement", state.settlement_action_types, record["bots"],
                              float("inf"), contract.command_limit, contract.settlements[0], contract.version)
        _, sites, data = camp_menu(obs, ctx)
        return dict(observation_sha256=batch.digest(obs), candidates_sha256=batch.digest(ctx.candidates),
                    population=obs["population"], wood=obs["inventory"]["stored"].get("Wood", 0),
                    province=obs["province_id"], raw_logging_sites=len(data),
                    legal_logging_sites=[dict(position=obs["territory"][i]["position"],
                                              productivity=data[i]["productivity"]) for i in sites])


class MenuCamp:
    """Issue a single accepted command per turn through the same reduced menus as the learner."""
    def decide(self, obs, ctx):
        if obs["turn"] == 0:
            packet, sites, data = camp_menu(obs, ctx)
            packet.choose(max(sites, key=lambda i: data[i]["productivity"]))
        elif obs["turn"] == 1:
            packet = policy_packet(obs, ctx, training_domains().space)
            packet.choose("set_building_workers")
            if packet.stage.parameter == "building_id":
                camp = next(b for b in obs["buildings"] if b["active"] and b["building_type"] == "logging_camp")
                packet.choose(camp["building_id"])
            if packet.stage.parameter != "workers":
                raise ValueError(f"unexpected staffing stage {packet.stage.parameter}")
            packet.choose(max(packet.stage.options))
        else:
            return dict(kind="abstain")
        return packet.choice()


def audit(record, output):
    name = record["name"]
    evidence = dict(**record, opening=opening(record), controls={})
    for policy in ("idle", "reference", "logging_camp"):
        result = control(policy, record["index"], 42, scenario=record["scenario"],
                         world=record["world"], bots=record["bots"], capture_camps=True,
                         agent_factory=MenuCamp if policy == "logging_camp" else None)
        turns = result.pop("turns")
        result["camp_completed_turn"] = next((r["turn"] for r in turns if r["active_camps"]), None)
        result["first_staffed_turn"] = next((r["turn"] for r in turns if r["camp_workers"]), None)
        result["first_production_turn"] = next((r["turn"] for r in turns if r["produced"].get("Wood", 0)), None)
        result["peak_camp_workers"] = max(r["camp_workers"] for r in turns)
        if result["opening"]["sha256"] != evidence["opening"]["observation_sha256"]:
            raise ValueError(f"{name}/{policy}: opening mismatch")
        (output / f"{name}-{policy}.jsonl").write_text("".join(json.dumps(r)+"\n" for r in turns), encoding="utf8")
        evidence["controls"][policy] = result
    product = evidence["controls"]["logging_camp"]
    if (product["welfare"] <= max(evidence["controls"][k]["welfare"] for k in ("idle", "reference"))
            or product["applied"] != 2 or product["rejected"] or product["fallbacks"]
            or product["wood_produced"] <= 0 or not product["peak_camp_workers"]):
        raise ValueError(f"{name}: production control failed")
    (output / f"{name}.json").write_text(json.dumps(evidence, indent=2), encoding="utf8")
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--variant", help="audit a single named variant")
    args = parser.parse_args()
    records = materialize(args.output)
    if args.variant and args.variant not in {r["name"] for r in records}:
        parser.error("unknown variant")
    if args.audit:
        evidence = []
        for record in records:
            if args.variant is None or record["name"] == args.variant:
                evidence.append(audit(record, args.output))
                print(record["name"], "verified", flush=True)
        if args.variant is None:
            tests = [r["opening"] for r in evidence if r["split"] == "test"]
            for field in ("observation_sha256", "candidates_sha256"):
                if len({r[field] for r in tests}) != len(tests):
                    raise ValueError(f"test openings collide on {field}")


if __name__ == "__main__":
    main()
