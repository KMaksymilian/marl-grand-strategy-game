"""Probe exactly one real model decision for each role on a Rust reset."""

import argparse
import json
from dataclasses import asdict
from math import isfinite
from pathlib import Path
from time import monotonic

from marl_env.brains import (
    AssignmentPolicy, DecisionContext, DualRoleEnvironment, ModelBackend,
    ModelReply, NationModelAgent, SettlementModelAgent,
)
from marl_env.brains.agents import BackendError
from marl_env.brains.codec import InvalidChoiceError, PROMPT_VERSION


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios/ml-brains-smoke.toml"
SCENARIO_SEED = 2026
POLICY_SEED = 17


def probe(backend: ModelBackend, bridge: Path, timeout: float) -> dict:
    with DualRoleEnvironment(bridge, SCENARIO) as environment:
        opening = environment.reset(seed=SCENARIO_SEED)
    nation_id = min(opening.nation_observations)
    settlement_id = min(opening.settlement_observations)
    assignments = AssignmentPolicy(nation={nation_id: "probe"}, settlement={settlement_id: "probe"})
    agents = {"nation": NationModelAgent(backend), "settlement": SettlementModelAgent(backend)}
    rows = []
    for binding in assignments.resolve(opening, POLICY_SEED):
        role = binding.role
        response: list[ModelReply] = []
        choice = None
        started = monotonic()
        context = DecisionContext(
            opening.turn, binding.entity_id, role, getattr(opening, f"{role}_action_types"),
            binding.policy_seed, started + timeout,
        )
        observation = getattr(opening, f"{role}_observations")[binding.entity_id]
        try:
            choice = agents[role].decide(observation, context, on_reply=response.append)
            status = "ok"
        except TimeoutError:
            status = "timeout"
        except InvalidChoiceError:
            status = "invalid_output"
        except BackendError:
            status = "backend_error"
        reply = response[0] if response else None
        row = {
            "role": role, "actor_id": binding.entity_id, "status": status,
            "choice_kind": choice["kind"] if choice is not None else None,
            "wall_s": monotonic() - started,
            "provider_status": reply.status if reply is not None else None,
            "model": reply.model if reply is not None else None,
            "input_tokens": reply.input_tokens if reply is not None else None,
            "output_tokens": reply.output_tokens if reply is not None else None,
        }
        measurement = getattr(backend, "last_measurement", None)
        if measurement is not None:
            row["measurement"] = asdict(measurement)
        rows.append(row)
    return {
        "backend": asdict(backend.identity()),
        "scenario": SCENARIO.relative_to(ROOT).as_posix(),
        "scenario_seed": SCENARIO_SEED, "policy_seed": POLICY_SEED,
        "prompt_version": PROMPT_VERSION, "deadline_s": timeout, "roles": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("falcon", "openai"))
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--deadline-s", required=True, type=float)
    parser.add_argument("--max-output-tokens", type=int, default=512)
    parser.add_argument("--model")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--dtype", choices=("bfloat16", "float16", "float32"), default="bfloat16")
    args = parser.parse_args()
    if not isfinite(args.deadline_s) or args.deadline_s <= 0:
        parser.error("--deadline-s must be positive and finite")
    if args.provider == "falcon":
        from marl_env.brains.backends.falcon import FalconBackend

        backend = FalconBackend(
            device=args.device, dtype=args.dtype, max_new_tokens=args.max_output_tokens,
            local_files_only=True,
        )
    else:
        from marl_env.brains.backends.openai import OpenAIBackend

        if not args.model:
            parser.error("--model is required for OpenAI")
        try:
            backend = OpenAIBackend(model=args.model, max_output_tokens=args.max_output_tokens)
        except ValueError as error:
            parser.error(str(error))
    try:
        report = probe(backend, args.bridge, args.deadline_s)
    finally:
        backend.close()
    print(json.dumps(report, indent=2, allow_nan=False))
    accepted = all(
        role["status"] == "ok" and role["model"] is not None
        and role["input_tokens"] is not None and role["output_tokens"] is not None
        and (args.provider != "falcon" or "measurement" in role)
        for role in report["roles"]
    )
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
