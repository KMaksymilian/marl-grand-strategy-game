"""Print per-actor diagnostics and one auditable trace from the Rust bridge."""

import argparse
import json
from dataclasses import asdict

from ..environment import DualRoleEnvironment
from ..episodes.sequential import CreditAssignment, Mode, run_episode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bridge", required=True)
    parser.add_argument("--scenario", default="scenarios/ml-brains-evaluation.toml")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--mode", choices=[m.value for m in Mode], default="train")
    parser.add_argument("--max-turns", type=int)
    parser.add_argument("--credit-assignment", choices=[s.value for s in CreditAssignment],
                        default=CreditAssignment.TURN_RETURN.value)
    args = parser.parse_args()
    with DualRoleEnvironment(args.bridge, args.scenario, command_limit=10) as env:
        report = run_episode(env, seed=args.seed, mode=Mode(args.mode), max_turns=args.max_turns,
                             credit_assignment=CreditAssignment(args.credit_assignment))
    if report.failure:
        raise SystemExit(report.failure)
    for row in report.metrics:
        print(json.dumps(asdict(row)))
    print(json.dumps(dict(turns=report.turns, reason=report.reason, seed=args.seed, mode=args.mode,
                          credit_assignment=args.credit_assignment,
                          **{k: sum(getattr(m, k) for m in report.metrics)
                             for k in ("commands", "decisions", "forced", "stops", "fallbacks", "transitions")})))
    actor = next((key for key in report.trajectories if key[0] == "settlement"), None)
    if actor:
        for step in report.trajectories[actor]:
            action = step.action
            value = action.head.stage.options[action.head.local_index(action.index)] if action else None
            print(json.dumps(dict(actor=actor, turn=step.turn_id, index=step.decision_index,
                                  stage=step.decision_stage, value=value, forced=step.forced,
                                  error=step.error, kind=step.kind, reward=step.reward,
                                  feedback=asdict(step.feedback) if step.feedback else None,
                                  discount=step.discount, results=list(map(json.loads, step.results)))))


if __name__ == "__main__":
    main()
