"""Actor-local accumulating traces. One learner belongs to one environment."""
from dataclasses import dataclass, field
from time import perf_counter_ns

from ml_brain.training.transitions import Kind, Transition
from ml_brain.encoding.context import family


@dataclass
class Entry:
    edge: Transition
    state: tuple
    action: tuple
    strength: float = 1.
    updates: int = 0
    change: float = 0.


@dataclass
class Path:
    entries: list[Entry] = field(default_factory=list)
    reward: float = 0.
    discount: float = 1.
    decay: float = 1.
    last: Transition | None = None
    reward_turn: int = 0


class Eligibility:
    def __init__(self, environment, internal, horizon):
        if not (0 <= environment <= 1 and 0 <= internal <= 1):
            raise ValueError("lambda must be in [0,1]")
        if type(horizon) is not int or horizon < 1:
            raise ValueError("positive trace horizon required")
        self.environment = environment
        self.internal = internal
        self.horizon = horizon
        self.paths = {}
        self.closed = {}

    def reset(self):
        self.paths.clear()
        self.closed.clear()

    def accept(self, learner, steps):
        for edge in steps:
            actor = edge.role, edge.actor_id
            if self.closed.get(actor) == (edge.episode_id, edge.control_period):
                raise ValueError("closed SARSA control period")
            path = self.paths.setdefault(actor, Path())
            if path.last:
                prev = path.last
                if (prev.episode_id, prev.control_period) != (edge.episode_id, edge.control_period):
                    path = self.paths[actor] = Path()
                elif (edge.turn_id, edge.decision_index) <= (prev.turn_id, prev.decision_index):
                    raise ValueError("out-of-order SARSA trajectory")

            if not edge.forced and not edge.fallback:
                if edge.action is None or edge.action.head != edge.state.head:
                    raise ValueError("missing selected action")
                state = learner.encoder.state(edge.state)
                action = learner.encoder.action(edge.state, edge.action.index)
                if path.entries:
                    self._correct(learner, path, path.entries, (state, action))
                    for item in path.entries:
                        item.strength *= path.decay
                    path.entries = [item for item in path.entries if item.strength and
                                    edge.turn_id - item.edge.turn_id < self.horizon]
                path.entries.append(Entry(edge, state, action))
                path.reward, path.discount, path.decay = 0., 1., 1.

            internal = edge.kind in (Kind.PARAMETER, Kind.COMMAND)
            # A forced gap may outlive only part of the window. Close the
            # expiring prefix before admitting the next environment reward.
            if not internal and path.entries:
                expired = [item for item in path.entries
                           if edge.turn_id - item.edge.turn_id >= self.horizon]
                if expired:
                    self._correct(learner, path, expired, None, cutoff=True)
                    del path.entries[:len(expired)]
            path.last = edge
            if path.entries:
                if not internal or not edge.forced or edge.reward:
                    path.reward_turn = edge.turn_id
                path.reward += path.discount * edge.reward
                path.discount *= edge.discount
                path.decay *= edge.discount * (self.internal if internal else self.environment)
            if edge.terminated or edge.owner_changed:
                if path.entries:
                    self._correct(learner, path, path.entries, None)
                del self.paths[actor]
                self.closed[actor] = edge.episode_id, edge.control_period

    def pending(self, actor):
        path = self.paths.get(actor)
        return bool(path and path.entries)

    def finish(self, learner, state, index):
        if state is None:
            return
        actor = state.role, state.actor_id
        path = self.paths.get(actor)
        if path and path.entries:
            self._correct(learner, path, path.entries,
                          (learner.encoder.state(state), learner.encoder.action(state, index)))
        if path:
            self.closed[actor] = path.last.episode_id, path.last.control_period
        self.paths.pop(actor, None)

    @staticmethod
    def _correct(learner, path, entries, successor, cutoff=False):
        start = perf_counter_ns()
        model, scale = learner.model, learner.scale
        current = path.entries[-1]
        q = scale.decode(model.predict_q(current.state, current.action))
        following = scale.decode(model.predict_q(*successor)) if successor else 0.
        target = path.reward + path.discount * following
        delta = target - q
        encoded = delta / (2 * scale.bound)
        adapt = entries[-1] is current
        pairs = [(item.state, item.action, item.strength) for item in entries]
        count_before = len(model._nodes)
        results = model.correct_traces(pairs, encoded, adapt=adapt)
        if learner.emit is None:
            return
        category, before, after = results[-1]
        count = len(model._nodes)
        created = count > count_before
        if created:
            key = family(current.edge.state)
            learner.created[key] = learner.created.get(key, 0) + 1
        elif category is not None and category < learner.opening_categories:
            learner.prior_reuse += 1
        details = []
        last = path.last
        horizon = 0
        for item, (winner, old, new) in zip(entries, results, strict=True):
            age = path.reward_turn - item.edge.turn_id
            if old != new:
                horizon = max(horizon, age + 1)
            if not learner.trace:
                continue
            item.updates += 1
            item.change += new - old
            details.append(dict(turn=item.edge.turn_id, decision=item.edge.decision_index,
                                action=item.edge.action.index,
                                category=count-1 if created and item is current else winner,
                                trace_age_turns=age,
                                trace_strength=item.strength, q_before=old, q_after=new,
                                updates=item.updates, accumulated_q_change=item.change))
        learner.emit(dict(event="update", turn=current.edge.turn_id,
                          episode_id=current.edge.episode_id, role=current.edge.role,
                          actor_id=current.edge.actor_id, control_period=current.edge.control_period,
                          discount=path.discount, trace_decay=path.decay,
                          last_reward_raw=last.reward, terminated=last.terminated,
                          truncated=last.truncated, owner_changed=last.owner_changed,
                          decision=current.edge.decision_index, reward_raw=path.reward,
                          q_current=q, q_next_selected=following, td_error_raw=delta,
                          td_error_encoded=encoded, target=target,
                          encoded_target=.5 + target/(2*scale.bound),
                          q_before=before, q_after=after, abs_td=abs(encoded),
                          change=abs(after-before), created=created, categories=count,
                          category=count-1 if created else category,
                          active_trace_count=len(entries), historical_updates=len(entries)-int(adapt),
                          effective_horizon_turns=horizon,
                          elapsed_environment_turns=path.reward_turn-current.edge.turn_id,
                          kind=last.kind.value, cutoff=cutoff, traces=details,
                          learn_ns=perf_counter_ns()-start))
