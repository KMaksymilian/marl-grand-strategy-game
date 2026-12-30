"""Numeric decisions for policies that score or select concrete turn choices."""

import json
from collections.abc import Callable, Iterable, Mapping, Set
from copy import deepcopy
from math import isclose, isfinite
from numbers import Integral
from operator import index
from typing import Generic, SupportsFloat, SupportsIndex, TypeVar, cast

from ml_brain.connection.contracts import Action, DecisionContext, NationChoice, NationObservation, SettlementObservation
from .candidates import CandidateStage
from ml_brain.encoding.language_models.codec import DecisionCodec, InvalidChoiceError
from .discretization import DomainConfig, policy_packet
from ml_brain.encoding.rl.numeric import EncodedObservation, Encoder, Head, Selection, discretize
from .space import PolicySpace

_Observation = TypeVar("_Observation", bound=NationObservation | SettlementObservation)
_Selection = SupportsIndex | Iterable[SupportsFloat]
_LegacySelector = Callable[[_Observation, DecisionContext, tuple[NationChoice, ...]], _Selection]
_CandidateSelector = Callable[[_Observation, DecisionContext, CandidateStage], _Selection]


def _nation_actions(observation: NationObservation, context: DecisionContext) -> Iterable[Action]:
    """Yield permitted tax changes and small subsidies that the national treasury can cover."""
    if "set_tax_rate" in context.allowed_action_types:
        for rate in (0.0, 0.1, 0.2, 0.3):
            if not isclose(rate, observation["tax_rate"], abs_tol=1e-7):
                yield {"type": "set_tax_rate", "rate": rate}
    if "subsidize" in context.allowed_action_types and observation["treasury"] > 0:
        treasury = observation["treasury"]
        for settlement in observation["settlements"]:
            for gold in (1, min(5, treasury)):
                yield {
                    "type": "subsidize", "settlement_id": settlement["settlement_id"],
                    "gold": gold, "resources": {},
                }


def _settlement_actions(
    observation: SettlementObservation, context: DecisionContext,
) -> Iterable[Action]:
    """Yield permitted staffing and recipe changes using spare workers and known building recipes."""
    staffing = "set_building_workers" in context.allowed_action_types
    recipes = "set_building_recipe" in context.allowed_action_types
    recipes_by_type = {
        blueprint["building_type"]: blueprint["recipes"]
        for blueprint in observation["building_types"]
    } if recipes else {}
    workforce = observation["workforce"]
    spare_workers = max(0, workforce["available"] - workforce["requested"]) if staffing else 0
    for building in observation["buildings"]:
        building_id = building["building_id"]
        if staffing:
            current = building["requested_workers"]
            maximum = min(building["max_workers"], current + spare_workers)
            for workers in (0, (maximum + 1) // 2, maximum):
                if workers != current:
                    yield {"type": "set_building_workers", "building_id": building_id, "workers": workers}
        for recipe in recipes_by_type.get(building["building_type"], ()):
            recipe_id = recipe.get("id")
            if recipe_id is not None and recipe_id != building.get("selected_recipe_id"):
                yield {"type": "set_building_recipe", "building_id": building_id, "recipe_id": recipe_id}


class NumericActionSpace:
    """An ordered, discrete set of choices for one actor's opening observation.

    Index zero always abstains. Other indices refer to this snapshot and can
    change with each observation. The simulation determines action legality.
    """

    def __init__(
        self,
        observation: _Observation,
        context: DecisionContext,
        *,
        candidates: Callable[[_Observation, DecisionContext], Iterable[NationChoice]] | None = None,
    ) -> None:
        """Build a validated, deduplicated action list in stable order, reserving index zero for abstention."""
        choices: Iterable[NationChoice]
        if candidates is not None:
            choices = candidates(observation, context)
        else:
            actions = (
                _nation_actions(cast(NationObservation, observation), context)
                if context.role == "nation"
                else _settlement_actions(cast(SettlementObservation, observation), context)
            )
            choices = ({"kind": "actions", "actions": [action]} for action in actions)

        codec = DecisionCodec()
        normalized: dict[str, NationChoice] = {}
        for choice in choices:
            candidate = codec.validate(choice, context.role, context.allowed_action_types)
            if candidate["kind"] == "actions":
                key = json.dumps(candidate, sort_keys=True, separators=(",", ":"))
                normalized[key] = cast(NationChoice, candidate)
        self._choices: tuple[NationChoice, ...] = (
            {"kind": "abstain"}, *(normalized[key] for key in sorted(normalized))
        )

    @property
    def choices(self) -> tuple[NationChoice, ...]:
        """Return the choices in score order, isolated from the decoding snapshot."""
        return deepcopy(self._choices)

    def decode(self, selection: _Selection) -> NationChoice:
        """Decode an integer index or one finite score per choice, with first-index ties."""
        return deepcopy(self._choices[self._selected_index(selection, len(self._choices))])

    @classmethod
    def choose_packet(
        cls, observation: _Observation, context: DecisionContext, select: _CandidateSelector[_Observation],
        *, bins: int | None = None, space: PolicySpace | None = None,
    ) -> NationChoice:
        """Use local indices by default. PolicySpace uses Head(stage) indices and full-width scores."""
        packet = policy_packet(observation, context, space, bins)
        while (stage := packet.stage) is not None:
            stage = discretize(stage, bins)
            if space is None:
                local = cls._selected_index(select(observation, context, stage), len(stage.options))
            elif len(stage.options) == 1:
                local = 0
            else:
                head = Head(stage)
                position = cls._selected_index(select(observation, context, stage), head.width, head.valid_indices)
                local = head.local_index(position)
            packet.choose(stage.options[local])
        return packet.choice()

    @classmethod
    def _selected_index(cls, selection: _Selection, size: int, valid: tuple[int, ...] | range | None = None) -> int:
        if isinstance(selection, bool):
            raise InvalidChoiceError("an action index must be an integer")
        try:
            selected = index(cast(SupportsIndex, selection))
        except TypeError:
            selected = cls._best_index(cast(Iterable[SupportsFloat], selection), size, valid)
        if not 0 <= selected < size:
            raise InvalidChoiceError("action index is outside the current action space")
        return selected

    @staticmethod
    def _best_index(
        scores: Iterable[SupportsFloat], size: int, valid: tuple[int, ...] | range | None = None,
    ) -> int:
        """Return the first highest-scoring index after checking for one finite numeric score per choice."""
        if isinstance(scores, (str, bytes, bytearray, Mapping, Set)):
            raise InvalidChoiceError("expected an action index or one numeric score per choice")
        try:
            values = iter(scores)
        except TypeError as error:
            raise InvalidChoiceError(
                "expected an action index or one numeric score per choice"
            ) from error

        best_index, best_score = 0, float("-inf")
        count = 0
        for count, value in enumerate(values, start=1):
            if count > size:
                break
            if not isinstance(value, SupportsFloat) or isinstance(value, bool):
                raise InvalidChoiceError("action scores must be finite numbers")
            try:
                score = int(value) if isinstance(value, Integral) else float(value)
            except (TypeError, ValueError, OverflowError) as error:
                raise InvalidChoiceError("action scores must be finite numbers") from error
            if isinstance(score, float) and not isfinite(score):
                raise InvalidChoiceError("action scores must be finite numbers")
            if score > best_score and (valid is None or count - 1 in valid):
                best_index, best_score = count - 1, score
        if count != size:
            raise InvalidChoiceError("expected one score per choice")
        return best_index


class RLAgent(Generic[_Observation]):
    """Use a caller-supplied numeric policy through the standard agent interface."""

    def __init__(
        self,
        select: _LegacySelector[_Observation] | _CandidateSelector[_Observation],
        *,
        candidates: Callable[[_Observation, DecisionContext], Iterable[NationChoice]] | None = None,
        bins: int | None = None,
        space: PolicySpace | None = None,
    ) -> None:
        """Store the numeric selector and any custom candidate generator for later turns."""
        self.select = select
        self._candidates = candidates
        self._bins = bins
        self._space = space

    def decide(self, observation: _Observation, context: DecisionContext) -> NationChoice:
        """Build the actor's current action space and decode the selector's result into a concrete choice."""
        if context.candidates is not None or self._space is not None:
            return NumericActionSpace.choose_packet(
                observation, context, cast(_CandidateSelector[_Observation], self.select),
                bins=self._bins, space=self._space,
            )
        space = NumericActionSpace(observation, context, candidates=self._candidates)
        select = cast(_LegacySelector[_Observation], self.select)
        return space.decode(select(observation, context, space.choices))


class MaskedAgent:
    """One encoded observation per actor turn, with packet-local autoregressive history.

    The selector returns a valid head index. Callers apply the mask before sampling
    and reuse the recorded mask when computing training-time log probabilities.
    """

    def __init__(
        self,
        select: Callable[[EncodedObservation, Head, tuple[Selection, ...]], SupportsIndex],
        *,
        bins: int | None = None,
        encoder: Encoder | None = None,
        space: PolicySpace | None = None,
    ) -> None:
        self.select = select
        self.bins = bins
        self.encoder = encoder or Encoder()
        self.space = space

    def decide(self, observation: _Observation, context: DecisionContext) -> NationChoice:
        return self.decide_with_trace(observation, context)[0]

    def decide_with_trace(
        self, observation: _Observation, context: DecisionContext,
    ) -> tuple[NationChoice, tuple[Selection, ...]]:
        packet = policy_packet(observation, context, self.space, self.bins)
        encoded = self.encoder.encode(observation)
        history: list[Selection] = []
        while (stage := packet.stage) is not None:
            head = Head(discretize(stage, self.bins))
            if self.space is not None and len(head.stage.options) == 1:
                # Forced choices still condition later heads and must survive replay.
                position = head.valid_indices[0]
            else:
                selected = self.select(encoded, head, tuple(history))
                position = NumericActionSpace._selected_index(selected, head.width)
            local = head.local_index(position)
            history.append(Selection(head, position))
            packet.choose(head.stage.options[local])
        return packet.choice(), tuple(history)


def replay_trace(
    observation: _Observation, context: DecisionContext, trace: tuple[Selection, ...],
    *, bins: int | None = None, space: PolicySpace | None = None, domains: DomainConfig | None = None,
    forecast=None,
) -> NationChoice:
    """Recheck the recorded domains against the original opening and decode one packet."""
    if domains:
        if bins is not None or space is not None:
            raise ValueError("use domains alone")
        space = domains.space
    packet = policy_packet(observation, context, space, bins)
    for selection in trace:
        stage = packet.stage
        if stage is not None:
            stage = domains.project(packet, observation) if domains else discretize(stage, bins)
        if stage is None or stage != selection.head.stage:
            raise InvalidChoiceError("trace does not match the current candidate domain")
        packet.choose(selection.head.stage.options[selection.head.local_index(selection.index)])
        if space and forecast:
            packet.refresh_plan(context, forecast)
    if packet.stage is not None:
        raise InvalidChoiceError("incomplete trace")
    return packet.choice()
