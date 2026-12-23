"""Real-bridge M4 restart and opt-in audit of saved stage A models."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from ml_brain.scripts import batch
from ml_brain.scripts.b5b_matrix import PROFILES


def logical(path):
    return [(row["episode"], row["mode"], row["seed"], row["policy_seed"],
             row["digest"], row["welfare_end"], row["discounted_return"])
            for row in map(json.loads, path.read_text().splitlines())]


def canonical(root):
    # Validate file digests and model invariants before dropping execution metadata.
    state, _ = batch.read(root, importing=True)
    data = json.loads((root / f"cp-{state['episode']}" / "model.json").read_text())
    for key in ("backend", "device"):
        del data["config"][key]
    del data["numeric"]["backend"], data["digest"]
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(), data


@unittest.skipUnless(os.getenv("B5B_STAGE_A"), "set B5B_STAGE_A to the completed matrix A folder")
class StageATest(unittest.TestCase):
    def test_all_backend_artifacts(self):
        for profile in PROFILES:
            with self.subTest(profile=profile):
                hashes, logs = [], []
                for backend in ("python", "cpu", "cuda"):
                    root = Path(os.environ["B5B_STAGE_A"]) / f"{profile}-v999-s42-{backend}"
                    digest, data = canonical(root)
                    hashes.append(digest)
                    logs.append(logical(root / "episodes.jsonl"))
                    self.assertEqual(len(logs[-1]), 4)
                print(profile, digest, data["updates"], len(data["nodes"]), flush=True)
                self.assertEqual(len(set(hashes)), 1)
                self.assertEqual(logs[0], logs[1])
                self.assertEqual(logs[0], logs[2])


@unittest.skipUnless(Path(os.getenv("SIMULATION_BRIDGE", "target/debug/simulation_bridge.exe")).is_file(),
                     "build simulation_bridge")
class PartitionRestartTest(unittest.TestCase):
    def test_resume_eval_and_schema(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            cfg = path / "plan.json"
            cfg.write_text(json.dumps(dict(profile="partitioned", episodes=3, turns=4,
                                           validation=1, eval_every=1, checkpoint_every=1,
                                           backend=os.getenv("B5B_BACKEND", "python"),
                                           trace=True, validation_seed=42, seed=43)))
            uninterrupted, split = path / "full", path / "split"
            batch.run("train", uninterrupted, cfg)
            batch.run("train", split, cfg, until=1)
            before = {p: p.read_bytes() for p in split.rglob("*") if p.is_file()}
            frozen = Path(batch.run("eval", split))
            self.assertEqual(before, {p: p.read_bytes() for p in before})
            self.assertEqual(logical(frozen), logical(split / "episodes.jsonl")[-1:])
            row = json.loads(frozen.read_text())
            self.assertEqual(row["initial"], row["final"])
            self.assertEqual(row["initial"]["epsilon"], 0.)
            subprocess.run([sys.executable, "-m", "ml_brain.scripts.batch", "resume", str(split)],
                           check=True)
            a, b = batch.read(uninterrupted)[0], batch.read(split)[0]
            self.assertEqual(a["model_hash"], b["model_hash"])
            self.assertEqual(logical(uninterrupted / "episodes.jsonl"), logical(split / "episodes.jsonl"))
            self.assertGreater(a["updates"], 0)
            print("restart", a["model_hash"], a["updates"], a["counters"]["categories"])
            manifest = split / "cp-3" / "manifest.json"
            data = json.loads(manifest.read_text())
            data.pop("digest")
            data["identity"]["schema"] = "obsolete-schema"
            data["digest"] = batch.digest(data)
            manifest.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "experiment contract changed"):
                batch.run("resume", split)
