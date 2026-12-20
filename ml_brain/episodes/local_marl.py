"""Independent settlement decisions over one confirmed V3 world turn."""
from dataclasses import dataclass, replace
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import fmean

from ..contracts import DecisionContext, SettlementDecision, TurnRequest
from ..policies.economic import economic_packet
from ..policies.plans import _packet
from .reward import _needs

SCHEMA = "local-v3-v1"
GOALS = ("none", "wood", "bread")
GOAL_PERIOD = 5


def packet_key(packet):
    return json.dumps(packet.actions, sort_keys=True, separators=(",", ":"), allow_nan=False)


def local_options(observation, context):
    """Linear-size local candidate set; each proposal uses the same V3 opening."""
    old_projects = {p["project_id"] for p in observation["projects"]}
    actions = [(), _packet(observation, context, 1), _packet(observation, context, 2),
               economic_packet(observation, context)]
    unique = {}
    for cmds in actions:
        if any(c["type"] == "cancel_project" and c["project_id"] not in old_projects for c in cmds):
            continue
        packet = SettlementDecision(context.entity_id, tuple(cmds))
        unique.setdefault(packet_key(packet), packet)
    return tuple(unique.values())


@dataclass(frozen=True)
class LocalDecision:
    settlement_id: int
    owner: int
    epoch: int
    observation: dict
    context: DecisionContext
    options: tuple[SettlementDecision, ...]
    p0: int
    turn_limit: int
    goal: str = "none"
    remaining: int = 0

    @property
    def identity(self):
        return (self.settlement_id, self.owner, self.epoch)


@dataclass(frozen=True)
class LocalTransition:
    opening: LocalDecision
    action: SettlementDecision
    info: dict
    following: LocalDecision | None
    reason: str | None

    @property
    def terminated(self):
        return self.reason in ("owner_changed", "eliminated", "horizon")

    @property
    def truncated(self):
        return self.reason == "cutoff"


def _goal(value):
    goal, remaining = value
    if goal not in GOALS or type(remaining) is not int or not 0 <= remaining <= GOAL_PERIOD:
        raise ValueError("invalid local goal or remaining duration")
    return goal, remaining


def local_reward(calculator, opening, closing, *, lost=False, outcomes=()):
    """One local reward, only that settlement's stock/population/consumption."""
    if lost:
        # Conquests precede the economic report: do not credit the old owner for
        # the new owner's consumption, population or stock.
        return dict(g=0., n=0., p=0., reward=0., coverage={}, min_coverage=0.,
                    population=0, population_ratio=0., gold=0, production=0,
                    production_by_good={}, outcomes=list(outcomes))
    report = closing["last_turn"]
    needs = _needs([report])
    population, gold = closing["population"], closing["gold"]
    g = min(1., gold / population / calculator.g_target) if population else 0.
    p = min(1., population / opening.p0 / calculator.p_target)
    production = report.get("produced", {})
    return dict(g=g, p=p, **needs, reward=calculator._combine(g, needs["n"], p),
                population=population, population_ratio=population / opening.p0,
                gold=gold, production=sum(production.values()), production_by_good=production,
                outcomes=list(outcomes))


class LocalMarlEnvironment:
    """All local proposals are chosen before the only Rust step of each turn.

    goal_provider(opening, response, closing, cut) is an optional manager
    coordinator. At reset opening/response are None. Its outputs are public
    goal tuples only; local policies never receive the closing world.
    """
    def __init__(self, engine, calculator, *, cutoff=None, goal_provider=None):
        if cutoff is not None and (type(cutoff) is not int or cutoff < 1):
            raise ValueError("cutoff must be a positive turn count")
        self.engine, self.calculator = engine, calculator
        self.cutoff, self.goal_provider = cutoff, goal_provider
        self.active = {}
        self.state = None
        self.last_response = None
        self._actors = {}

    def _decisions(self, state, goals):
        contract = state.decision_contract
        if contract is None or (contract.version, contract.command_limit) != (3, 5):
            raise ValueError("local MARL requires V3 and five commands per settlement")
        decisions = {}
        for sid, obs in sorted(state.settlement_observations.items()):
            owner = obs["nation"]["nation_id"]
            previous = self._actors.get(sid)
            if previous is None or previous[0] != owner:
                # Identity and the local population baseline restart on transfer.
                epoch = 0 if previous is None else previous[1] + 1
                self._actors[sid] = (owner, epoch, max(1, obs["population"]))
            _, epoch, p0 = self._actors[sid]
            ctx = DecisionContext(state.turn, sid, "settlement", state.settlement_action_types,
                                  0, float("inf"), 5, contract.settlements[sid], 3)
            goal, remaining = _goal(goals.get(sid, ("none", 0)))
            decisions[sid] = LocalDecision(sid, owner, epoch, obs, ctx, local_options(obs, ctx),
                                           p0, state.turn_limit, goal, remaining)
        if set(goals) - decisions.keys():
            raise ValueError("goal refers to unknown settlement")
        return decisions

    def reset(self, seed):
        self._actors, self.active = {}, {}
        self.last_response = None
        self.state = self.engine.reset(seed)
        goals = self.goal_provider(None, None, self.state, False) if self.goal_provider else {}
        self.active = self._decisions(self.state, goals)
        return self.active

    def set_goals(self, goals):
        if set(goals) - self.active.keys():
            raise ValueError("goal refers to unknown settlement")
        self.active = {i: replace(d, goal=g, remaining=k) for i, d in self.active.items()
                       for g, k in [_goal(goals.get(i, ("none", 0)))]}
        return self.active

    def step(self, selected):
        if not self.active or selected.keys() != self.active.keys() or any(
                selected[i] not in d.options for i, d in self.active.items()):
            raise ValueError("expected one current packet per settlement")
        request = TurnRequest(self.state.turn, (),
                              tuple(selected[i] for i in sorted(selected) if selected[i].actions))
        response = self.engine.step(request)
        opening, previous = self.state, self.active
        self.state, self.last_response, self.active = response.state, response, {}
        cut = self.cutoff is not None and self.state.turn >= self.cutoff
        goals = (self.goal_provider(opening, response, self.state, cut)
                 if self.goal_provider else {})
        following = {} if self.state.episode_ended else self._decisions(self.state, goals)
        changes = {c["settlement_id"] for c in response.lifecycle["owner_changes"]}
        results = {r.settlement_id: [a["outcome"] for a in r.results]
                   for r in response.settlement_decisions}
        transitions = {}
        for sid, decision in previous.items():
            town = self.state.settlement_observations.get(sid)
            changed = sid in changes or (town is not None and town["nation"]["nation_id"] != decision.owner)
            lost = changed or town is None or decision.owner in response.lifecycle["extinct_nation_ids"]
            reason = ("owner_changed" if changed else "eliminated" if lost else
                      "horizon" if self.state.episode_ended else "cutoff" if cut else None)
            info = local_reward(self.calculator, decision, town, lost=lost,
                                outcomes=results.get(sid, ()))
            transitions[sid] = LocalTransition(decision, selected[sid], info,
                                               None if lost else following.get(sid), reason)
        self.active = {} if cut else following
        return transitions


def local_episode(binary, map_seed, world_seed, policy_seed, settings, learners, *,
                  train=False, cutoff=None, goal_provider=None, log=None):
    """Run one simultaneous settlement episode with nation pass on all turns.

    Both local and faction metrics are collected after confirmed responses.
    Faction metrics are evaluator data only (never learner features/rewards).
    """
    from .journal import _result_payload
    from .marl import bridge, map_hash
    from .td_metrics import summarize
    calculator = settings.calculator()
    before_bank = learners.dump() if not train else None
    learners.begin_episode(policy_seed, train=train)
    with bridge(binary, map_seed, scenario=settings.scenario) as engine:
        env = LocalMarlEnvironment(engine, calculator, cutoff=cutoff, goal_provider=goal_provider)
        env.reset(world_seed)
        digest = map_hash(env.state, horizon=settings.horizon, nations=settings.nations,
                          settlements=settings.settlements)
        nation_p0 = {i: sum(t["population"] for t in n["settlements"])
                     for i, n in env.state.nation_observations.items()}
        factions, locals_ = {i: [] for i in nation_p0}, {}
        while env.active:
            opening = env.state
            transitions = env.step(learners.choose_batch(env.active))
            stats = learners.learn_batch(transitions)
            for sid, t in transitions.items():
                row = dict(t.info, **stats[sid], reason=t.reason, turn=env.state.turn,
                           goal=t.opening.goal, remaining=t.opening.remaining)
                locals_.setdefault(t.opening.identity, []).append(row)
                if log:
                    print(json.dumps(dict(row, settlement=sid, owner=t.opening.owner,
                                          epoch=t.opening.epoch, packet=t.action.actions),
                                     allow_nan=False), file=log)
            for i in opening.nation_observations:
                reason = ("eliminated" if i in env.last_response.lifecycle["extinct_nation_ids"]
                          else "horizon" if env.state.episode_ended
                          else "cutoff" if cutoff is not None and env.state.turn >= cutoff else None)
                outcomes = [out for t in transitions.values() if t.opening.owner == i
                            for out in t.info["outcomes"]]
                factions[i].append(dict(calculator(opening, env.last_response, i, nation_p0[i]),
                                        reason=reason, outcomes=outcomes))
        if not train and before_bank != learners.dump():
            raise RuntimeError("local frozen evaluation mutated saved learners")
        canonical = json.dumps(_result_payload(env.state), sort_keys=True,
                               separators=(",", ":"), allow_nan=False)
        local_summary = []
        for key, rows in sorted(locals_.items()):
            local_summary.append(dict(identity=list(key), decisions=len(rows),
                                      reason=rows[-1]["reason"], steps=rows[-1]["steps"],
                                      categories=rows[-1]["categories"],
                                      mean_reward=fmean(r["reward"] for r in rows),
                                      mean_n=fmean(r["n"] for r in rows),
                                      mean_g=fmean(r["g"] for r in rows),
                                      mean_p=fmean(r["p"] for r in rows),
                                      final_population_ratio=rows[-1]["population_ratio"],
                                      production=sum(r["production"] for r in rows),
                                      unknown=sum(r["unknown"] for r in rows),
                                      plans=sum(r["plans"] for r in rows)))
        return dict(map_seed=map_seed, map_hash=digest, world_seed=world_seed,
                    policy_seed=policy_seed, turns=env.state.turn,
                    transitions=sum(len(rows) for rows in locals_.values()),
                    final_observation_sha256=sha256(canonical.encode()).hexdigest(),
                    settlements=local_summary,
                    factions=[dict(nation=i, **summarize(rows, settings.horizon, settings.gamma))
                              for i, rows in sorted(factions.items())])


def local_identity(binary, settings):
    from .training import identity
    from .journal import _file_sha256
    from ..policies import local_td
    return dict(adapter=SCHEMA, features=local_td.SCHEMA, engine=identity(binary, settings),
                local_sources={Path(p).name: _file_sha256(Path(p))
                               for p in (__file__, local_td.__file__)})


def save_local_checkpoint(path, binary, settings, learners, history, *, cutoff=None):
    from .training import save
    save(path, dict(identity=local_identity(binary, settings), settings=asdict(settings),
                    learners=learners.dump(), history=history, schedule_position=len(history),
                    cutoff=cutoff))


_UNSET = object()


def load_local_checkpoint(path, binary, *, expected_cutoff=_UNSET):
    from .training import Settings
    from ..policies.local_td import LocalLearners
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    settings = Settings(**data["settings"])
    if data["identity"] != local_identity(binary, settings):
        raise ValueError("incompatible local checkpoint identity")
    cutoff = data["cutoff"]
    if expected_cutoff is not _UNSET and cutoff != expected_cutoff:
        raise ValueError("local checkpoint cutoff mismatch")
    history = data["history"]
    if data["schedule_position"] != len(history) or any(
            (row["map_seed"], row["world_seed"], row["policy_seed"]) != settings.training_seeds(i)
            for i, row in enumerate(history)):
        raise ValueError("incompatible local checkpoint schedule")
    learners = LocalLearners.load(settings, data["learners"])
    if (sum(m.steps for m in learners.models.values()) != sum(h["transitions"] for h in history)
            or (history and len({sid for sid, _, epoch in learners.models if epoch == 0})
                < settings.settlements)):
        raise ValueError("incomplete local checkpoint roster or step counts")
    return settings, learners, history


def local_train_run(binary, output, settings, episodes, *, resume=None, cutoff=None):
    from ..policies.local_td import LocalLearners
    from .training import save
    if type(episodes) is not int or episodes < 1:
        raise ValueError("expected at least one local training episode")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    if resume:
        previous, learners, history = load_local_checkpoint(resume, binary, expected_cutoff=cutoff)
        if previous != settings:
            raise ValueError("local checkpoint settings mismatch")
    else:
        learners, history = LocalLearners(settings), []
    for i in range(len(history), len(history) + episodes):
        log_path, summary_path, checkpoint = (output / name for name in
                                              (f"train-{i}.jsonl", f"summary-{i}.json",
                                               f"checkpoint-{i+1}.json"))
        if any(p.exists() for p in (log_path, summary_path, checkpoint)):
            raise FileExistsError("local episode artifacts already exist")
        with log_path.open("x", encoding="utf-8") as log:
            result = local_episode(binary, *settings.training_seeds(i), settings, learners,
                                   train=True, cutoff=cutoff, log=log)
        save(summary_path, result)
        history.append({k: v for k, v in result.items() if k not in ("settlements", "factions")})
        save_local_checkpoint(checkpoint, binary, settings, learners, history, cutoff=cutoff)
    return result
