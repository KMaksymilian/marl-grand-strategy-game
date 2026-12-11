"""Collect both roles' opening choices and commit one Rust batch per turn."""

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from copy import deepcopy
from dataclasses import dataclass, field, replace
from math import isfinite
from threading import Thread
from time import monotonic, perf_counter
from typing import Literal, Protocol

from .policies.agents import NationAgent, NationModelAgent, SettlementAgent, SettlementModelAgent
from .policies.assignment import AgentBinding, AssignmentPolicy
from .policies.rl import RLAgent
from .backends.base import ModelReply
from .policies.codec import DecisionCodec, InvalidChoiceError
from .contracts import (
    DEFAULT_COMMAND_LIMIT, Action, DecisionContext, JsonObject, NationDecision, NationObservation, Role,
    SettlementDecision, SettlementObservation, TurnRequest, TurnResponse, TurnState,
)
from .environment import StepOutcomeUnknown, StepRejected, serialize_step_request

ChoiceStatus = Literal["unassigned", "abstain", "submitted", "timeout", "backend_error", "invalid_output"]


class EpisodeEnvironment(Protocol):
    def reset(self, seed: int | None = None) -> TurnState:
        """Reset the episode with the optional seed and return its initial state."""
        ...

    def step(self, request: TurnRequest) -> TurnResponse:
        """Apply one batch of decisions and return the resulting state and outcomes."""
        ...

    def close(self) -> None:
        """Release the resources held by the episode environment."""
        ...


@dataclass(frozen=True)
class ActorChoice:
    role: Role
    entity_id: int
    status: ChoiceStatus
    actions: tuple[Action, ...] = ()
    elapsed_s: float | None = field(default=None, compare=False)
    input_tokens: int | None = field(default=None, compare=False)
    output_tokens: int | None = field(default=None, compare=False)
    api_calls: int | None = field(default=None, compare=False)
    model: str | None = field(default=None, compare=False)


@dataclass(frozen=True)
class TurnIntent:
    opening: TurnState
    bindings: tuple[AgentBinding, ...]
    choices: tuple[ActorChoice, ...]
    request: TurnRequest
    request_bytes: bytes
    elapsed_s: float | None = field(default=None, compare=False)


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
    result: TurnResponse | None = None
    failure: StepFailure | None = None
    outcome_hook_errors: tuple[OutcomeHookError, ...] = ()
    metrics: tuple[JsonObject, ...] = ()


@dataclass(frozen=True)
class EpisodeSummary:
    final_state: TurnState
    turns: tuple[TurnRecord, ...]
    failure: StepFailure | None = None

    @property
    def completed(self) -> bool:
        """Indicate whether the episode reached its terminal state without a step failure."""
        return self.failure is None and self.final_state.episode_ended


class EpisodeJournal(Protocol):
    def start(self, opening: TurnState) -> None:
        """Record the initial episode state before turn collection begins."""
        ...

    def append_intent(self, intent: TurnIntent) -> None:
        """Persist the intended turn request before submitting it to the environment."""
        ...

    def append_result(self, result: TurnResponse) -> None:
        """Record the confirmed outcome of the submitted turn request."""
        ...

    def append_metrics(self, metrics: Sequence[JsonObject]) -> None:
        """Record the metric rows calculated for the confirmed turn."""
        ...

    def append_failure(self, failure: StepFailure) -> None:
        """Record why the submitted turn could not be confirmed."""
        ...

    def finalize(self) -> None:
        """Finalize the journal after the episode reaches its terminal state."""
        ...


class TurnEvaluator(Protocol):
    def evaluate(
        self, intent: TurnIntent, result: TurnResponse
    ) -> Sequence[JsonObject]:
        """Calculate metric rows from the submitted intent and the confirmed result."""
        ...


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
        """Validate the assignments and timeouts and initialize the episode runner and its optional hooks."""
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
        """Reset the environment and run turns until the episode ends or a step fails."""
        validate_run = getattr(self._journal, "validate_run", None)
        if validate_run is not None:
            validate_run(self._environment, self._assignments, self._policy_seed, seed)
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

    def run_turn(self, opening: TurnState) -> TurnRecord:
        """Collect both roles' decisions from one opening state and submit them as a single batch."""
        if opening.episode_ended:
            raise ValueError("cannot collect choices after the episode has ended")
        started = perf_counter()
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
        request = TurnRequest(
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
            return self._confirm(replace(intent, elapsed_s=perf_counter() - started), result, by_actor)

        if self._journal is not None:
            self._journal.append_failure(failure)
        return TurnRecord(replace(intent, elapsed_s=perf_counter() - started), failure=failure)

    def _collect(
        self,
        role: Role,
        entity_id: int,
        binding: AgentBinding | None,
        opening: TurnState,
        turn_deadline: float,
    ) -> ActorChoice:
        """Resolve one actor's assignment and collect its decision within both actor and turn deadlines."""
        if binding is None:
            return ActorChoice(role, entity_id, "unassigned")
        started = perf_counter()
        now = monotonic()
        deadline = min(turn_deadline, now + self._actor_timeout_s)
        if now >= deadline:
            return ActorChoice(role, entity_id, "timeout")

        if role == "nation":
            agent = self._nation_agents[binding.agent_key]
            action_types = opening.nation_action_types
            observation = deepcopy(opening.nation_observations[entity_id])
        else:
            agent = self._settlement_agents[binding.agent_key]
            action_types = opening.settlement_action_types
            observation = deepcopy(opening.settlement_observations[entity_id])

        contract = opening.decision_contract
        candidates = None
        if contract is not None:
            candidates = contract.nations[entity_id] if role == "nation" else contract.settlements[entity_id]
        context = DecisionContext(
            opening.turn, entity_id, role, action_types, binding.policy_seed, deadline,
            command_limit=contract.command_limit if contract is not None else DEFAULT_COMMAND_LIMIT,
            candidates=deepcopy(candidates),
            decision_contract_version=contract.version if contract is not None else 1,
        )
        return self._invoke_agent(agent, observation, context, started)

    def _invoke_agent(
        self, agent: NationAgent | SettlementAgent, observation: NationObservation | SettlementObservation,
        context: DecisionContext, started: float,
    ) -> ActorChoice:
        """Run the agent within its deadline and record elapsed seconds and provider token counts."""
        role, entity_id = context.role, context.entity_id
        if isinstance(agent, (NationModelAgent, SettlementModelAgent)):
            worker = agent.backend
        elif isinstance(agent, RLAgent):
            worker = agent.select
        else:
            worker = agent
        reply: ModelReply | None = None

        def capture(value: ModelReply) -> None:
            """Keep the provider reply so the resulting choice can include its token counts."""
            nonlocal reply
            reply = value

        def decide() -> object:
            """Call the agent with the opening observation and capture provider usage when available."""
            if isinstance(agent, (NationModelAgent, SettlementModelAgent)):
                return agent.decide(observation, context, on_reply=capture)
            return agent.decide(observation, context)

        try:
            choice = self._call_until(id(worker), decide, context.deadline)
            status, actions = self._normalize_choice(choice, context)
        except TimeoutError:
            status, actions = "timeout", ()
        except InvalidChoiceError:
            status, actions = "invalid_output", ()
        except Exception:
            status, actions = "backend_error", ()
        return ActorChoice(
            role, entity_id, status, actions, perf_counter() - started,
            input_tokens=reply.input_tokens if reply is not None else None,
            output_tokens=reply.output_tokens if reply is not None else None,
            api_calls=reply.api_calls if reply is not None else None,
            model=reply.model if reply is not None else None,
        )

    def _normalize_choice(
        self, choice: object, context: DecisionContext,
    ) -> tuple[ChoiceStatus, tuple[Action, ...]]:
        """Validate a choice against the role's action types and classify it for the turn record."""
        normalized = self._codec.validate(
            choice, context.role, context.allowed_action_types, command_limit=context.command_limit,
        )
        if normalized["kind"] == "actions":
            return "submitted", tuple(normalized["actions"])
        return "abstain", ()

    def _call_until(self, worker_id: int, decide: Callable[[], object], deadline: float) -> object:
        """Run one decision per worker at a time and accept its result only before the deadline."""
        previous = self._pending.get(worker_id)
        if monotonic() >= deadline or (previous is not None and not previous.done()):
            raise TimeoutError("decision worker unavailable before deadline")

        future: Future[tuple[float, object | BaseException, bool]] = Future()
        self._pending[worker_id] = future

        def run() -> None:
            """Publish the decision or exception with its completion time for the waiting caller."""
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
        result: TurnResponse,
        bindings: Mapping[tuple[Role, int], AgentBinding],
    ) -> TurnRecord:
        """Record the confirmed result and metrics and notify agents of their own outcomes."""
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
