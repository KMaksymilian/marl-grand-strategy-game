"""Model agents with a role guide and a compact observation in the prompt.

The plain model agents send the whole observation and the action schema, and
say nothing about the game: a model then mostly adjusts taxes. A guided agent
explains the nation's goal, what each action does and what it costs, and
leaves out the parts of the observation that only repeat the rules. The reply
schema and its validation stay those of the shared ``DecisionCodec``.
"""

from collections.abc import Callable
from dataclasses import dataclass
import json
from typing import Any

from ..backends.base import ModelReply, ModelRequest
from ..contracts import DecisionContext, JsonObject, NationChoice, NationObservation
from .agents import BackendError, NationModelAgent

GUIDE_VERSION = 1
# `soldiers_per_unit` in units.toml: the conscription pool counts soldiers.
SOLDIERS_PER_UNIT = 50

NATION_GUIDE = """\
You rule nation {nation_id} in a turn-based grand strategy game; this is turn {turn}.
Your goal: a nation whose settlements grow and stay happy, whose treasury grows,
and which survives and gains settlements against its rivals. Think a few turns ahead.

How the game works:
- Your settlements produce, trade and grow by themselves. You set the tax rate
  ("rate" is a fraction: 0.1 = 10%). Taxes fill your treasury, but every point
  above 10% costs the settlements happiness, and unhappy settlements shrink.
  Do not set the rate it already has.
- "subsidize" gives gold from your treasury to one of your settlements: "gold"
  must not exceed "treasury"; with an empty treasury do not subsidize.
- Decrees give lasting effects for an upkeep in gold every turn (see "decree_upkeep");
  you have a limited number of slots.
- Diplomacy: every relation starts neutral. "propose_treaty" offers a
  "trade_agreement", an "alliance" or "peace" to another nation, which answers next turn.
  Answer the proposals in "incoming_proposals" with "respond_to_proposal": to get a
  treaty another nation already offers you, accept it instead of proposing it yourself.
  Allies join each other's wars. "declare_war" starts a war; an embargo blocks trade.
  War raises war weariness, which costs happiness.
- Armies: "recruit_units" raises "units" of "levy" (50 soldiers each, no equipment)
  from one of your settlements, at most its "levy_units_possible".
  Every levy unit costs 50 gold and 50 food every turn; units the treasury and
  the national stock cannot pay desert, so recruit only what you can keep paying.
  "move_army" marches an army to a province: your own provinces are in
  "settlements", enemy armies seen are in "troops_seen". Conquer an enemy settlement
  by beating its garrison with an army in its province.

Rules for your answer:
- If "incoming_proposals" is not empty, answer each one with "respond_to_proposal"
  (its "proposer" and "treaty") before anything else.
- Use only IDs that appear in the observation (nations, settlements, armies, provinces).
- At most 4 actions. Abstain when nothing is worth doing; do not repeat a useless action.
- Answer with one JSON object matching this schema:
{schema}

Your nation now:
{observation}
"""


def _without_zeroes(values: dict[str, Any]) -> dict[str, Any]:
    """Drop entries that are zero, false, empty or None."""
    return {key: value for key, value in values.items() if value not in (0, 0.0, False, None, [], {})}


def compact_nation(observation: NationObservation) -> JsonObject:
    """The nation's state as a model needs it: no repeated rules, no empty fields."""
    decrees = observation.get("decrees", {})
    diplomacy = observation.get("diplomacy", {})
    military = observation.get("military", {})
    conscription = military.get("conscription", {})
    last_turn = observation.get("last_turn") or {}
    settlements = [
        _without_zeroes({
            **settlement,
            "levy_units_possible":
                conscription.get(str(settlement["settlement_id"]), {}).get("available", 0) // SOLDIERS_PER_UNIT,
        })
        for settlement in observation.get("settlements", [])
    ]
    return _without_zeroes({
        "nation_id": observation["nation_id"],
        "capital_settlement": observation.get("capital"),
        "treasury": observation["treasury"],
        "tax_rate": observation["tax_rate"],
        "war_weariness": observation.get("war_weariness"),
        "national_stock": observation.get("stock"),
        "settlements": settlements,
        "other_nations": observation.get("other_nations"),
        "relations": {
            nation: entry.get("relation") for nation, entry in diplomacy.get("relations", {}).items()
        },
        "incoming_proposals": diplomacy.get("incoming_proposals"),
        "outgoing_proposals": diplomacy.get("outgoing_proposals"),
        "decree_slots_free": decrees.get("slots", 0) - decrees.get("used_slots", 0),
        "decrees_in_force": decrees.get("states"),
        "decree_upkeep": decrees.get("upkeep"),
        "armies": [
            _without_zeroes({
                "army_id": army["army_id"], "province_id": army["province_id"],
                "soldiers": army["soldiers"], "destination": army.get("destination"),
            })
            for army in military.get("armies", [])
        ],
        "recruitments_in_progress": len(military.get("recruitments", [])),
        "army_upkeep_per_turn": _without_zeroes({
            "gold": military.get("gold_upkeep"), "food": military.get("food_upkeep"),
        }),
        "troops_seen": [
            {"province_id": seen["province_id"], "seen_turn": seen["observed_turn"], "armies": seen["troops"]}
            for seen in observation.get("troops", []) if seen.get("troops")
        ],
        "last_turn_events": last_turn.get("diplomacy"),
        "last_turn_battles": len(last_turn.get("military", {}).get("battles", [])),
    })


@dataclass(frozen=True)
class GuidedNationAgent(NationModelAgent):
    """A nation model agent whose prompt explains the game and the nation's goal."""

    def decide(
        self, observation: NationObservation, context: DecisionContext, *,
        on_reply: Callable[[ModelReply], None] | None = None,
    ) -> NationChoice:
        """Ask the model with the guide and the compact observation, then decode its choice."""
        schema = self.codec.build_prompt(observation, context).response_schema
        prompt = NATION_GUIDE.format(
            nation_id=context.entity_id,
            turn=context.turn,
            schema=json.dumps(schema, separators=(",", ":")),
            observation=json.dumps(compact_nation(observation), separators=(",", ":"), sort_keys=True),
        )
        reply = self.backend.generate(
            ModelRequest(prompt, schema, GUIDE_VERSION, "nation", context.policy_seed), context.deadline,
        )
        if on_reply is not None:
            on_reply(reply)
        if reply.status == "timeout":
            raise TimeoutError("provider deadline elapsed")
        if reply.status != "ok":
            raise BackendError(f"provider returned {reply.status}")
        return self.codec.decode_nation(reply.text, context.allowed_action_types)
