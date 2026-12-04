"""Collect both roles' opening choices and commit one Rust batch per turn."""

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from copy import deepcopy
from dataclasses import dataclass
from math import isfinite
from threading import Thread
from time import monotonic
from typing import Literal, Protocol

from .agents import NationAgent, NationModelAgent, SettlementAgent, SettlementModelAgent
from .assignment import AgentBinding, AssignmentPolicy
from .codec import DecisionCodec, InvalidChoiceError
from .contracts import (
    Action, DecisionContext, JsonObject, NationDecision, Role, SettlementDecision,
    TurnRequestV2, TurnResponseV2, TurnStateV2,
)
from .environment import StepOutcomeUnknown, StepRejected, serialize_step_request

ChoiceStatus = Literal["unassigned", "abstain", "submitted", "timeout", "backend_error", "invalid_output"]


class EpisodeEnvironment(Protocol):
    def reset(self, seed: int | None = None) -> TurnStateV2: ...
    def step(self, request: TurnRequestV2) -> TurnResponseV2: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class ActorChoice:
    role: Role
    entity_id: int
    status: ChoiceStatus
    actions: tuple[Action, ...] = ()


@dataclass(frozen=True)
class TurnIntent:
    opening: TurnStateV2
    bindings: tuple[AgentBinding, ...]
    choices: tuple[ActorChoice, ...]
    request: TurnRequestV2
    request_bytes: bytes


@dataclass(frozen=True)
class StepFailure:
    status: Literal["step_rejected", "step_unknown"]
    turn: int
    message: str
    code: str | None = None


@dataclass(frozen=True)
class OutcomeHookError:
    binding: AgentBinding
    error_type: str


@dataclass(frozen=True)
class TurnRecord:
    intent: TurnIntent
    result: TurnResponseV2 | None = None
    failure: StepFailure | None = None
    outcome_hook_errors: tuple[OutcomeHookError, ...] = ()
    metrics: tuple[JsonObject, ...] = ()


@dataclass(frozen=True)
class EpisodeSummary:
    final_state: TurnStateV2
    turns: tuple[TurnRecord, ...]
    failure: StepFailure | None = None

    @property
    def completed(self) -> bool:
        return self.failure is None and self.final_state.episode_ended


class EpisodeJournal(Protocol):
    def start(self, opening: TurnStateV2) -> None: ...
    def append_intent(self, intent: TurnIntent) -> None: ...
    def append_result(self, result: TurnResponseV2) -> None: ...
    def append_metrics(self, metrics: Sequence[JsonObject]) -> None: ...
    def append_failure(self, failure: StepFailure) -> None: ...
    def finalize(self) -> None: ...


class TurnEvaluator(Protocol):
    def evaluate(
        self, intent: TurnIntent, result: TurnResponseV2
    ) -> Sequence[JsonObject]: ...


class EpisodeOrchestrator:
    def __init__(
        self,
        environment: EpisodeEnvironment,
        assignments: AssignmentPolicy,
        *,
        nation_agents: Mapping[str, NationAgent],
        settlement_agents: Mapping[str, SettlementAgent],
        policy_seed: int = 0,
        actor_timeout_s: float = 30,
        turn_decision_timeout_s: float = 60,
        journal: EpisodeJournal | None = None,
        evaluator: TurnEvaluator | None = None,
    ):
        for timeout in (actor_timeout_s, turn_decision_timeout_s):
            if not isfinite(timeout) or timeout <= 0:
                raise ValueError("decision timeouts must be positive finite seconds")
        assignments.validate(set(nation_agents), set(settlement_agents))
        if any(isinstance(agent, SettlementModelAgent) for agent in nation_agents.values()):
            raise ValueError("the nation registry contains a settlement model agent")
        if any(isinstance(agent, NationModelAgent) for agent in settlement_agents.values()):
            raise ValueError("the settlement registry contains a nation model agent")
        self._environment = environment
        self._assignments = assignments
        self._nation_agents = dict(nation_agents)
        self._settlement_agents = dict(settlement_agents)
        if type(policy_seed) is not int:
            raise ValueError("policy seed must be an integer")
        self._policy_seed = policy_seed
        self._actor_timeout_s = actor_timeout_s
        self._turn_decision_timeout_s = turn_decision_timeout_s
        self._journal = journal
        self._evaluator = evaluator
        self._codec = DecisionCodec()
        self._pending: dict[int, Future[tuple[float, object | BaseException, bool]]] = {}

    def run_episode(self, seed: int | None = None) -> EpisodeSummary:
        state = self._environment.reset(seed)
        if self._journal is not None:
            self._journal.start(deepcopy(state))
        records = []
        while not state.episode_ended:
            record = self.run_turn(state)
            records.append(record)
            if record.result is None:
                return EpisodeSummary(state, tuple(records), record.failure)
            state = record.result.state
        if self._journal is not None:
            self._journal.finalize()
        return EpisodeSummary(state, tuple(records))

    def run_turn(self, opening: TurnStateV2) -> TurnRecord:
        if opening.episode_ended:
            raise ValueError("cannot collect choices after the episode has ended")
        deadline = monotonic() + self._turn_decision_timeout_s
        bindings = self._assignments.resolve(opening, self._policy_seed)
        by_actor = {(binding.role, binding.entity_id): binding for binding in bindings}
        nations = tuple(
            self._collect("nation", entity_id, by_actor.get(("nation", entity_id)), opening, deadline)
            for entity_id in sorted(opening.nation_observations)
        )
        settlements = tuple(
            self._collect("settlement", entity_id, by_actor.get(("settlement", entity_id)), opening, deadline)
            for entity_id in sorted(opening.settlement_observations)
        )
        request = TurnRequestV2(
            opening.turn,
            tuple(NationDecision(choice.entity_id, choice.actions) for choice in nations if choice.actions),
            tuple(SettlementDecision(choice.entity_id, choice.actions) for choice in settlements if choice.actions),
        )
        intent = TurnIntent(opening, bindings, nations + settlements, request, serialize_step_request(request))
        if self._journal is not None:
            self._journal.append_intent(deepcopy(intent))

        try:
            result = self._environment.step(request)
        except StepRejected as error:
            failure = StepFailure("step_rejected", opening.turn, str(error), error.code)
        except StepOutcomeUnknown as error:
            self._environment.close()
            failure = StepFailure("step_unknown", opening.turn, str(error))
        else:
            return self._confirm(intent, result, by_actor)

        if self._journal is not None:
            self._journal.append_failure(failure)
        return TurnRecord(intent, failure=failure)

    def _collect(
        self,
        role: Role,
        entity_id: int,
        binding: AgentBinding | None,
        opening: TurnStateV2,
        turn_deadline: float,
    ) -> ActorChoice:
        if binding is None:
            return ActorChoice(role, entity_id, "unassigned")
        deadline = min(turn_deadline, monotonic() + self._actor_timeout_s)
        if monotonic() >= deadline:
            return ActorChoice(role, entity_id, "timeout")

        if role == "nation":
            agent = self._nation_agents[binding.agent_key]
            action_types = opening.nation_action_types
            observation = deepcopy(opening.nation_observations[entity_id])
        else:
            agent = self._settlement_agents[binding.agent_key]
            action_types = opening.settlement_action_types
            observation = deepcopy(opening.settlement_observations[entity_id])

        context = DecisionContext(opening.turn, entity_id, role, action_types, binding.policy_seed, deadline)
        worker = agent.backend if isinstance(agent, (NationModelAgent, SettlementModelAgent)) else agent
        try:
            choice = self._call_until(id(worker), lambda: agent.decide(observation, context), deadline)
            normalized = self._codec.validate(choice, role, action_types)
        except TimeoutError:
            return ActorChoice(role, entity_id, "timeout")
        except InvalidChoiceError:
            return ActorChoice(role, entity_id, "invalid_output")
        except Exception:
            return ActorChoice(role, entity_id, "backend_error")

        if normalized["kind"] == "abstain":
            return ActorChoice(role, entity_id, "abstain")
        return ActorChoice(role, entity_id, "submitted", tuple(normalized["actions"]))

    def _call_until(self, worker_id: int, decide: Callable[[], object], deadline: float) -> object:
        previous = self._pending.get(worker_id)
        if monotonic() >= deadline or (previous is not None and not previous.done()):
            raise TimeoutError("decision worker unavailable before deadline")

        future: Future[tuple[float, object | BaseException, bool]] = Future()
        self._pending[worker_id] = future

        def run() -> None:
            try:
                choice = decide()
            except BaseException as error:
                future.set_result((monotonic(), error, False))
            else:
                future.set_result((monotonic(), choice, True))

        # A provider may miss its deadline. A daemon can finish late without blocking
        # the episode or starting another call on the same agent or shared backend.
        try:
            Thread(target=run, daemon=True).start()
        except BaseException:
            self._pending.pop(worker_id)
            raise
        try:
            completed_at, choice, succeeded = future.result(timeout=max(0, deadline - monotonic()))
            if completed_at >= deadline:
                raise TimeoutError("decision arrived after its deadline")
            if not succeeded:
                assert isinstance(choice, BaseException)
                raise choice
            return choice
        finally:
            if future.done():
                self._pending.pop(worker_id)

    def _confirm(
        self,
        intent: TurnIntent,
        result: TurnResponseV2,
        bindings: Mapping[tuple[Role, int], AgentBinding],
    ) -> TurnRecord:
        if self._journal is not None:
            self._journal.append_result(deepcopy(result))
        metrics = ()
        if self._evaluator is not None:
            metrics = tuple(self._evaluator.evaluate(deepcopy(intent), deepcopy(result)))
        if self._journal is not None and self._evaluator is not None:
            self._journal.append_metrics(deepcopy(metrics))

        hook_errors = []
        for role, entity_id, own_result in (
            *(("nation", row.nation_id, row) for row in result.nation_decisions),
            *(("settlement", row.settlement_id, row) for row in result.settlement_decisions),
        ):
            binding = bindings[(role, entity_id)]
            agents = self._nation_agents if role == "nation" else self._settlement_agents
            hook = getattr(agents[binding.agent_key], "on_outcome", None)
            if hook is not None:
                try:
                    hook(deepcopy(own_result))
                except Exception as error:
                    hook_errors.append(OutcomeHookError(binding, type(error).__name__))
        return TurnRecord(intent, result, outcome_hook_errors=tuple(hook_errors), metrics=metrics)
