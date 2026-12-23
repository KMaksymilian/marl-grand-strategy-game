"""Fusion ART primitives and deterministic committed-node search."""
from collections.abc import Sequence
from dataclasses import dataclass
from math import fsum, nextafter
from sys import float_info

Vector = tuple[float, ...]
Input = Sequence[float]


def number(x: float) -> float:
    if type(x) not in (int, float) or not -float_info.max <= x <= float_info.max:
        raise ValueError("expected finite number")
    return float(x)


def unit(x: float) -> float:
    if not 0 <= number(x) <= 1:
        raise ValueError("expected [0,1]")
    return float(x)


def vector(x: Input, size: int | None = None) -> Vector:
    if not isinstance(x, Sequence) or not x or (size is not None and len(x) != size):
        raise ValueError("invalid vector dimension")
    return tuple(map(unit, x))


def normalize(x: Input, low: float, high: float) -> Vector:
    width = number(number(high) - number(low))
    if width <= 0 or not x:
        raise ValueError("invalid range or empty input")
    if any(not low <= number(v) <= high for v in x):
        raise ValueError("feature outside configured range")
    return tuple((v-low)/width for v in x)


def complement(x: Input) -> Vector:
    values = vector(x)
    return values + tuple(1-v for v in values)


def fuzzy_and(x: Input, w: Input) -> Vector:
    return tuple(map(min, vector(x), vector(w, len(x))))


def l1(x: Input) -> float:
    return fsum(abs(number(v)) for v in x)


def choice(x: Input, w: Input, alpha: float) -> float:
    if number(alpha) <= 0:
        raise ValueError("alpha must be positive")
    return l1(fuzzy_and(x, w)) / (alpha + l1(w))


def match(x: Input, w: Input) -> float:
    overlap = l1(fuzzy_and(x, w))
    return overlap / l1(x) if any(x) else 1.0


def update(x: Input, w: Input, beta: float) -> Vector:
    unit(beta)
    return tuple((1-beta)*old + beta*small for old, small in zip(w, fuzzy_and(x, w)))


@dataclass(frozen=True)
class Config:
    state_dim: int
    action_dim: int
    initial_q: float = .5
    alpha_td: float = .5
    epsilon_start: float = .2
    epsilon_end: float = .02
    epsilon_steps: int = 1000
    seed: int = 0
    state_vigilance: float = .75
    action_vigilance: float = 1.
    state_alpha: float = .001
    action_alpha: float = .001
    state_share: float = .5
    state_beta: float = 1.
    action_beta: float = 1.
    tracking: bool = False
    saturation: float = .01
    backend: str = "python"
    device: str | None = None

    def __post_init__(self):
        if self.backend not in ("python", "cpu", "cuda", "auto"):
            raise ValueError("unknown ART backend")
        if self.backend == "python" and self.device is not None:
            raise ValueError("python backend takes no device")
        for n in self.state_dim, self.action_dim, self.epsilon_steps:
            if type(n) is not int or n <= 0:
                raise ValueError("expected positive dimension or schedule length")
        if type(self.seed) is not int or type(self.tracking) is not bool:
            raise ValueError("invalid seed or tracking")
        for v in (self.initial_q, self.alpha_td, self.epsilon_start, self.epsilon_end,
                  self.state_vigilance, self.action_vigilance, self.state_share,
                  self.state_beta, self.action_beta, self.saturation):
            unit(v)
        if min(number(self.state_alpha), number(self.action_alpha)) <= 0 or self.saturation >= .5:
            raise ValueError("invalid choice parameter or saturation threshold")


@dataclass(frozen=True)
class Category:
    state: Vector
    action: Vector
    value: Vector


def search(nodes: list[Category], s: Vector, a: Vector, cfg: Config) -> tuple[int | None, int]:
    # Inputs and stored weights have already passed boundary validation.
    def overlap(x, w):
        return fsum(map(min, x, w))

    ranked = []
    for i, node in enumerate(nodes):
        sm = overlap(s, node.state)
        am = overlap(a, node.action)
        score = (cfg.state_share * sm / (cfg.state_alpha + fsum(node.state))
                 + (1-cfg.state_share) * am / (cfg.action_alpha + fsum(node.action)))
        ranked.append((-score, i, sm/cfg.state_dim, am/cfg.action_dim))
    rho = cfg.state_vigilance
    for resets, (_, i, ms, ma) in enumerate(sorted(ranked)):
        state_ok = s == nodes[i].state if rho == 1 else ms >= rho
        action_ok = a == nodes[i].action if cfg.action_vigilance == 1 else ma >= cfg.action_vigilance
        if state_ok and action_ok:
            return i, resets
        if cfg.tracking:
            rho = max(rho, min(1., nextafter(ms, 1.)))
    return None, len(nodes)


def winners(nodes: list[Category], s: Vector, actions: Sequence[Vector],
            cfg: Config) -> tuple[int | None, ...]:
    """Reuse the state channel only for this decision, never across updates."""
    if cfg.tracking:
        # Even rejected categories affect subsequent thresholds.
        return tuple(search(nodes, s, a, cfg)[0] for a in actions)

    eligible = []
    for i, node in enumerate(nodes):
        sm = fsum(map(min, s, node.state))
        if cfg.state_vigilance == 1:
            if s != node.state:
                continue
        elif sm / cfg.state_dim < cfg.state_vigilance:
            continue
        activation = cfg.state_share * sm / (cfg.state_alpha + fsum(node.state))
        eligible.append((i, node.action, activation, cfg.action_alpha + fsum(node.action)))

    def winner(a):
        best, index = -1., None
        for i, weights, activation, denominator in eligible:
            am = fsum(map(min, a, weights))
            if cfg.action_vigilance == 1:
                if a != weights:
                    continue
            elif am / cfg.action_dim < cfg.action_vigilance:
                continue
            score = activation + (1-cfg.state_share) * am / denominator
            if score > best:  # Stable first maximum, as in sorted((-score, i, ...)).
                best, index = score, i
        return index

    return tuple(map(winner, actions))
