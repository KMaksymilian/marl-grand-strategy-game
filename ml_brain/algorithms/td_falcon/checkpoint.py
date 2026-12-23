"""Versioned JSON snapshots. Digest detects accidental corruption."""
import json
from dataclasses import asdict, fields, replace
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from .art import Category, Config, number, vector
from .model import TDFalcon


def _digest(data: dict) -> str:
    return sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def save(model: TDFalcon, path: Path, *, layout=None) -> None:
    data = dict(version=1, config=asdict(model.config), mode=model.mode.value,
                nodes=[asdict(n) for n in model._nodes], rng=model._rng.getstate(),
                updates=model._updates, rejected=model._rejected, choices=model._choices,
                explored=model._explored, error=model._error)
    data["numeric"] = dict(dtype="float64", representation=1,
                           backend=model._memory.device.type if model._memory else "python")
    if layout is not None:
        data["layout"] = layout
    data["digest"] = _digest(data)
    with NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
    try:
        tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load(path: Path) -> TDFalcon:
    return _restore(path, importing=False)[1]


def read_weights(path: Path) -> tuple[Config, TDFalcon]:
    """Validate source metadata on the host. For fine-tuning only, never resume."""
    return _restore(path, importing=True)


def _restore(path: Path, *, importing: bool, layout=None) -> tuple[Config, TDFalcon]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.pop("digest") != _digest(data) or data["version"] != 1:
            raise ValueError("invalid digest or version")
        if data.get("layout") != layout:
            raise ValueError("incompatible memory layout")
        if "numeric" not in data:
            data["config"].setdefault("backend", "python")
            data["config"].setdefault("device", None)
        if set(data["config"]) != {f.name for f in fields(Config)}:
            raise ValueError("incomplete config")
        c = Config(**data["config"])
        backend = data.get("numeric", {}).get("backend", "python")
        allowed = ("cpu", "cuda") if c.backend == "auto" else (c.backend,)
        if backend not in allowed or ("numeric" in data and data["numeric"] != dict(
                dtype="float64", representation=1, backend=backend)):
            raise ValueError("incompatible numeric backend")
        target = replace(c, backend="python", device=None) if importing else c
        model = TDFalcon(target, data["mode"])
        if not importing and backend != (model._memory.device.type if model._memory else "python"):
            raise ValueError("incompatible numeric backend")
        for row in data["nodes"]:
            s = vector(row["state"], 2*c.state_dim)
            a = vector(row["action"], 2*c.action_dim)
            v = vector(row["value"], 2)
            if v[1] != 1-v[0]:
                raise ValueError("invalid Q pair")
            for weights, dim in ((s, c.state_dim), (a, c.action_dim)):
                if any(x+y > 1+1e-14 for x, y in zip(weights, weights[dim:])):
                    raise ValueError("invalid ART prototype")
            model._nodes.append(Category(s, a, v))
        version, state, gaussian = data["rng"]
        if version != 3 or gaussian is not None:
            raise ValueError("invalid random state")
        model._rng.setstate((version, tuple(state), gaussian))
        for key in ("updates", "rejected", "choices", "explored"):
            if type(data[key]) is not int or data[key] < 0:
                raise ValueError("invalid counter")
        model._updates, model._rejected = data["updates"], data["rejected"]
        model._choices, model._explored = data["choices"], data["explored"]
        model._error = number(data["error"])
        if (model._updates < len(model._nodes) or bool(model._updates) != bool(model._nodes)
                or model._explored > model._choices or not 0 <= model._error <= model._updates):
            raise ValueError("inconsistent counters")
        return c, model
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, IndexError) as exc:
        raise ValueError("invalid TD-FALCON checkpoint") from exc
