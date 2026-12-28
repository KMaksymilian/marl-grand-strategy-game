"""Translate bounded semantic heads and frozen raw returns to TD-FALCON."""

import json
from collections.abc import Callable
from time import perf_counter_ns

from ..algorithms.td_falcon import Mode, Scale, TDFalcon
from ..episodes.transitions import Transition
from .eligibility import Eligibility
from .encoding import Encoder
from .context import family
from .sequential import DecisionState


class TDFalconLearner:
    """An injected model owns exploration, mode and knowledge across episodes."""

    def __init__(self, model: TDFalcon, encoder: Encoder, scale: Scale = Scale(100), *,
                 emit: Callable[[dict], None] | None = None, trace: bool = False,
                 lambda_environment: float = .95, lambda_internal: float = 1.,
                 trace_horizon_turns: int = 10):
        self.eligibility = Eligibility(lambda_environment, lambda_internal, trace_horizon_turns)
        if (encoder.state_dim, encoder.action_dim) != (model.config.state_dim, model.config.action_dim):
            raise ValueError("model dimensions differ from semantic schema")
        self.model = model
        self.encoder = encoder
        self.scale = scale
        self.emit = emit
        self.trace = trace
        self.observed = 0
        self.prior_reuse = 0
        self.opening_categories = len(model._nodes)
        self.created = {}

    @property
    def mode(self):
        return self.model.mode

    def reset_episode(self, episode_id: str, seed: int, mode: Mode) -> None:
        # Preserve the checkpoint RNG and reject accidental exploration in EVAL.
        if self.mode != Mode(mode):
            raise ValueError("controller and model mode differ")
        if self.mode == Mode.TRAIN:
            self.eligibility.reset()
        self.observed = 0

    def bootstrap_index(self, state: DecisionState) -> int:
        """Sample at a reset-only rollout boundary without logging an executed action."""
        return self.encoder.select_index(self.model, state)

    def select_action(self, state: DecisionState) -> int:
        if self.emit is None:
            return self.encoder.select_index(self.model, state)
        start = perf_counter_ns()
        explored = self.model._explored
        vector = self.encoder.state(state)
        encoded = perf_counter_ns()
        actions = self.encoder.legal(state)
        ready = perf_counter_ns()
        position = self.model.select_index(vector, actions)
        index = state.head.valid_indices[position]
        end = perf_counter_ns()
        event = dict(event="decision", index=index, categories=len(self.model._nodes),
                     explored=self.model._explored > explored,
                     state_ns=encoded-start,
                     actions_ns=ready-encoded, search_ns=end-ready)
        if self.trace:
            event["duplicates"] = len(actions)-len(set(actions))
            category, sm, am, q = self.model.inspect_action(vector, actions[position])
            observation = json.loads(state.observation)
            stage = state.head.stage
            event["recognized"] = category is not None or self.model.recognizes_state(vector)
            event.update(options=list(stage.options), value=stage.options[position],
                         parameter=stage.parameter, turn=observation.get("turn"),
                         decision=len(state.history), indices=list(state.head.valid_indices))
            if not state.history:
                for key in ("population", "gold", "happiness"):
                    event[key] = observation.get(key)
            event.update(category=category, state_match=sm, action_match=am, prediction=q)
        self.emit(event)
        # A synchronous sink cannot know its own cost until it returns.
        event["select_ns"] = perf_counter_ns()-start
        finished = getattr(self.emit, "selection_finished", None)
        if finished is not None:
            finished(event["select_ns"])
        return index

    def max_q(self, state: DecisionState) -> float:
        start = perf_counter_ns()
        raw = self.scale.decode(self.encoder.max_q(self.model, state))
        if self.emit is not None:
            self.emit(dict(event="bootstrap", bootstrap=raw, bootstrap_ns=perf_counter_ns()-start))
        return raw

    def observe_transition(self, transition: Transition) -> None:
        self.observed += 1

    def finish_rollout(self, state, action_index):
        if self.mode == Mode.TRAIN:
            if state is None:
                return not any(path.entries for path in self.eligibility.paths.values())
            self.eligibility.finish(self, state, action_index)
        return True

    def learn_trajectory(self, steps: tuple[Transition, ...]) -> None:
        if self.mode == Mode.EVAL:
            return
        if steps and steps[0].target is None:
            self.eligibility.accept(self, steps)
            return
        prepared = []
        for step in steps:
            if step.fallback or step.forced:
                continue
            if step.action is None or step.action.head != step.state.head or step.target is None:
                raise ValueError("expected selected action and frozen target")
            try:
                encoded = self.scale.encode(step.target)
            except ValueError as exc:
                context = dict(role=step.role, actor_id=step.actor_id, turn=step.turn_id,
                               decision=step.decision_index, target=step.target, bound=self.scale.bound)
                if self.emit is not None:
                    self.emit(dict(event="overflow", **context))
                raise ValueError(f"invalid raw target {context}") from exc
            prepared.append((step, self.encoder.state(step.state),
                             self.encoder.action(step.state, step.action.index), encoded))
        for step, state, action, target in prepared:
            if self.emit is None:
                self.model.learn(state, action, target)
                continue
            start = perf_counter_ns()
            category, q, new = self.model.learn_details(state, action, target)
            duration = perf_counter_ns()-start
            count = len(self.model._nodes)
            if category is None:
                key = family(step.state)
                self.created[key] = self.created.get(key, 0) + 1
            elif category < self.opening_categories:
                self.prior_reuse += 1
            self.emit(dict(event="update", turn=step.turn_id, decision=step.decision_index,
                           target=step.target, encoded_target=target, q_before=q, q_after=new,
                           abs_td=abs(target-q), change=abs(new-q), created=category is None,
                           categories=count, category=count-1 if category is None else category,
                           learn_ns=duration))
