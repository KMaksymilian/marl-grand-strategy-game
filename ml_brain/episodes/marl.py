"""Simultaneous faction decisions over the existing confirmed turn boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import perf_counter
import tomllib

from ..contracts import TurnRequest, TurnState
from ..environment import DualRoleEnvironment
from ..orchestrator import EpisodeEnvironment
from ..policies.plans import PROFILE, Faction, Plan, faction, plans, reference

SCENARIO = Path(__file__).resolve().parents[2] / "scenarios/continental-training.toml"
ROOT = SCENARIO.parents[1]


def seed_for(seed, *parts):
    return int.from_bytes(sha256(json.dumps([seed, *parts]).encode()).digest()[:8], "big")


@contextmanager
def bridge(binary, map_seed=2114, *, scenario=SCENARIO):
    """Keep the original scenario when its seed matches; Rust validates capitals."""
    scenario = (ROOT / scenario).resolve()
    if type(map_seed) is not int or not 0 <= map_seed < 2**64:
        raise ValueError("map seed must be an unsigned 64-bit integer")
    source = scenario.read_text(encoding="utf-8")
    config = tomllib.loads(source)
    with TemporaryDirectory() as directory:
        path = scenario
        if map_seed != config["map"]["seed"]:
            # Restrict the replacement to the [map] table, never touch world.seed.
            variant, replaced = re.subn(r"(?m)^(\[map\][^\n]*\n(?:[^\[\n][^\n]*\n|\n)*?seed\s*=\s*)\d+",
                                         lambda m: m[1] + str(map_seed), source)
            rules = (scenario.parent / config["rules_directory"]).resolve()
            variant, rules_replaced = re.subn(r"(?m)^rules_directory\s*=\s*[^\n]*$",
                                               lambda _: "rules_directory = " + json.dumps(rules.as_posix()), variant)
            if replaced != 1 or rules_replaced != 1 or tomllib.loads(variant)["map"]["seed"] != map_seed:
                raise ValueError("unexpected generated map configuration")
            path = Path(directory) / scenario.name
            path.write_text(variant, encoding="utf-8")
        with DualRoleEnvironment(binary, path, command_limit=5, decision_contract_version=3) as env:
            yield env


def map_hash(state: TurnState, *, horizon=100, nations=5, settlements=20):
    """Hash actual generated terrain and borders, excluding world RNG and actors."""
    if (state.turn, state.turn_limit, len(state.nation_observations),
            len(state.settlement_observations)) != (0, horizon, nations, settlements):
        raise ValueError("unexpected scenario opening")
    if settlements % nations == 0 and any(
            len(n["settlements"]) != settlements // nations for n in state.nation_observations.values()):
        raise ValueError("unexpected balanced settlement ownership at opening")
    tiles = sorted((s["province_id"], t["position"]["x"], t["position"]["y"],
                    t["elevation"], t["moisture"], t["coastal"])
                   for s in state.settlement_observations.values() for t in s["territory"])
    return sha256(json.dumps(tiles).encode()).hexdigest()


@dataclass(frozen=True)
class Decision:
    view: Faction
    options: tuple[Plan, ...]


@dataclass(frozen=True)
class Transition:
    opening: Decision
    action: Plan
    info: dict
    following: Decision | None
    reason: str | None

    @property
    def terminated(self):
        return self.reason in ("eliminated", "horizon")

    @property
    def truncated(self):
        return self.reason == "cutoff"


class MarlEnvironment:
    def __init__(self, engine: EpisodeEnvironment, calculator, *, references=(), cutoff=None,
                 profile=PROFILE, candidate_limit=None, passes=(), economic_heuristics=()):
        self.engine = engine
        self.calculator = calculator
        self.references = frozenset(references)
        self.passes = frozenset(passes)
        self.economic_heuristics = frozenset(economic_heuristics)
        if sum(map(len, (self.references, self.passes, self.economic_heuristics))) != len(
                self.references | self.passes | self.economic_heuristics):
            raise ValueError("baseline roles overlap")
        if profile == PROFILE:
            self.generator = plans
            self.economic_plan = None
        elif profile == "faction-economy-v1":
            from ..policies.economic import economy, plans as economic_plans
            self.generator = economic_plans
            self.economic_plan = economy
        else:
            raise ValueError("unknown plan profile")
        if candidate_limit is not None and (type(candidate_limit) is not int or candidate_limit < 1):
            raise ValueError("candidate limit must be positive")
        if self.economic_plan is not None and candidate_limit == 1:
            raise ValueError("economic profile requires room for pass and economy")
        if self.economic_heuristics and self.economic_plan is None:
            raise ValueError("economic heuristic requires faction-economy-v1")
        self.candidate_limit = candidate_limit
        self.generation_ms = {}
        self.cutoff = cutoff
        self.active = {}

    def reset(self, seed):
        self.active = {}
        self.state = self.engine.reset(seed)
        self.p0 = {i: sum(t["population"] for t in n["settlements"])
                   for i, n in self.state.nation_observations.items()}
        self.active = self._decisions(self.state)
        return self.active

    def _decisions(self, state):
        result = {}
        for i in sorted(state.nation_observations):
            start = perf_counter()
            view = faction(state, i, self.p0[i])
            if i in self.references:
                options = (reference(view),)
            else:
                options = self.generator(view)
                preferred = (self.economic_plan(view) if self.economic_plan is not None and
                             (self.candidate_limit is not None or i in self.economic_heuristics) else None)
                if preferred is not None and all(p.key != preferred.key for p in options):
                    raise ValueError("economic plan missing from generated candidate profile")
                if self.candidate_limit is not None:
                    options = options[:self.candidate_limit]
                    if preferred is not None and all(p.key != preferred.key for p in options):
                        options = (*options[:-1], preferred)
                if i in self.passes:
                    options = (next(p for p in options if not p.nation.actions and
                                    not any(d.actions for d in p.settlements)),)
                elif i in self.economic_heuristics:
                    # Restrict the heuristic to exactly the learner's candidate profile.
                    options = (next(p for p in options if p.key == preferred.key),)
            self.generation_ms[i] = (perf_counter() - start) * 1000
            result[i] = Decision(view, options)
        return result

    def choose(self, policies, workers=1):
        def choose_one(i):
            return i, policies[i](self.active[i])
        if workers == 1:
            return dict(map(choose_one, self.active))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return dict(pool.map(choose_one, self.active))

    def step(self, selected):
        if not self.active or selected.keys() != self.active.keys() or any(
                selected[i] not in d.options for i, d in self.active.items()):
            raise ValueError("expected one current plan per active nation")
        batch = [selected[i] for i in sorted(selected)]
        request = TurnRequest(self.state.turn, tuple(p.nation for p in batch if p.nation.actions),
                              tuple(a for p in batch for a in p.settlements if a.actions))
        response = self.engine.step(request)
        previous, self.active = self.active, {}
        closing = response.state
        following = {} if closing.episode_ended else self._decisions(closing)
        cut = self.cutoff is not None and closing.turn >= self.cutoff
        transitions = {}
        for i, decision in previous.items():
            eliminated = i in response.lifecycle["extinct_nation_ids"]
            reason = ("eliminated" if eliminated else "horizon" if closing.episode_ended
                      else "cutoff" if cut else None)
            owned = decision.view.settlements
            outcomes = [r["outcome"] for entry in (*response.nation_decisions, *response.settlement_decisions)
                        if (entry.nation_id == i if hasattr(entry, "nation_id") else entry.settlement_id in owned)
                        for r in entry.results]
            changes = response.lifecycle["owner_changes"]
            info = dict(self.calculator(self.state, response, i, self.p0[i]),
                        outcomes=outcomes, lost=sum(c["from_nation_id"] == i for c in changes),
                        gained=sum(c["to_nation_id"] == i for c in changes))
            transitions[i] = Transition(decision, selected[i], info, following.get(i), reason)
        self.state = closing
        self.active = {} if cut else following
        return transitions
