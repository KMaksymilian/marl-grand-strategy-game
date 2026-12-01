import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from marl_env.experiment_jobs import WorkerSettings
from marl_env.experiment_protocol import load_protocol
from marl_env.experiment_training import train_series


_PROTOCOL = """
version = 1
horizon = 1
[seeds]
train = [10, 11]
validation = [20]
test = [30]
[training]
budget_steps = 8
seeds = [1, 2, 3]
[[scenarios]]
id = "test"
path = "scenario.toml"
[[strategies]]
id = "ippo"
kind = "checkpoint"
checkpoints = { 1 = "ippo1.pt", 2 = "ippo2.pt", 3 = "ippo3.pt" }
[[strategies]]
id = "mappo"
kind = "checkpoint"
checkpoints = { 1 = "mappo1.pt", 2 = "mappo2.pt", 3 = "mappo3.pt" }
"""


class TrainingSeriesTests(unittest.TestCase):
    def test_runs_concurrently_and_resumes_only_verified_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "scenario.toml").write_text("turn_limit = 1", encoding="utf-8")
            protocol_path = root / "experiment.toml"
            protocol_path.write_text(_PROTOCOL, encoding="utf-8")
            bridge = root / "stub-bridge"
            bridge.write_bytes(b"engine")
            protocol = load_protocol(protocol_path)
            rendezvous = Barrier(2, timeout=5)

            def fake_train(command, *, stdout, fail_one=False, **kwargs):
                def argument(flag):
                    return command[command.index(flag) + 1]

                algorithm, seed = argument("--algorithm"), argument("--seed")
                if fail_one and seed in ("1", "2") and algorithm == "ippo":
                    rendezvous.wait()
                if fail_one and seed == "2" and algorithm == "ippo":
                    raise subprocess.CalledProcessError(2, command)
                self.assertEqual(
                    [command[index + 1] for index, value in enumerate(command) if value == "--rollout-seed"],
                    ["10", "11"],
                )
                Path(argument("--checkpoint")).write_bytes(f"{algorithm}-{seed}".encode())
                Path(argument("--log")).write_text(
                    json.dumps({"event": "start", "device": "cuda:0", "torch_version": "test"}) + "\n",
                    encoding="utf-8",
                )
                stdout.write(b"done\n")

            settings = WorkerSettings(("cuda:0",), workers_per_device=2)
            with patch(
                "marl_env.experiment_training.run_subprocess",
                side_effect=lambda *args, **kwargs: fake_train(*args, fail_one=True, **kwargs),
            ) as worker:
                status = train_series(bridge, root / "results", protocol, settings, revision="test")
                self.assertEqual([row.status for row in status], [
                    "completed", "failed", "completed", "completed", "completed", "completed",
                ])
                self.assertEqual(worker.call_count, 6)
            self.assertFalse((root / "ippo2.pt").exists())
            (root / "mappo1.pt").write_bytes(b"corrupted")

            with patch("marl_env.experiment_training.run_subprocess", side_effect=fake_train) as worker:
                status = train_series(bridge, root / "results", protocol, settings, revision="test")
                self.assertEqual([row.status for row in status], [
                    "skipped", "completed", "skipped", "completed", "skipped", "skipped",
                ])
                self.assertEqual(worker.call_count, 2)

    def test_rejects_duplicate_or_ambiguous_device_assignments(self) -> None:
        for devices in (("cuda:0", "cuda:00"), ("auto", "cuda:1"), ("cuda", "cuda:1")):
            with self.subTest(devices=devices), self.assertRaises(ValueError):
                WorkerSettings(devices)


if __name__ == "__main__":
    unittest.main()
