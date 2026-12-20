"""Frozen EVAL-01 design and preflight: validate disjoint seeds and geometry.

This never chooses an action on a sealed test map. It only opens Rust V3 worlds.
"""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from ..environment import DualRoleEnvironment

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "docs/rl/evaluation-config.json"
SPLITS = ("train", "calibration", "validation", "test")
PROFILES = {
    "reference100": (100, "scenarios/continental-training.toml"),
    "thesis500": (500, "scenarios/continental-evaluation.toml"),
}
SUCCESS_V1 = dict(mean_g=0.5, mean_n=0.8, final_p=0.8, critical_deficit_rate=0.2)


def validate(config):
    if set(config["profiles"]) != set(PROFILES):
        raise ValueError("expected exactly reference100 and thesis500 profiles")
    if (config["contract"], config["command_limit"]) != (3, 5):
        raise ValueError("expected V3 with five commands per actor")
    seeds, target = config["training_seeds"], config["target_training_seeds"]
    if (len(seeds) < 3 or len(set(seeds)) != len(seeds) or len(target) < 5
            or len(set(target)) != len(target) or not set(seeds) <= set(target)
            or any(type(seed) is not int or seed < 0 for seed in (*seeds, *target))):
        raise ValueError("expected at least three unique training seeds and five target seeds")
    if sorted(config["rotations"]) != list(range(5)):
        raise ValueError("expected exactly five unique rotations")
    namespaces = config["seed_namespaces"]
    if set(namespaces) != {"training", "calibration", "validation", "test"} or len(set(namespaces.values())) != 4:
        raise ValueError("expected disjoint RNG namespaces")
    if (config["success"] != SUCCESS_V1 or config["primary"] != "mean_n"
            or config["selection"] != ["success", "mean_n", "earliest"]
            or config["minimum_practical_delta"] != 0.05
            or config["safeguards"] != dict(population_ratio_min_delta=-0.05,
                                           critical_deficit_rate_max_delta=0.05, survival_min_delta=0)):
        raise ValueError("preregistered metrics or thresholds changed")
    budget = config["budget"]
    if (budget["episodes"] < 1 or budget["candidate_limits"] != [5, 9]
            or not budget["validation_checkpoints"] or any(
                not 1 <= checkpoint <= budget["episodes"] for checkpoint in budget["validation_checkpoints"])
            or len(set(budget["validation_checkpoints"])) != len(budget["validation_checkpoints"])):
        raise ValueError("invalid candidate or checkpoint budget")
    seen_seeds, seen_geometry = set(), set()
    historical = set(config["historical_maps"])
    historical_geometry = set(config["historical_geometry"].values())
    for name, profile in config["profiles"].items():
        if (profile["horizon"], profile["scenario"]) != PROFILES[name]:
            raise ValueError("scenario horizon or profile mismatch")
        scenario = tomllib.loads((ROOT / profile["scenario"]).read_text(encoding="utf-8"))
        if scenario["turn_limit"] != profile["horizon"]:
            raise ValueError("scenario horizon mismatch")
        maps = profile["maps"]
        if set(maps) != set(SPLITS) or any(not maps[name] for name in SPLITS):
            raise ValueError("missing map split")
        for split in SPLITS:
            for row in maps[split]:
                seed, digest = row["seed"], row["geometry"]
                if seed in seen_seeds or digest in seen_geometry:
                    raise ValueError("duplicate or overlapping map seeds/geometries")
                if split == "test" and (seed in historical or digest in historical_geometry):
                    raise ValueError("historical map in sealed test")
                if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                    raise ValueError("invalid map hash")
                seen_seeds.add(seed)
                seen_geometry.add(digest)
    if len(config["profiles"]["thesis500"]["maps"]["test"]) < 20:
        raise ValueError("US-07 requires at least 20 held-out maps")


def load(path=CONFIG):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    validate(config)
    return config


def opening_hash(binary, scenario, seed, horizon):
    """Use a generated scenario with only the map seed replaced; Rust validates capitals."""
    source = scenario.read_text(encoding="utf-8")
    source = source.replace("seed = 2114", f"seed = {seed}").replace(
        'rules_directory = ".."', f'rules_directory = "{scenario.parents[1].as_posix()}"')
    if tomllib.loads(source)["map"]["seed"] != seed:
        raise ValueError("unexpected map configuration")
    with TemporaryDirectory() as directory:
        path = Path(directory) / scenario.name
        path.write_text(source, encoding="utf-8")
        with DualRoleEnvironment(binary, path, command_limit=5, decision_contract_version=3) as engine:
            state = engine.reset(2026)
            if (state.turn, state.turn_limit, len(state.nation_observations),
                    len(state.settlement_observations)) != (0, horizon, 5, 20) or any(
                    len(n["settlements"]) != 4 for n in state.nation_observations.values()):
                raise ValueError("unexpected profile opening")
            tiles = sorted((s["province_id"], t["position"]["x"], t["position"]["y"],
                            t["elevation"], t["moisture"], t["coastal"])
                           for s in state.settlement_observations.values() for t in s["territory"])
            return sha256(json.dumps(tiles).encode()).hexdigest()


def preflight(binary, config):
    validate(config)
    for profile in config["profiles"].values():
        for rows in profile["maps"].values():
            for row in rows:
                observed = opening_hash(binary, ROOT / profile["scenario"], row["seed"], profile["horizon"])
                if observed != row["geometry"]:
                    raise ValueError(f"geometry mismatch for seed {row['seed']}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path("target/release/simulation_bridge.exe"))
    args = parser.parse_args()
    preflight(args.binary, load())
    print("EVAL-01: all preregistered openings verified by Rust V3")
