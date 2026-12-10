"""Inventory and isolate the TOML inputs used by the headless scenario loader."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any


RULE_GROUPS = {
    "buildings.toml": "construction",
    "configuration.toml": "capacity",
    "decrees.toml": "decrees",
    "diplomacy.toml": "diplomacy",
    "resources.toml": "deposits",
    "settlement_happiness.toml": "population",
    "settlement_needs.toml": "population",
    "units.toml": "military",
}

INTERACTIVE_EXCLUSIONS = {
    "deposit_colors.toml": "rendering palette consumed by the interactive app",
    "settlement_start.toml": "interactive opening defaults; scenarios embed their opening values",
}

ParameterPath = tuple[str | int, ...]
ParameterValue = int | float | bool


@dataclass(frozen=True)
class Parameter:
    file: str
    path: ParameterPath
    value: Any
    group: str
    bounds: tuple[ParameterValue, ParameterValue] | None
    exclusion: str | None

    @property
    def key(self) -> str:
        # JSON preserves array indexes and avoids ambiguity when TOML keys contain dots.
        return f"{self.file}:{json.dumps(self.path, separators=(',', ':'))}"


def _read_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as source:
        return tomllib.load(source)


def _leaves(value: Any, path: ParameterPath = ()) -> Iterator[tuple[ParameterPath, Any]]:
    if isinstance(value, dict) and value:
        for key in sorted(value):
            yield from _leaves(value[key], (*path, key))
    elif isinstance(value, list) and value:
        for index, item in enumerate(value):
            yield from _leaves(item, (*path, index))
    else:
        yield path, value


def _bounds(
    value: int | float, ceiling: int | float | None = None
) -> tuple[int | float, int | float]:
    if isinstance(value, int):
        span = max(1, abs(value) // 4)
        lower = max(1, value - span) if value > 0 else value - span
        upper = min(-1, value + span) if value < 0 else value + span
        if value == 0:
            lower = 0
    else:
        lower, upper = sorted((value * 0.75, value * 1.25))
    return lower, min(upper, ceiling) if ceiling is not None else upper


def _classify(
    file: str, path: ParameterPath, value: Any, *, scenario: bool = False
) -> Parameter:
    group = RULE_GROUPS.get(file, "opening" if scenario else "configuration")
    field = path[-1] if path else None
    bounds = None
    exclusion = INTERACTIVE_EXCLUSIONS.get(file)

    opening_quantity = len(path) >= 3 and (
        path[2] == "start" or (len(path) == 3 and field in {"gold", "nation_starting_gold"})
    )
    if scenario and not (path[:1] == ("settlements",) and opening_quantity):
        exclusion = "fixed experiment input or scenario structure"
    if file == "settlement_needs.toml" and path == ("tiers", 0, "min_population") and value == 1:
        exclusion = "keep basic needs active for every inhabited settlement"
    if file == "settlement_happiness.toml" and field == "minimum_happiness" and value == 0:
        exclusion = "happiness bands must cover the zero endpoint"
    if file == "settlement_happiness.toml" and field == "population_change_basis_points" and value == 0:
        exclusion = "keep the neutral population growth band"
    if field == "tier" or ("tiers" in path and file == "decrees.toml"):
        exclusion = "catalog classification or decree selector tied to resource and building tiers"
    if "site_requirements" in path:
        exclusion = "building placement predicate"
    if file == "buildings.toml":
        if "recipes" in path or "max_workers" in path or "biome_efficiencies" in path:
            group = "production"
        elif field in {"base_amount", "per_worker_amount"}:
            group = "capacity"
    if file == "configuration.toml":
        if "trade_limits" in path:
            group = "trade"
        elif "building_productivity" in path:
            group = "production"

    if exclusion is None:
        if type(value) is bool and field == "instant_recruitment":
            bounds = (False, True)
        elif type(value) not in (int, float):
            exclusion = "identifier, label, reference, or configuration structure"
        elif not math.isfinite(value):
            exclusion = "nonfinite numeric value"
        elif value == 0 and field in {"max_workers", "per_worker_amount", "defense"}:
            exclusion = "preserve a disabled worker contribution or unit capability"
        elif value == 0 and "tariffs" in path:
            bounds = (0.0, 0.05)
        else:
            ceiling = None
            if "probabilities" in path or "biome_efficiencies" in path or field in {
                "minimum_happiness", "tax_neutral_percentage_points", "extra_slot_happiness"
            }:
                ceiling = 100
            elif (file == "diplomacy.toml" and "tariffs" in path) or field in {
                "conscription_share", "garrison_share", "loser_unit_losses",
                "strength_variance", "wall_bonus_reduction",
            }:
                ceiling = 1.0
            bounds = _bounds(value, ceiling)
            if bounds[0] == bounds[1]:
                bounds = None
                exclusion = "no adjustable range within the conservative search limits"
    return Parameter(file, path, value, group, bounds, exclusion)


def inventory(rules_directory: Path) -> tuple[Parameter, ...]:
    """Include every leaf in loaded rules and any adjacent interactive rule files."""
    directory = Path(rules_directory)
    paths = [directory / name for name in RULE_GROUPS]
    paths.extend(directory / name for name in INTERACTIVE_EXCLUSIONS if (directory / name).is_file())
    return tuple(
        _classify(path.name, key, value)
        for path in sorted(paths)
        for key, value in _leaves(_read_toml(path))
    )


def scenario_inventory(path: Path) -> tuple[Parameter, ...]:
    """Record authored map and roster inputs and expose adjustable starting quantities."""
    path = Path(path)
    return tuple(
        _classify(path.name, key, value, scenario=True)
        for key, value in _leaves(_read_toml(path))
    )


def inventory_payload(parameters: tuple[Parameter, ...]) -> list[dict[str, Any]]:
    return [
        {
            "key": item.key,
            "file": item.file,
            "path": list(item.path),
            "value": (
                item.value.isoformat() if isinstance(item.value, (date, time))
                else repr(item.value) if type(item.value) is float and not math.isfinite(item.value)
                else item.value
            ),
            "type": type(item.value).__name__,
            "group": item.group,
            "bounds": item.bounds,
            "exclusion": item.exclusion,
        }
        for item in parameters
    ]


def rules_digest(directory: Path) -> str:
    """Fingerprint exactly the rule files loaded by the Rust scenario."""
    digest = hashlib.sha256()
    for name in RULE_GROUPS:
        payload = (Path(directory) / name).read_bytes()
        digest.update(name.encode("ascii") + b"\0")
        digest.update(hashlib.sha256(payload).digest())
    return digest.hexdigest()


def _quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def _encode(value: Any) -> str:
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_quote(key)} = {_encode(item)}" for key, item in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(_encode(item) for item in value) + "]"
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (date, time)):
        return value.isoformat()
    return repr(value)


def write_toml(path: Path, data: Mapping[str, Any]) -> None:
    """Create a TOML file without third-party serializers."""
    text = "".join(f"{_quote(key)} = {_encode(value)}\n" for key, value in data.items())
    with Path(path).open("x", encoding="utf-8", newline="\n") as snapshot:
        snapshot.write(text)


def _apply(
    documents: Mapping[str, dict[str, Any]],
    parameters: tuple[Parameter, ...],
    overrides: Mapping[str, ParameterValue],
) -> set[str]:
    by_key = {parameter.key: parameter for parameter in parameters}
    changed = set()
    for key, value in overrides.items():
        parameter = by_key.get(key)
        if parameter is None:
            raise ValueError(f"Unknown parameter: {key}")
        if parameter.bounds is None:
            raise ValueError(f"Excluded parameter {key}: {parameter.exclusion}")
        lower, upper = parameter.bounds
        if type(value) is not type(parameter.value) or not lower <= value <= upper:
            raise ValueError(f"Expected {type(parameter.value).__name__} in [{lower}, {upper}] for {key}")
        table = documents[parameter.file]
        for part in parameter.path[:-1]:
            table = table[part]
        table[parameter.path[-1]] = value
        changed.add(parameter.file)
    return changed


def _validate_relations(documents: Mapping[str, dict[str, Any]], changed: set[str]) -> None:
    if "configuration.toml" in changed:
        productivity = documents["configuration.toml"]["economy"]["building_productivity"]
        if productivity["full_productivity_cost"] >= productivity["zero_productivity_cost"]:
            raise ValueError("Full productivity cutoff must be below the zero productivity cutoff")
    if "decrees.toml" in changed:
        rules = documents["decrees.toml"]["rules"]
        if rules["base_slots"] > rules["max_slots"]:
            raise ValueError("Base decree slots must not exceed the maximum")
    if "units.toml" in changed:
        rules = documents["units.toml"]["rules"]
        if rules["initial_morale"] > rules["max_morale"]:
            raise ValueError("Initial morale must not exceed maximum morale")
    if "diplomacy.toml" in changed:
        tariffs = documents["diplomacy.toml"]["tariffs"]
        if not tariffs["alliance"] <= tariffs["trade_agreement"] <= tariffs["neutral"]:
            raise ValueError("Tariffs must keep the trade advantages of diplomacy")
    for file, collection, key in (
        ("settlement_needs.toml", "tiers", "min_population"),
        ("settlement_happiness.toml", "bands", "minimum_happiness"),
    ):
        if file in changed:
            thresholds = [item[key] for item in documents[file][collection]]
            if thresholds != sorted(set(thresholds)):
                raise ValueError(f"{file} thresholds must be strictly increasing")


def materialize_rules(
    source: Path, destination: Path, overrides: Mapping[str, ParameterValue]
) -> Path:
    """Publish a fresh isolated snapshot after checking the entire override set."""
    source, destination = Path(source), Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    names = [name for name in (*RULE_GROUPS, *INTERACTIVE_EXCLUSIONS) if (source / name).is_file()]
    documents = {name: _read_toml(source / name) for name in names}
    missing = RULE_GROUPS.keys() - documents.keys()
    if missing:
        raise FileNotFoundError(f"Missing rule files in {source}: {', '.join(sorted(missing))}")
    parameters = tuple(
        _classify(name, key, value)
        for name, document in documents.items()
        for key, value in _leaves(document)
    )
    changed = _apply(documents, parameters, overrides)
    _validate_relations(documents, changed)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        snapshot = Path(temp) / "rules"
        snapshot.mkdir()
        for name, document in documents.items():
            if name in changed:
                write_toml(snapshot / name, document)
            else:
                shutil.copyfile(source / name, snapshot / name)
        snapshot.rename(destination)
    return destination


def materialize_scenario(
    source: Path, destination: Path, rules_directory: Path,
    overrides: Mapping[str, ParameterValue] | None = None,
    *, turn_limit: int | None = None,
) -> Path:
    """Create an independent scenario pointing to one experiment's rules."""
    source, destination = Path(source), Path(destination)
    data = _read_toml(source)
    if overrides:
        parameters = tuple(
            _classify(source.name, key, value, scenario=True)
            for key, value in _leaves(data)
        )
        _apply({source.name: data}, parameters, overrides)
    if turn_limit is not None:
        if type(turn_limit) is not int or turn_limit <= 0 or turn_limit >= 2**63:
            raise ValueError("Scenario turn_limit must be a positive TOML integer")
        data["turn_limit"] = turn_limit
    data["rules_directory"] = Path(rules_directory).resolve().as_posix()
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_toml(destination, data)
    return destination
