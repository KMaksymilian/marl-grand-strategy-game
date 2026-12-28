"""Online, actor-local sequential decisions on the existing joint-turn runner."""

import json
from collections import defaultdict
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from enum import Enum
from random import Random
from typing import Protocol
from time import perf_counter_ns

from ..policies.agents import NationAgent, SettlementAgent

from ..contracts import DecisionContext, TurnState
from ..orchestrator import EpisodeEnvironment, EpisodeOrchestrator
from ..policies.assignment import AssignmentPolicy
from ..policies.sequential import Decision, DecisionState, DomainConfig, build_packet, initial_state
from ..policies.td_online import TDFalconLearner
from .packet_lease import PacketLease, UnsafeDecisionError, require_idle
from .rewards import RewardContext, RewardFunction, SettlementReward
from .transitions import Actor, CreditAssignment, Discount, Transition, settle, training_batch


class Mode(str, Enum):
    TRAIN = "train"
    EVAL = "eval"


class Learner(Protocol):
    def reset_episode(self, episode_id: str, seed: int, mode: Mode) -> None: ...
    def select_action(self, state: DecisionState) -> int: ...
    def max_q(self, state: DecisionState) -> float:
        """Return max Q over state.head.valid_indices without exploration or updates."""
        ...
    def observe_transition(self, transition: Transition) -> None: ...
    def learn_trajectory(self, steps: tuple[Transition, ...]) -> None: ...


class DemoAgent:
    """Exercise the callbacks without fitting a model."""

    def reset_episode(self, episode_id: str, seed: int, mode: Mode) -> None:
        self.random = Random(seed)
        self.mode = mode
        self.observed = self.processed = 0

    def select_action(self, state: DecisionState) -> int:
        head = state.head
        valid = head.valid_indices
        if head.stage.parameter == "type":
            options = head.stage.options
            if len(state.commands) >= 2:
                return valid[options.index("stop")]
            valid = tuple(i for i, option in zip(valid, options) if option != "stop")
        if head.stage.parameter == "more" and "done" in head.stage.options:
            return valid[head.stage.options.index("done")]
        return self.random.choice(valid) if self.mode == Mode.TRAIN else valid[0]

    def max_q(self, state: DecisionState) -> float:
        """A zero-valued baseline until an actual value model is supplied."""
        return 0.0

    def observe_transition(self, transition: Transition) -> None:
        self.observed += 1

    def learn_trajectory(self, steps: tuple[Transition, ...]) -> None:
        self.processed += len(steps)


@dataclass(frozen=True)
class Controller:
    """One continuous control period. The resolver owns any persistent model."""
    learner: Learner | None = None
    mode: Mode = Mode.TRAIN
    agent: NationAgent | SettlementAgent | None = None

    def __post_init__(self):
        if (self.learner is None) == (self.agent is None):
            raise ValueError("specify exactly one learner or agent")
        Mode(self.mode)


@dataclass
class _MeasuredEnvironment:
    env: EpisodeEnvironment
    rust_ns: int = 0

    def step(self, request):
        start = perf_counter_ns()
        result = self.env.step(request)
        self.rust_ns = perf_counter_ns() - start
        return result

    def reset(self, seed=None):
        return self.env.reset(seed)

    def close(self):
        self.env.close()


@dataclass
class _PacketAgent:
    learner: Learner
    remaining: int
    domains: DomainConfig | None = None
    trace: tuple[Decision, ...] = ()

    domain_ns: int = 0
    lease: PacketLease = field(default_factory=PacketLease)

    forecast: Callable | None = None

    def measure(self, elapsed):
        self.domain_ns += elapsed

    def decide(self, observation, context):
        model = getattr(self.learner, "model", None)
        self.lease.begin(model)
        try:
            return self._choose(observation, context)
        finally:
            self.lease.finish(model)

    def _choose(self, observation, context):
        choice, self.trace = build_packet(
            observation, context, self.remaining, self.learner.select_action, domains=self.domains,
            measure_domain=self.measure, forecast=self.forecast,
        )
        return choice


@dataclass(frozen=True)
class Metrics:
    actor: Actor
    turn: int
    commands: int
    decisions: int
    forced: int
    stops: int
    fallbacks: int
    transitions: int
    reward: float
    cumulative: float


@dataclass(frozen=True)
class Report:
    trajectories: dict[Actor, tuple[Transition, ...]]
    metrics: tuple[Metrics, ...]
    turns: int
    reason: str
    failure: str | None = None
    incomplete_bootstrap: tuple[Actor, ...] = ()
    closure_turns: int = 0


def _observation(state: TurnState, actor: Actor):
    role, key = actor
    observations = state.nation_observations if role == "nation" else state.settlement_observations
    return observations.get(key)


def _start(state: TurnState, actor: Actor, domains: DomainConfig | None = None) -> DecisionState:
    role, key = actor
    contract = state.decision_contract
    if contract is None:
        raise ValueError("sequential policies require a decision contract")
    types = state.nation_action_types if role == "nation" else state.settlement_action_types
    candidates = contract.nations if role == "nation" else contract.settlements
    context = DecisionContext(state.turn, key, role, types, 0, float("inf"),
                              contract.command_limit, candidates[key], contract.version)
    return initial_state(_observation(state, actor), context, state.turn_limit - state.turn, domains=domains)


def run_episode(env: EpisodeEnvironment, factory: Callable[[], Learner] = DemoAgent, *,
                episode_id: str = "demo", seed: int = 7, mode: Mode = Mode.TRAIN,
                domains: DomainConfig | None = None,
                policy_seed: int | None = None,
                resolve: Callable[[Actor, int], Controller] | None = None,
                emit: Callable[[dict], None] | None = None,
                retain_trajectories: bool = True,
                max_turns: int | None = None, reverse: bool = True,
                actor_timeout_s: float = 30,
                credit_assignment: CreditAssignment | None = None,
                reward: RewardFunction = SettlementReward(), discount: Discount = Discount()) -> Report:
    """The caller owns env. Only a confirmed joint step can reach learning callbacks."""
    mode = Mode(mode)
    if credit_assignment is not None:
        credit_assignment = CreditAssignment(credit_assignment)
    if max_turns is not None and (type(max_turns) is not int or max_turns < 1):
        raise ValueError("max_turns must be a positive integer")
    state = env.reset(seed)
    trajectories = defaultdict(list)
    totals = defaultdict(float)
    metrics = []
    controllers: dict[Actor, Controller] = {}
    periods = defaultdict(int)
    policy_seed = seed if policy_seed is None else policy_seed
    measured = _MeasuredEnvironment(env)
    initial = {}
    pending: set[Actor] = set()
    closure_turns = 0
    turns = 0

    def report(reason, failure=None):
        return Report({key: tuple(rows) for key, rows in trajectories.items()},
                      tuple(metrics), turns, reason, failure, tuple(sorted(pending)), closure_turns)

    while not state.episode_ended:
        started = perf_counter_ns()
        if state.decision_contract is None:
            raise ValueError("sequential policies require a decision contract")
        assignments = AssignmentPolicy(
            nation={i: str(i) for i in state.nation_observations},
            settlement={i: str(i) for i in state.settlement_observations},
        )
        # One adapter per packet. A late worker cannot publish into another turn.
        packets = {}
        for binding in assignments.resolve(state, policy_seed):
            actor = binding.role, binding.entity_id
            if actor not in controllers:
                controller = (resolve(actor, periods[actor]) if resolve is not None
                              else Controller(factory(), mode))
                learner = controller.learner
                if learner is not None:
                    identity = getattr(learner, "model", learner)
                    if any(c.learner is learner for c in controllers.values()):
                        raise ValueError("a learner cannot control multiple actors")
                    require_idle(identity)
                    learner.reset_episode(episode_id, binding.policy_seed, Mode(controller.mode))
                controllers[actor] = controller
                initial[actor] = deepcopy(_observation(state, actor))
            controller = controllers[actor]
            packets[actor] = (controller.agent if controller.agent is not None else
                              _PacketAgent(controller.learner, state.turn_limit - state.turn, domains,
                                           forecast=getattr(env, 'forecast', None)))
        runner = EpisodeOrchestrator(
            measured, assignments, policy_seed=policy_seed, actor_timeout_s=actor_timeout_s,
            # Distinct actor-local learners may share a model and its exploration RNG.
            actor_workers=1,
            turn_decision_timeout_s=2*actor_timeout_s,
            nation_agents={str(i): packets["nation", i] for i in state.nation_observations},
            settlement_agents={str(i): packets["settlement", i] for i in state.settlement_observations},
        )
        try:
            record = runner.run_turn(state)
        finally:
            # A timeout only ends the orchestrator wait. Drain or abandon before
            # reading the trace, bootstrapping, learning or reassigning a model.
            for packet in packets.values():
                if isinstance(packet, _PacketAgent):
                    packet.lease.close()
        result = record.result
        if result is None:
            return report("step_error", str(record.failure))
        extending = bool(pending)
        if extending:
            closure_turns += 1
        else:
            turns += 1
        closing = result.state
        truncated = turns == max_turns and not closing.episode_ended
        changed = {row["settlement_id"] for row in result.lifecycle["owner_changes"]}
        outcomes = {("nation", row.nation_id): row.results for row in result.nation_decisions}
        outcomes.update({("settlement", row.settlement_id): row.results for row in result.settlement_decisions})
        updates = []
        actual_boundary = []
        for choice in record.intent.choices:
            actor = choice.role, choice.entity_id
            after = _observation(closing, actor)
            transfer = choice.role == "settlement" and choice.entity_id in changed
            terminal = closing.episode_ended or after is None or transfer
            results = outcomes.get(actor, ())
            # The outgoing controller must not see the incoming owner's observation.
            visible = after
            if transfer and after is not None:
                visible = {"population": after["population"]} if "population" in after else {}
            feedback = reward(deepcopy(RewardContext(
                *actor, initial[actor], _observation(state, actor), visible, results, terminal, transfer,
            )))
            error = None if choice.status in ("submitted", "abstain") else choice.status
            controller = controllers[actor]
            learner = controller.learner
            trace = packets[actor].trace if learner is not None and error is None else ()
            steps = ()
            # Real joint packets keep the other actors' behaviour intact.
            # Only a pending actor can receive further credit. If its command
            # head reopened while another actor was forced, reuse the actual
            # on-policy choice, without learning any post-budget decisions.
            credit = not extending or actor in pending
            if extending and credit and trace and not trace[0].forced:
                first = trace[0]
                actual_boundary.append((learner, first.state, first.action.index))
                pending.remove(actor)
                credit = False
            if credit and learner is not None:
                steps = settle(
                    episode_id, state.turn, actor, trace,
                    trace[0].state if trace else _start(state, actor, domains),
                    None if terminal else _start(closing, actor, domains), feedback,
                    tuple(json.dumps(row, sort_keys=True) for row in results), discount,
                    truncated=truncated, owner_changed=transfer, error=error,
                )
                if periods[actor]:
                    steps = tuple(replace(step, control_period=periods[actor]) for step in steps)
                if retain_trajectories:
                    trajectories[actor].extend(steps)
            strategy = credit_assignment or (CreditAssignment.SARSA_LAMBDA
                                              if isinstance(learner, TDFalconLearner)
                                              else CreditAssignment.TURN_RETURN)
            sarsa = strategy == CreditAssignment.SARSA_LAMBDA
            totals[actor] += feedback.value
            metrics.append(Metrics(
                actor, state.turn, len(choice.actions), len(trace), sum(d.forced for d in trace),
                sum(d.stop and not d.forced for d in trace), int(error is not None),
                len(steps), feedback.value, totals[actor],
            ))
            if emit is not None:
                row = metrics[-1]
                emit(dict(
                    event="actor_turn", closure=extending, role=choice.role, actor_id=choice.entity_id,
                    turn=state.turn, period=periods[actor], status=choice.status,
                    credit_assignment=strategy.value,
                    commands=row.commands, decisions=row.decisions, forced=row.forced,
                    voluntary=row.decisions - row.forced, stops=row.stops, fallbacks=row.fallbacks,
                    invalid=int(error == "invalid_output"), reward=feedback.value,
                    components=dict(feedback.components), actions=list(choice.actions), results=list(results),
                    packet_ns=round((choice.elapsed_s or 0) * 1e9),
                    domain_ns=packets[actor].domain_ns if trace else 0,
                    raw_counts=[d.state.raw_count or len(d.state.head.valid_indices) for d in trace],
                    policy_counts=[len(d.state.head.valid_indices) for d in trace],
                ))
            if steps and controller.mode == Mode.TRAIN:
                selected = training_batch(steps, learner.max_q, strategy)
                if selected:
                    updates.append((learner, selected, sarsa))
            # After the lease has drained a SARSA fallback has no action, but
            # still carries a confirmed reward for the same control period.
            if terminal or (error == "timeout" and not sarsa):
                del controllers[actor]
                periods[actor] += 1
                del initial[actor]
        for learner, following, index in actual_boundary:
            learner.finish_rollout(following, index)
        for learner, selected, sarsa in updates:
            for step in selected:
                learner.observe_transition(step)
            learner.learn_trajectory(selected[::-1] if reverse and not sarsa else selected)
        if truncated or extending:
            pending.clear()
            boundary = []
            for learner, selected, sarsa in updates:
                last = selected[-1]
                if not (sarsa and last.truncated and isinstance(learner, TDFalconLearner)):
                    continue
                actor = last.role, last.actor_id
                if learner.eligibility.pending(actor):
                    pending.add(actor)
                    boundary.append((learner, last.next_state))
                else:
                    learner.finish_rollout(last.next_state, None)
            # If one actor has only STOP, the next joint step is required.
            # Defer all draws to that packet. Otherwise sample all boundary
            # actions before updating any shared model.
            if all(len(state_.head.valid_indices) > 1 for _, state_ in boundary):
                sampled = [(l, s, l.bootstrap_index(s)) for l, s in boundary]
                for learner, following, index in sampled:
                    learner.finish_rollout(following, index)
                pending.clear()
        if emit is not None:
            emit(dict(event="turn", turn=state.turn, rust_ns=measured.rust_ns,
                      closure=extending, turn_ns=perf_counter_ns() - started))
        if (truncated or extending) and not pending:
            return report("truncated")
        state = closing
    return report("terminated")
