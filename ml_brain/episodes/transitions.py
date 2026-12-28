"""Immutable actor-local traces and their learning view."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from math import isfinite

from ..contracts import Role
from ..policies.numeric import Selection
from ..policies.sequential import Decision, DecisionState
from .rewards import Reward

Actor = tuple[Role, int]


class CreditAssignment(str, Enum):
    SARSA_LAMBDA = "sarsa_lambda"
    TURN_RETURN = "turn_return"
    ONE_STEP_TD = "one_step_td"


class Kind(str, Enum):
    PARAMETER = "parameter"
    COMMAND = "command"
    TURN = "turn"
    TERMINAL = "terminal"
    TRUNCATED = "truncated"


@dataclass(frozen=True)
class Discount:
    internal: float = 1.0
    environment: float = 0.99
    terminal: float = 0.0

    def __post_init__(self):
        if not (0 <= self.internal <= 1 and 0 <= self.environment <= 1 and self.terminal == 0):
            raise ValueError("discounts must be in [0,1] and terminal discount must be zero")


@dataclass(frozen=True)
class Transition:
    episode_id: str
    turn_id: int
    role: Role
    actor_id: int
    decision_index: int
    state: DecisionState
    action: Selection | None
    next_state: DecisionState | None
    kind: Kind
    reward: float
    discount: float
    forced: bool = False
    stop: bool = False
    error: str | None = None
    feedback: Reward | None = None
    results: tuple[str, ...] = ()
    owner_changed: bool = False
    target: float | None = None
    control_period: int = 0

    @property
    def fallback(self) -> bool:
        return self.error is not None

    @property
    def terminated(self) -> bool:
        return self.kind == Kind.TERMINAL

    @property
    def truncated(self) -> bool:
        return self.kind == Kind.TRUNCATED

    @property
    def decision_stage(self) -> str:
        return self.state.head.stage.parameter

    @property
    def action_mask(self) -> tuple[int, ...] | range:
        return self.state.head.valid_indices

    @property
    def next_action_mask(self) -> tuple[int, ...] | range:
        return () if self.next_state is None else self.next_state.head.valid_indices


def settle(episode_id: str, turn: int, actor: Actor, decisions: tuple[Decision, ...],
           opening: DecisionState, following: DecisionState | None, feedback: Reward,
           results: tuple[str, ...], discount: Discount, *, truncated: bool = False,
           owner_changed: bool = False, error: str | None = None) -> tuple[Transition, ...]:
    """Close exactly one edge per confirmed packet, including emergency abstentions."""
    if bool(decisions) == (error is not None):
        raise ValueError("expected either a complete trace or a fallback")
    for state in (opening, following, *(decision.state for decision in decisions)):
        if state is not None and (state.role, state.actor_id) != actor:
            raise ValueError("transition crosses actors")
    steps = []
    for index, (current, successor) in enumerate(zip(decisions, decisions[1:])):
        kind = Kind.COMMAND if successor.state.head.stage.parameter == "type" else Kind.PARAMETER
        steps.append(Transition(
            episode_id, turn, *actor, index, current.state, current.action,
            successor.state, kind, 0.0, discount.internal, current.forced, current.stop,
        ))
    last = decisions[-1] if decisions else None
    kind = Kind.TERMINAL if following is None else Kind.TRUNCATED if truncated else Kind.TURN
    steps.append(Transition(
        episode_id, turn, *actor, len(steps), last.state if last else opening,
        last.action if last else None, following, kind, feedback.value,
        discount.terminal if following is None else discount.environment,
        last.forced if last else False, last.stop if last else False,
        error, feedback, results, owner_changed,
    ))
    return tuple(steps)


def _validate_packet(steps: tuple[Transition, ...]) -> None:
    for index, step in enumerate(steps):
        if (step.decision_index != index or step.episode_id != steps[0].episode_id
                or step.turn_id != steps[0].turn_id or step.role != steps[0].role
                or step.actor_id != steps[0].actor_id
                or step.control_period != steps[0].control_period):
            raise ValueError("expected one ordered actor packet")


def learning_steps(steps: tuple[Transition, ...]) -> tuple[Transition, ...]:
    """Fold forced suffixes into the preceding selectable edge, retaining its return."""
    _validate_packet(steps)
    selected = []
    for step in steps:
        if step.fallback:
            continue
        if not step.forced:
            selected.append(step)
        elif selected:
            previous = selected[-1]
            selected[-1] = replace(
                previous, next_state=step.next_state, kind=step.kind,
                reward=previous.reward + previous.discount * step.reward,
                discount=previous.discount * step.discount, results=step.results,
                feedback=step.feedback, owner_changed=step.owner_changed,
            )
    return tuple(selected)


def training_batch(steps: tuple[Transition, ...], max_q: Callable[[DecisionState], float],
                   strategy: CreditAssignment = CreditAssignment.TURN_RETURN) -> tuple[Transition, ...]:
    """Keep SARSA edges chronological and intact. Legacy strategies freeze targets."""
    strategy = CreditAssignment(strategy)
    if strategy == CreditAssignment.SARSA_LAMBDA:
        _validate_packet(steps)
        return steps
    selected = learning_steps(steps)
    if not selected:
        return ()

    def target(edge: Transition) -> float:
        value = edge.reward
        if edge.next_state is not None and edge.discount:
            value += edge.discount * max_q(edge.next_state)
        if not isfinite(value):
            raise ValueError("non-finite learning target")
        return value

    if strategy == CreditAssignment.TURN_RETURN:
        # Use the actual environment edge even when a forced STOP was folded.
        shared = target(steps[-1])
        return tuple(replace(step, target=shared) for step in selected)
    return tuple(replace(step, target=target(step)) for step in selected)
