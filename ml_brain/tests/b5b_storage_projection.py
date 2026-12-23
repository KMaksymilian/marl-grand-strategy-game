"""Exercise the actual Rust storage fixture and its Python projections in one invocation."""
import json
import os
from pathlib import Path
import subprocess
import unittest

from ml_brain import DecisionContext
from ml_brain.policies.context import provide
from ml_brain.policies.encoding.contextual import ContextEncoder
from ml_brain.policies.sequential import DomainConfig, build_packet


def storage(obs, materials, first):
    # This fixture exposes just the storage command, using the full standard material order.
    command = "set_storage_order"
    context = DecisionContext(
        obs["turn"], obs["settlement_id"], "settlement", (command,), 0, float("inf"),
        command_limit=1, decision_contract_version=3,
        candidates={"construct": [], "construction_limits": {},
                    "actions": {command: [[{"name": "resource", "values": materials}]]}},
    )

    def choose(state):
        stage = state.head.stage
        if stage.parameter == "type":
            value = command
        elif stage.parameter == "resource" and first in stage.options:
            value = first
        else:
            value = stage.options[0]
        return state.head.valid_indices[stage.options.index(value)]

    packet, trace = build_packet(obs, context, None, choose, domains=DomainConfig())
    head = next(d.state for d in trace if d.state.head.stage.parameter == "resource")
    return head, packet["actions"][0]["order"]


class StorageProjection(unittest.TestCase):
    def test_storage_order_context_and_outcome(self):
        run = subprocess.run(
            ["cargo", "test", "--offline", "-p", "simulation_core", "--test",
             "b5b_storage_tests", "priority_matters", "--", "--nocapture"],
            cwd=Path(__file__).resolve().parents[2], env=dict(os.environ, B5B_STORAGE_SNAPSHOTS="1"),
            stdout=subprocess.PIPE, text=True, check=True,
        )
        samples = {}
        decoder = json.JSONDecoder()
        for line in run.stdout.splitlines():
            if line.startswith("B5B "):
                _, size, first, payload = line.split(" ", 3)
                opening, end = decoder.raw_decode(payload)
                after = json.loads(payload[end:])
                materials = opening["inventory"]["storage_order"]
                state, order = storage(opening, materials, first.title())
                self.assertEqual(order, after["inventory"]["storage_order"])
                samples[int(size), first] = state, storage(after, materials, first.title())[0]

        self.assertEqual(len(samples), 4)
        free, _ = samples[37, "bread"]
        scarce, saved = samples[18, "bread"]
        other, lost = samples[18, "stone"]
        self.assertEqual(provide(scarce), provide(other))
        self.assertGreater(provide(lost)["features"]["loss.Bread"], 0)
        self.assertEqual(provide(saved)["features"]["loss.Bread"], 0)
        for profile in ("enriched", "contextual", "relative", "partitioned"):
            with self.subTest(profile=profile):
                encoder = ContextEncoder(free, profile)
                self.assertNotEqual(encoder.state(free), encoder.state(scarce))
                self.assertEqual(encoder.state(scarce), encoder.state(other))
                self.assertNotEqual(encoder.state(lost), encoder.state(saved))
                self.assertEqual(len(set(encoder.legal(scarce))), len(scarce.head.valid_indices))
