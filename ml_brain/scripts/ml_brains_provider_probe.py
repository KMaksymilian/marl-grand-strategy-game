"""Probe one model decision for each role on a V3 Rust opening."""

import argparse
import json
from dataclasses import asdict
from math import isfinite
from pathlib import Path
from time import monotonic

from ml_brain import (
    AssignmentPolicy, DecisionContext, DualRoleEnvironment, ModelBackend,
    ModelReply, NationModelAgent, SettlementModelAgent,
)
from ml_brain.backends.base import CandidateModelBackend
from ml_brain.policies.agents import BackendError
from ml_brain.policies.assignment import AgentBinding
from ml_brain.policies.codec import InvalidChoiceError, PROMPT_VERSION
from ml_brain.contracts import DECISION_CONTRACT_VERSION, DEFAULT_COMMAND_LIMIT, DecisionContract, TurnState


ROOT = Path(__file__).resolve().parents[2]
SCENARIO = ROOT / "scenarios/ml-brains-smoke.toml"
SCENARIO_SEED = 2026
POLICY_SEED = 17


def probe(
    backend: ModelBackend | CandidateModelBackend, bridge: Path, timeout: float, *,
    command_limit: int = DEFAULT_COMMAND_LIMIT,
) -> dict:
    """Run one decision per role from a fixed-seed opening and report provider usage."""
    with DualRoleEnvironment(
        bridge, SCENARIO, command_limit=command_limit, decision_contract_version=DECISION_CONTRACT_VERSION,
    ) as environment:
        opening = environment.reset(seed=SCENARIO_SEED)
    contract = opening.decision_contract
    if contract is None:
        raise ValueError("provider probe requires a V3 opening")
    # The smoke scenario gives both of these actors available commands at opening.
    nation_id = min(opening.nation_observations)
    settlement_id = min(opening.settlement_observations)
    assignments = AssignmentPolicy(nation={nation_id: "probe"}, settlement={settlement_id: "probe"})
    agents = {"nation": NationModelAgent(backend), "settlement": SettlementModelAgent(backend)}
    rows = [
        _probe_role(agents[binding.role], backend, opening, contract, binding, timeout)
        for binding in assignments.resolve(opening, POLICY_SEED)
    ]
    return {
        "backend": asdict(backend.identity()),
        "scenario": SCENARIO.relative_to(ROOT).as_posix(),
        "scenario_seed": SCENARIO_SEED, "policy_seed": POLICY_SEED,
        "prompt_version": PROMPT_VERSION, "deadline_s": timeout, "roles": rows,
        "decision_contract": {"version": contract.version, "command_limit": contract.command_limit},
    }


def _probe_role(
    agent: NationModelAgent | SettlementModelAgent, backend: ModelBackend | CandidateModelBackend,
    opening: TurnState, contract: DecisionContract, binding: AgentBinding, timeout: float,
) -> dict:
    """Time one role's decision in seconds and record the provider's input and output token counts."""
    role = binding.role
    response: list[ModelReply] = []
    choice = None
    started = monotonic()
    candidates = contract.nations if role == "nation" else contract.settlements
    context = DecisionContext(
        opening.turn, binding.entity_id, role, getattr(opening, f"{role}_action_types"),
        binding.policy_seed, started + timeout,
        command_limit=contract.command_limit, candidates=candidates[binding.entity_id],
        decision_contract_version=contract.version,
    )
    observation = getattr(opening, f"{role}_observations")[binding.entity_id]
    try:
        choice = agent.decide(observation, context, on_reply=response.append)
        status = "ok"
    except TimeoutError:
        status = "timeout"
    except InvalidChoiceError:
        status = "invalid_output"
    except BackendError:
        status = "backend_error"
    reply = response[-1] if response else None
    row = {
        "role": role, "actor_id": binding.entity_id, "status": status,
        "choice_kind": choice["kind"] if choice is not None else None,
        "command_count": len(choice["actions"]) if choice is not None and choice["kind"] == "actions" else 0,
        "wall_s": monotonic() - started,
        "provider_status": reply.status if reply is not None else None,
        "model": reply.model if reply is not None else None,
        "input_tokens": reply.input_tokens if reply is not None else None,
        "output_tokens": reply.output_tokens if reply is not None else None,
        "api_calls": reply.api_calls if reply is not None else None,
        "unknown_usage_calls": sum(
            c.input_tokens is None or c.output_tokens is None for c in reply.calls
        ) if reply is not None else None,
    }
    measurement = getattr(backend, "last_measurement", None)
    if measurement is not None:
        row["measurement"] = asdict(measurement)
    return row


def _build_backend(args: argparse.Namespace, parser: argparse.ArgumentParser) -> ModelBackend | CandidateModelBackend:
    """Construct the selected provider and report invalid remote options as argument errors."""
    if args.provider == "falcon":
        from ml_brain.backends.falcon import FalconBackend

        return FalconBackend(
            device=args.device, dtype=args.dtype, max_new_tokens=args.max_output_tokens,
            local_files_only=True,
        )
    try:
        if args.provider == "jev":
            from ml_brain.backends.jev import DEFAULT_JEV_MODEL, JevBackend

            model = DEFAULT_JEV_MODEL if args.model is None else args.model
            return JevBackend(model=model)
        from ml_brain.backends.openai import OpenAIBackend

        if not args.model:
            parser.error("--model is required for OpenAI")
        return OpenAIBackend(model=args.model, max_output_tokens=args.max_output_tokens)
    except ValueError as error:
        parser.error(str(error))


def main(argv: list[str] | None = None) -> int:
    """Run the provider probe and report success when both decisions include the required usage data."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("falcon", "openai", "jev"))
    parser.add_argument("--bridge", required=True, type=Path)
    parser.add_argument("--deadline-s", required=True, type=float)
    parser.add_argument("--command-limit", type=int, default=DEFAULT_COMMAND_LIMIT)
    parser.add_argument("--max-output-tokens", type=int, default=512)
    parser.add_argument("--model")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--dtype", choices=("bfloat16", "float16", "float32"), default="bfloat16")
    args = parser.parse_args(argv)
    if not isfinite(args.deadline_s) or args.deadline_s <= 0:
        parser.error("--deadline-s must be positive and finite")
    if not 1 <= args.command_limit < 2**32:
        parser.error("--command-limit must be a positive unsigned 32-bit integer")
    backend = _build_backend(args, parser)
    try:
        report = probe(backend, args.bridge, args.deadline_s, command_limit=args.command_limit)
    finally:
        backend.close()
    print(json.dumps(report, indent=2, allow_nan=False))
    accepted = all(
        role["status"] == "ok" and role["model"] is not None
        and role["input_tokens"] is not None and role["output_tokens"] is not None
        and (args.provider != "falcon" or "measurement" in role)
        and (args.provider != "jev" or ((role["api_calls"] or 0) > 0 and not role["unknown_usage_calls"]))
        for role in report["roles"]
    )
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main())
