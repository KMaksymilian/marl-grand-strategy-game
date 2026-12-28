"""Two checkpointed episodes on the real bridge, same seeds and turn budget."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import psutil
from .batch import run
from ..policies.context import _snapshot


def measure(profile, backend):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        config = folder / "plan.json"
        config.write_text(json.dumps(dict(profile=profile, backend=backend, episodes=2,
                                          turns=5, eval_every=0, trace=True, seed=42)))
        root = folder / "episodes"
        _snapshot.cache_clear()
        run("train", root, config=config, until=1)
        run("resume", root)
        for line in (root / "episodes.jsonl").read_text().splitlines():
            row = json.loads(line)
            print(json.dumps(dict(profile=profile, device=row["device"], episode=row["episode"],
                                  stats=row["stats"], commands=row["commands"],
                                  counts=row["counts"], turns_per_s=row["turns_per_s"],
                                  rss=psutil.Process().memory_info().rss,
                                  cache=_snapshot.cache_info()._asdict())), flush=True)


if __name__ == "__main__":
    for backend in ("cpu", "cuda"):
        for profile in ("contextual", "economic_v2"):
            measure(profile, backend)
