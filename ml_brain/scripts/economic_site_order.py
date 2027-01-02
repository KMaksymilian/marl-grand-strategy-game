"""Probe frozen logging-site preferences on unchanged legal menus with opposite ordering."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from ml_brain.algorithms.td_falcon import Mode, TDFalcon
from ml_brain.policies import sites
from ml_brain.scripts.economic_site_match import sample


def menu(model, scenario, reverse):
    positions = []
    original = sites.rank

    def order(obs, kind, *args):
        choices = original(obs, kind, *args)
        if kind != "logging_camp":
            return choices
        if reverse:
            choices = choices[::-1]
        positions[:] = [obs["territory"][i]["position"] for i in choices]
        return choices

    with patch.object(sites, "rank", order):
        snapshot = sample(scenario, model.config.state_dim)
    scores = model.score_actions(snapshot["state"], snapshot["actions"])
    chosen = model.select_index(snapshot["state"], snapshot["actions"])
    options = [
        dict(position=position, productivity=productivity, q=q)
        for position, productivity, q in zip(positions, snapshot["yields"], scores, strict=True)
    ]
    return dict(options=options, chosen=options[chosen], chosen_index=chosen,
                positive=options[chosen]["productivity"] > 0,
                maximizing=chosen in snapshot["best"], tied=scores.count(max(scores)))


def probe(model, path):
    if model.mode != Mode.EVAL:
        raise ValueError("frozen policy required")
    ranked, reversed_menu = (menu(model, path, reverse) for reverse in (False, True))
    def physical(row):
        return row["position"], row["productivity"]
    if list(map(physical, ranked["options"])) != list(map(physical, reversed_menu["options"][::-1])):
        raise RuntimeError("reordering changed legal sites or their physical productivity")
    return dict(scenario=str(path), ranked=ranked, reversed=reversed_menu,
                positive_both=ranked["positive"] and reversed_menu["positive"],
                maximizing_both=ranked["maximizing"] and reversed_menu["maximizing"],
                same_position=ranked["chosen"]["position"] == reversed_menu["chosen"]["position"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("scenarios", type=Path, nargs="+")
    args = parser.parse_args()
    model = TDFalcon.load(args.checkpoint)
    model.mode = Mode.EVAL
    print(json.dumps([probe(model, path) for path in args.scenarios], indent=2))


if __name__ == "__main__":
    main()
