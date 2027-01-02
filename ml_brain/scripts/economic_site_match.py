"""Compare opening logging-site encodings across training and validation worlds."""
import argparse
import json
from pathlib import Path

from ml_brain.connection.contracts import DecisionContext
from ml_brain.policies.discretization import training_domains
from ml_brain.policies.sequential import build_packet
from ml_brain.training import batch
from ml_brain.encoding.rl.production import ProductionEncoder


def sample(path, state_dim=None):
    plan = batch.Plan(scenario=str(path))
    with batch.environment(plan) as env:
        start = env.reset(42)
        encoder = batch.encoder_for(plan, start)
        base = encoder
        if state_dim is not None and encoder.state_dim != state_dim:
            encoder = ProductionEncoder(base)
        obs = start.settlement_observations[0]
        contract = start.decision_contract
        ctx = DecisionContext(start.turn, 0, "settlement", start.settlement_action_types, 0,
                              float("inf"), contract.command_limit, contract.settlements[0], contract.version)
        snapshot = {}

        def choose(state):
            head = state.head
            parameter = head.stage.parameter
            options = head.stage.options
            if parameter == "site":
                codes = encoder.legal(state)
                column = base.action_names.index("site.productivity")
                productivity = [code[column] for code in base.legal(state)]
                best = max(productivity)
                if best <= 0:
                    raise ValueError("no productive site in the learner domain")
                snapshot.update(state=encoder.state(state), actions=codes,
                                best=[i for i, value in enumerate(productivity) if value == best],
                                yields=productivity)
                return head.valid_indices[snapshot["best"][0]]
            value = "stop" if state.commands else {"type": "construct", "building_type": "logging_camp"}[parameter]
            return head.valid_indices[options.index(value)]

        build_packet(obs, ctx, 100, choose, domains=training_domains(plan.bins), forecast=env.forecast)
        return snapshot


def similarity(a, b):
    # Overlap of two complement-coded singleton prototypes divided by dimension.
    return 1 - sum(abs(x-y) for x, y in zip(a, b, strict=True)) / len(a)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("train", type=Path)
    parser.add_argument("validation", type=Path, nargs="+")
    args = parser.parse_args()
    source = sample(args.train)
    for path in args.validation:
        target = sample(path)
        matches = [max(similarity(source["actions"][i], action) for i in source["best"])
                   for action in target["actions"]]
        print(json.dumps(dict(train=str(args.train), validation=str(path),
                              state_match=similarity(source["state"], target["state"]),
                              options=[dict(productivity=p, action_match=m)
                                       for p, m in zip(target["yields"], matches, strict=True)])))


if __name__ == "__main__":
    main()
