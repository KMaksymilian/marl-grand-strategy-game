"""Collect both roles' opening choices and commit one Rust batch per turn."""

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass, field, replace
from math import isfinite
from threading import Lock, Thread
from time import monotonic, perf_counter
from typing import Literal, Protocol

from ml_brain.policies.agents import NationAgent, NationModelAgent, SettlementAgent, SettlementModelAgent
from ml_brain.policies.assignment import AgentBinding, AssignmentPolicy
from ml_brain.policies.rl import MaskedAgent, RLAgent
from ml_brain.backends.base import CallMetrics, ModelReply
from ml_brain.encoding.language_models.codec import DecisionCodec, InvalidChoiceError
from ml_brain.connection.contracts import (
    DEFAULT_COMMAND_LIMIT, Action, DecisionContext, JsonObject, NationDecision, NationObservation, Role,
    SettlementDecision, SettlementObservation, TurnRequest, TurnResponse, TurnState,
)
from ml_brain.connection.environment import StepOutcomeUnknown, StepRejected, serialize_step_request

ChoiceStatus = Literal["unassigned", "abstain", "submitted", "timeout", "backend_error", "invalid_output"]
_WorkerKey = int | tuple[int, Role, int]


def _worker_key(agent: NationAgent | SettlementAgent, role: Role, entity_id: int) -> _WorkerKey:
    """Only explicitly concurrent backends may share a worker across actors."""
    if isinstance(agent, (NationModelAgent, SettlementModelAgent)):
        if getattr(agent.backend, "concurrent_decisions", False) is True:
            return id(agent.backend), role, entity_id
        return id(agent.backend)
    if isinstance(agent, (RLAgent, MaskedAgent)):
        # Two registrations may hold distinct bound methods on one policy.
        return id(getattr(agent.select, "__self__", agent.select))
    return id(agent)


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
    calls: tuple[CallMetrics, ...] = field(default=(), compare=False)
    catalog_hit: bool | None = field(default=None, compare=False)
    queue_s: float = field(default=0.0, compare=False)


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
        actor_workers: int = 1,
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
        if type(actor_workers) is not int or not 1 <= actor_workers <= 64:
            raise ValueError("actor_workers must be an integer from 1 to 64")
        self._actor_workers = actor_workers
        self._actor_timeout_s = actor_timeout_s
        self._turn_decision_timeout_s = turn_decision_timeout_s
        self._journal = journal
        self._evaluator = evaluator
        self._codec = DecisionCodec()
        self._pending: set[_WorkerKey] = set()
        self._pending_lock = Lock()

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
        choices = self._collect_opening(opening, by_actor, deadline)
        request = TurnRequest(
            opening.turn,
            tuple(NationDecision(c.entity_id, c.actions) for c in choices if c.role == "nation" and c.actions),
            tuple(SettlementDecision(c.entity_id, c.actions) for c in choices if c.role == "settlement" and c.actions),
        )
        intent = TurnIntent(opening, bindings, choices, request, serialize_step_request(request))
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

    def _collect_opening(
        self, opening: TurnState, bindings: Mapping[tuple[Role, int], AgentBinding], deadline: float,
    ) -> tuple[ActorChoice, ...]:
        """Resolve seeds before scheduling and restore roster order before submission."""
        roster: list[tuple[Role, int]] = [
            *(("nation", entity) for entity in sorted(opening.nation_observations)),
            *(("settlement", entity) for entity in sorted(opening.settlement_observations)),
        ]
        if self._actor_workers == 1:
            return tuple(self._collect(*actor, bindings.get(actor), opening, deadline) for actor in roster)

        # A single task owns all calls on a stateful worker, including across roles.
        # Other workers can run without waiting for that worker's earlier actors.
        queued_at = monotonic(), perf_counter()
        groups: dict[_WorkerKey, list[AgentBinding]] = {}
        for binding in bindings.values():
            registry = self._nation_agents if binding.role == "nation" else self._settlement_agents
            key = _worker_key(registry[binding.agent_key], binding.role, binding.entity_id)
            groups.setdefault(key, []).append(binding)

        def collect_group(group: list[AgentBinding]) -> list[ActorChoice]:
            return [
                self._collect(b.role, b.entity_id, b, opening, deadline, queued_at) for b in group
            ]

        with ThreadPoolExecutor(max_workers=self._actor_workers) as pool:
            results = {
                (choice.role, choice.entity_id): choice
                for group in pool.map(collect_group, groups.values()) for choice in group
            }
        return tuple(results[actor] if actor in results else ActorChoice(*actor, "unassigned") for actor in roster)

    def _collect(
        self,
        role: Role,
        entity_id: int,
        binding: AgentBinding | None,
        opening: TurnState,
        turn_deadline: float,
        queued_at: tuple[float, float] | None = None,
    ) -> ActorChoice:
        """Resolve one actor's assignment and collect its decision within both actor and turn deadlines."""
        if binding is None:
            return ActorChoice(role, entity_id, "unassigned")
        now = monotonic()
        measured_at = perf_counter()
        deadline_origin, started = queued_at or (now, measured_at)
        queue_s = measured_at - started
        deadline = min(turn_deadline, deadline_origin + self._actor_timeout_s)
        if now >= deadline:
            return ActorChoice(role, entity_id, "timeout", elapsed_s=queue_s, queue_s=queue_s)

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
        return self._invoke_agent(agent, observation, context, started, queue_s)

    def _invoke_agent(
        self, agent: NationAgent | SettlementAgent, observation: NationObservation | SettlementObservation,
        context: DecisionContext, started: float, queue_s: float,
    ) -> ActorChoice:
        """Run the agent within its deadline and record elapsed seconds and provider token counts."""
        role, entity_id = context.role, context.entity_id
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
            choice = self._call_until(_worker_key(agent, role, entity_id), decide, context.deadline)
            status, actions = self._normalize_choice(choice, context)
        except TimeoutError:
            status, actions = "timeout", ()
        except InvalidChoiceError:
            status, actions = "invalid_output", ()
        except Exception:
            status, actions = "backend_error", ()
        # A late callback may update reply while the caller records the timeout.
        usage = reply or ModelReply("")
        return ActorChoice(
            role, entity_id, status, actions, perf_counter() - started,
            input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
            api_calls=usage.api_calls, model=usage.model, calls=usage.calls,
            catalog_hit=usage.catalog_hit, queue_s=queue_s,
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

    def _call_until(self, worker_id: _WorkerKey, decide: Callable[[], object], deadline: float) -> object:
        """Run one decision per worker at a time and accept its result only before the deadline."""
        future: Future[tuple[float, object | BaseException, bool]] = Future()
        with self._pending_lock:
            saturated = self._actor_workers > 1 and len(self._pending) >= self._actor_workers
            if monotonic() >= deadline or worker_id in self._pending or saturated:
                raise TimeoutError("decision worker unavailable before deadline")
            self._pending.add(worker_id)

        def run() -> None:
            """Publish the decision or exception with its completion time for the waiting caller."""
            try:
                if monotonic() >= deadline:
                    raise TimeoutError("decision deadline elapsed")
                choice = decide()
            except BaseException as error:
                outcome = (monotonic(), error, False)
            else:
                outcome = (monotonic(), choice, True)
            with self._pending_lock:
                self._pending.remove(worker_id)
            future.set_result(outcome)

        # A provider may miss its deadline. A daemon can finish late without blocking
        # the episode or starting another call on the same agent or shared backend.
        try:
            Thread(target=run, daemon=True).start()
        except BaseException:
            with self._pending_lock:
                self._pending.remove(worker_id)
            raise
        # A Windows timed wait can expire before the next monotonic clock tick.
        while True:
            try:
                completed_at, choice, succeeded = future.result(timeout=max(0, deadline - monotonic()))
                break
            except TimeoutError:
                if monotonic() >= deadline:
                    raise
        if completed_at >= deadline:
            raise TimeoutError("decision arrived after its deadline")
        if not succeeded:
            assert isinstance(choice, BaseException)
            raise choice
        return choice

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
