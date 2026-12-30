"""Offline by default. Connection, live, settlement, nation and --role opt into paid TypeSafe calls."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from ..__main__ import main as brains
from ml_brain.backends.jev_config import require_api_key
from . import episode_usage, ml_brains_provider_probe


ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "scenarios/experiments/ml-brains-jev-smoke.toml"


def select_nation(config):
    """Move the model to nation 0 before normal assignment and backend validation."""
    config["variant"] = "jev-nation-smoke"
    model = config["agents"].pop("jev_settlement")
    config["agents"]["jev_nation"] = dict(model, role="nation")
    assignment = config["assignment"]
    assignment["nation"] = {entity: "jev_nation" for entity in assignment.pop("settlement")}


def _bridge(env):
    if "SIMULATION_BRIDGE" in env:
        binary = Path(env["SIMULATION_BRIDGE"])
    else:
        subprocess.run(["cargo", "build", "--release", "--bin", "simulation_bridge"], env=env, check=True)
        name = "simulation_bridge.exe" if os.name == "nt" else "simulation_bridge"
        binary = Path(env.get("CARGO_TARGET_DIR", "target")) / "release" / name
    if not binary.is_file():
        raise ValueError("Missing simulation_bridge. Check SIMULATION_BRIDGE or CARGO_TARGET_DIR.")
    return str(binary.resolve())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", nargs="?", type=str.lower,
                        choices=("offline", "connection", "live", "settlement", "nation"))
    parser.add_argument("--role", type=str.lower, choices=("settlement", "nation"),
                        help="Run a paid episode (live defaults to settlement).")
    args = parser.parse_args(argv)
    if args.role and args.mode not in (None, "live"):
        parser.error("--role can only be used alone or with live")
    mode = args.role or ("settlement" if args.mode == "live" else args.mode or "offline")
    if mode == "connection":
        return ml_brains_provider_probe.main(["--provider", "jev"])
    if Path.cwd() != ROOT:
        parser.error("Run from the repository root.")
    env = os.environ.copy()
    env.pop("TYPESAFE_API_KEY", None)
    try:
        if mode != "offline":
            require_api_key()
        bridge = _bridge(env)
        if mode == "offline":
            env["SIMULATION_BRIDGE"] = bridge
            return subprocess.run(
                [sys.executable, "-m", "unittest", "discover", "-s", "ml_brain/tests"], env=env,
            ).returncode

        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, env=env).strip()
        variant = "jev-smoke" if mode == "settlement" else "jev-nation-smoke"
        output = Path(".local/experiments/agent-infrastructure/smoke") / f"{variant}-{uuid4().hex}"
        print(f"Episode directory: {output}", flush=True)
        status = brains(["run", str(CONFIG), "--bridge", bridge, "--output", str(output),
                         "--revision", revision], configure_run=select_nation if mode == "nation" else None)
        if status:
            return status
        report = episode_usage.summarize([output])
        print(json.dumps(report, indent=2, allow_nan=False))
        # A complete Rust episode can still contain fallback decisions.
        if (report["errors"] or report["timeouts"] or report["turns"] != 4
                or report["decisions"] != 4 or not 1 <= report["requests"] <= 40):
            print("Check Jev errors, timeouts and decision counts in turns.jsonl.", file=sys.stderr)
            return 1
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
