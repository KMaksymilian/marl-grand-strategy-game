"""Simultaneous faction decisions over the existing confirmed turn boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib

from ..contracts import TurnRequest, TurnState
from ..environment import DualRoleEnvironment
from ..orchestrator import EpisodeEnvironment
from ..policies.plans import Faction, Plan, faction, plans, reference

SCENARIO = Path(__file__).resolve().parents[2] / "scenarios/continental-training.toml"


def seed_for(seed, *parts):
    return int.from_bytes(sha256(json.dumps([seed, *parts]).encode()).digest()[:8], "big")


@contextmanager
def bridge(binary, map_seed=2114):
    """Keep the original file for 2114. Rust validates capitals on every reset."""
    with TemporaryDirectory() as directory:
        path = SCENARIO
        if map_seed != 2114:
            source = SCENARIO.read_text(encoding="utf-8")
            variant = source.replace("seed = 2114", f"seed = {int(map_seed)}").replace(
                'rules_directory = ".."', f'rules_directory = "{SCENARIO.parents[1].as_posix()}"')
            if tomllib.loads(variant)["map"]["seed"] != map_seed:
                raise ValueError("unexpected continental map configuration")
            path = Path(directory) / SCENARIO.name
            path.write_text(variant, encoding="utf-8")
        with DualRoleEnvironment(binary, path, command_limit=5, decision_contract_version=3) as env:
            yield env


def map_hash(state: TurnState):
    """Hash actual generated terrain and borders, excluding world RNG and actors."""
    if (state.turn, state.turn_limit, len(state.nation_observations),
            len(state.settlement_observations)) != (0, 100, 5, 20) or any(
            len(n["settlements"]) != 4 for n in state.nation_observations.values()):
        raise ValueError("unexpected continental opening")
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
    def __init__(self, engine: EpisodeEnvironment, calculator, *, references=(), cutoff=None):
        self.engine = engine
        self.calculator = calculator
        self.references = frozenset(references)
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
            view = faction(state, i, self.p0[i])
            result[i] = Decision(view, (reference(view),) if i in self.references else plans(view))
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
