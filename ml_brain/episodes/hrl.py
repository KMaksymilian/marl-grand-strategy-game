"""Hierarchical nation goals and locally controlled settlements on one V3 turn.

Goal attainment is diagnostic: population-weighted target-good coverage of at
least 0.8 on a confirmed turn. It never gives extra reward or changes available
commands. Options end after five turns, elimination, horizon or technical cutoff.
Settlement transfer only terminates the old local assignment, not its nation's
option (unless the nation itself is eliminated).
"""
from dataclasses import asdict, dataclass, field
from statistics import fmean
from pathlib import Path
from random import Random
import json

from .local_marl import GOALS, GOAL_PERIOD, local_episode, local_identity
from .marl import seed_for
from .journal import _file_sha256
from .training import Settings, save
from ..policies import hrl as policy
from ..policies.local_td import LocalLearners

MODES = ("none", "fixed-wood", "fixed-bread", "random", "learned")
ATTAINMENT = .8


@dataclass
class _Segment:
    nation_id: int
    start: int
    goal: str
    state: tuple | None
    action: tuple | None
    q: float | None
    rewards: list = field(default_factory=list)
    coverage: list = field(default_factory=list)
    first_hit: int | None = None


class GoalCoordinator:
    """Bridge callback: reward evaluator is separate from the manager policy.

    Only the selected goal and remaining duration are propagated to local
    decisions. The policy's state encoder never receives the world/response.
    """
    def __init__(self, settings, managers, mode, policy_seed, *, train):
        if mode not in MODES:
            raise ValueError("unknown goal policy")
        self.settings, self.managers, self.mode = settings, managers, mode
        self.policy_seed, self.train = policy_seed, train and mode == "learned"
        self.calculator = settings.calculator()

    def _choose(self, nid, nation, horizon, *, preview=False):
        if self.mode == "learned":
            return self.managers.choose(nid, nation, horizon, self.p0[nid], preview=preview)
        if self.mode == "random":
            if nid not in self.randoms:
                self.randoms[nid] = Random(seed_for(self.policy_seed, "manager-random", nid))
            rng = self.randoms[nid]
            if preview:
                # Bootstrap-only next context cannot consume the actual RNG.
                snapshot = Random()
                snapshot.setstate(rng.getstate())
                rng = snapshot
            goal = rng.choice(GOALS)
        else:
            goal = self.mode.removeprefix("fixed-")
        return goal, None, None, None

    def _start(self, nid, nation, horizon):
        if nid not in self.p0:
            self.p0[nid] = max(1, sum(t["population"] for t in nation["settlements"]))
        goal, state, action, q = self._choose(nid, nation, horizon)
        return _Segment(nid, nation["turn"], goal, state, action, q)

    def _outputs(self, closing, preview=None):
        goals = {}
        for nid, nation in sorted(closing.nation_observations.items()):
            if preview is None:
                s = self.active[nid]
                goal, remaining = s.goal, GOAL_PERIOD - len(s.rewards)
            else:
                goal, remaining = preview[nid]
            # A null goal is truly identical to unconditioned local execution.
            for town in nation["settlements"]:
                goals[town["settlement_id"]] = (goal, remaining if goal != "none" else 0)
        return goals

    def __call__(self, opening, response, closing, cut):
        if opening is None:
            if response is not None:
                raise ValueError("reset cannot include a turn response")
            self.p0, self.active, self.randoms, self.segments = {}, {}, {}, []
            self.managers.begin_episode(self.policy_seed, train=self.train)
            for nid, nation in sorted(closing.nation_observations.items()):
                self.active[nid] = self._start(nid, nation, closing.turn_limit)
            return self._outputs(closing)
        if response is None or response.state is not closing or closing.turn != opening.turn + 1:
            raise ValueError("manager requires a confirmed adjacent turn")
        if self.active.keys() != opening.nation_observations.keys():
            raise ValueError("manager options do not match opening nations")

        finished, transitions, preview = {}, [], {}
        extinct = set(response.lifecycle["extinct_nation_ids"])
        for nid, segment in sorted(self.active.items()):
            info = self.calculator(opening, response, nid, self.p0[nid])
            segment.rewards.append(info["reward"])
            k = len(segment.rewards)
            if segment.goal != "none":
                good_coverage = info["coverage"].get(segment.goal.title(), 0.)
                segment.coverage.append(good_coverage)
                if segment.first_hit is None and good_coverage >= ATTAINMENT:
                    segment.first_hit = k
            terminal = nid in extinct or closing.episode_ended
            if not (terminal or cut or k == GOAL_PERIOD):
                continue
            reason = ("eliminated" if nid in extinct else "horizon" if closing.episode_ended
                      else "cutoff" if cut else "interval")
            record = dict(nation=nid, opening_turn=segment.start, closing_turn=closing.turn,
                          duration=k, reason=reason, goal=segment.goal,
                          reward_sum=sum(segment.rewards), mean_reward=fmean(segment.rewards),
                          attained=(segment.first_hit is not None) if segment.goal != "none" else None,
                          time_to_goal=segment.first_hit,
                          mean_goal_coverage=fmean(segment.coverage) if segment.coverage else None)
            if self.mode == "learned":
                next_state = None if terminal else policy.encode_nation(closing.nation_observations[nid],
                                                                        closing.turn_limit, self.p0[nid])
                transitions.append(policy.ManagerTransition(nid, segment.state, segment.action, segment.q,
                                                            tuple(segment.rewards), next_state, terminal))
            finished[nid] = record
            if cut and not terminal and k < GOAL_PERIOD:
                # Local TD still sees the normally continuing goal at a short
                # technical cutoff. Manager TD bootstraps separately from s'.
                preview[nid] = segment.goal, GOAL_PERIOD - k

        learned = self.managers.learn_batch(transitions) if transitions else {}
        for nid, record in finished.items():
            record.update(learned.get(nid, {}))
            self.segments.append(record)
            del self.active[nid]
        if closing.episode_ended:
            return {}
        for nid, nation in sorted(closing.nation_observations.items()):
            if cut:
                if nid not in preview:
                    if nid not in self.p0:
                        self.p0[nid] = max(1, sum(t["population"] for t in nation["settlements"]))
                    goal, *_ = self._choose(nid, nation, closing.turn_limit, preview=True)
                    preview[nid] = goal, GOAL_PERIOD
            elif nid not in self.active:
                self.active[nid] = self._start(nid, nation, closing.turn_limit)
        return self._outputs(closing, preview if cut else None)


def hrl_episode(binary, map_seed, world_seed, policy_seed, settings, locals_, managers, *,
                mode="learned", train=False, cutoff=None, log=None):
    if locals_.settings != settings or managers.settings != settings:
        raise ValueError("hierarchy settings differ between levels")
    before = managers.dump() if not (train and mode == "learned") else None
    coordinator = GoalCoordinator(settings, managers, mode, policy_seed, train=train)
    result = local_episode(binary, map_seed, world_seed, policy_seed, settings, locals_,
                           train=train, cutoff=cutoff, goal_provider=coordinator, log=log)
    if coordinator.active:
        raise RuntimeError("unclosed manager options after episode")
    if before is not None and before != managers.dump():
        raise RuntimeError("frozen manager bank mutated")
    segments = coordinator.segments
    targeted = [s for s in segments if s["attained"] is not None]
    hits = [s["time_to_goal"] for s in targeted if s["attained"]]
    return dict(result, mode=mode, goal_period=GOAL_PERIOD, goal_attainment_threshold=ATTAINMENT,
                manager_steps=sum(m.steps for m in managers.models.values()),
                manager_segments=len(segments), targeted_segments=len(targeted),
                attained_segments=len(hits), mean_time_to_goal=fmean(hits) if hits else None,
                mean_goal_coverage=fmean(s["mean_goal_coverage"] for s in targeted) if targeted else None,
                segments=segments)


def hrl_identity(binary, settings):
    return dict(local=local_identity(binary, settings), manager=policy.SCHEMA, goals=list(GOALS),
                goal_period=GOAL_PERIOD, goal_attainment=ATTAINMENT,
                sources={name: _file_sha256(Path(p)) for name, p in (
                    ("policies/hrl.py", policy.__file__), ("episodes/hrl.py", __file__))})


def save_hrl_checkpoint(path, binary, settings, locals_, managers, history, *, mode, cutoff):
    save(path, dict(identity=hrl_identity(binary, settings), settings=asdict(settings),
                    locals=locals_.dump(), managers=managers.dump(), mode=mode, cutoff=cutoff,
                    history=history, schedule_position=len(history)))


def load_hrl_checkpoint(path, binary):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    settings = Settings(**data["settings"])
    if data["identity"] != hrl_identity(binary, settings):
        raise ValueError("incompatible hierarchical checkpoint")
    history = data["history"]
    if (data["schedule_position"] != len(history) or data["mode"] not in MODES or any(
            (row["map_seed"], row["world_seed"], row["policy_seed"]) != settings.training_seeds(i)
            for i, row in enumerate(history))):
        raise ValueError("incompatible hierarchy training schedule")
    locals_ = LocalLearners.load(settings, data["locals"])
    managers = policy.ManagerLearners.load(settings, data["managers"])
    # Frozen evaluation can create ephemeral models for *new* owners. Never
    # silently substitute one for a trained actor missing from a checkpoint.
    expected_steps = 0
    for row in history:
        if data["mode"] == "learned":
            expected_steps += row["manager_segments"]
        if row["manager_steps"] != expected_steps:
            raise ValueError("inconsistent manager step history")
    if (sum(m.steps for m in managers.models.values()) != expected_steps
            or sum(m.steps for m in locals_.models.values()) != sum(h["transitions"] for h in history)
            or (not expected_steps and managers.models)
            or (expected_steps and len(managers.models) < settings.nations)
            or (history and len({sid for sid, _, epoch in locals_.models if epoch == 0})
                < settings.settlements)):
        raise ValueError("incomplete hierarchical checkpoint roster or step counts")
    return settings, locals_, managers, history, data["mode"], data["cutoff"]


def hrl_train_run(binary, output, settings, episodes, *, mode="learned", cutoff=None, resume=None):
    if type(episodes) is not int or episodes < 1:
        raise ValueError("positive hierarchical episode count required")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if resume:
        previous, locals_, managers, history, old_mode, old_cutoff = load_hrl_checkpoint(resume, binary)
        if (previous, old_mode, old_cutoff) != (settings, mode, cutoff):
            raise ValueError("hierarchical checkpoint training configuration mismatch")
    else:
        locals_, managers, history = LocalLearners(settings), policy.ManagerLearners(settings), []
    for i in range(len(history), len(history) + episodes):
        log_path, summary_path, checkpoint = (output / name for name in (
            f"train-{i}.jsonl", f"summary-{i}.json", f"checkpoint-{i + 1}.json"))
        if any(p.exists() for p in (log_path, summary_path, checkpoint)):
            raise FileExistsError("hierarchical episode artifacts already exist")
        with log_path.open("x", encoding="utf-8") as log:
            result = hrl_episode(binary, *settings.training_seeds(i), settings, locals_, managers,
                                 mode=mode, train=True, cutoff=cutoff, log=log)
        save(summary_path, result)
        history.append({k: v for k, v in result.items() if k not in ("factions", "settlements", "segments")})
        save_hrl_checkpoint(checkpoint, binary, settings, locals_, managers, history, mode=mode, cutoff=cutoff)
    return result


def compare_goals(binary, output, map_seed, world_seed, policy_seed, settings, locals_, managers, *, cutoff=None):
    """Paired goal ablation of *one* frozen local bank and unchanged action sets."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    snapshots = locals_.dump(), managers.dump()
    results, openings = {}, {}
    for mode in MODES:
        log_path = output / f"frozen-{mode}.jsonl"
        with log_path.open("x", encoding="utf-8") as log:
            result = hrl_episode(binary, map_seed, world_seed, policy_seed, settings, locals_, managers,
                                 mode=mode, cutoff=cutoff, log=log)
        results[mode] = result
        with log_path.open(encoding="utf-8") as log:
            rows = [json.loads(line) for line in log]
        openings[mode] = {r["settlement"]: r["packet"] for r in rows if r["turn"] == 1}
    if snapshots != (locals_.dump(), managers.dump()):
        raise RuntimeError("hierarchical ablation mutated frozen weights or RNGs")
    # First-turn local choices differ solely by the manager goal: map, world,
    # opening observation, local candidate order, weights and RNG are shared.
    for mode in MODES:
        if openings[mode].keys() != openings["none"].keys():
            raise RuntimeError("goal ablation opening roster differs")
        results[mode]["first_turn_changed_packets_vs_none"] = sum(
            packet != openings["none"][sid] for sid, packet in openings[mode].items())
        results[mode]["first_turn_packets"] = len(openings[mode])
    save(output / "compare.json", results)
    return results
