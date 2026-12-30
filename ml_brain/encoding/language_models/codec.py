"""Validate the shape of role choices at the Python-to-Rust boundary."""

import json
import re
from collections.abc import Mapping
from copy import deepcopy
from typing import Any, cast

from ml_brain.backends.base import ModelRequest
from ml_brain.connection.contracts import (
    DEFAULT_COMMAND_LIMIT, DecisionContext, NationChoice,
    NationObservation, Role, SettlementChoice, SettlementObservation,
)
from ml_brain.policies.candidates import (
    COMPOUND_FIELDS, COMPLETE_COMPOUND_FIELDS, SCALAR_ITEMS, CandidatePacket, InvalidChoiceError,
)
from ml_brain.encoding.observations import table

PROMPT_VERSION = 2
MAX_ACTIONS = DEFAULT_COMMAND_LIMIT
MAX_REPLY_BYTES = 16 * 1024


def _object(properties: dict[str, Any], *, optional: tuple[str, ...] = ()) -> dict[str, Any]:
    """Build a closed JSON object schema that requires every property except those marked optional."""
    return {
        "type": "object",
        "properties": properties,
        "required": [key for key in properties if key not in optional],
        "additionalProperties": False,
    }


_U32 = {"type": "integer", "minimum": 0, "maximum": 2**32 - 1}
_USIZE = {"type": "integer", "minimum": 0, "maximum": 2**64 - 1}
_I32 = {"type": "integer", "minimum": -(2**31), "maximum": 2**31 - 1}
_FLOAT = {"type": "number", "minimum": -3.4028235e38, "maximum": 3.4028235e38}
_STRING = {"type": "string"}
_CATALOG_ID = {"type": "string", "pattern": r"^[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*)*$"}
_RESOURCE = {"type": "string", "pattern": r"^(?!Gold$)[A-Z][A-Za-z0-9]*$"}
_TREATY = {"type": "string", "enum": ["trade_agreement", "alliance", "peace"]}
_OFFERS = {
    "type": "array",
    "items": _object({
        "resource": _RESOURCE,
        "side": {"type": "string", "enum": ["buy", "sell"]},
        "units": _U32,
        "price_per_unit": _U32,
    }),
}
_NATION_FIELDS = {
    "set_tax_rate": {"rate": _FLOAT},
    "subsidize": {
        "settlement_id": _U32,
        "gold": _U32,
        "resources": {
            "type": "object",
            "propertyNames": _RESOURCE,
            "additionalProperties": _U32,
        },
    },
    "enact_decree": {"decree": _CATALOG_ID},
    "revoke_decree": {"decree": _CATALOG_ID},
    "declare_war": {"target": _U32},
    "declare_embargo": {"target": _U32},
    "lift_embargo": {"target": _U32},
    "break_trade_agreement": {"target": _U32},
    "break_alliance": {"target": _U32},
    "propose_treaty": {"target": _U32, "treaty": _TREATY},
    "respond_to_proposal": {"proposer": _U32, "treaty": _TREATY, "accept": {"type": "boolean"}},
    "recruit_units": {"settlement_id": _U32, "unit": _CATALOG_ID, "units": _U32},
    "disband_army": {"army_id": _U32},
    "merge_armies": {"army_id": _U32, "into": _U32},
    "split_army": {"army_id": _U32, "units": {"type": "array", "items": _USIZE}},
    "move_army": {"army_id": _U32, "province_id": _USIZE},
}
_SETTLEMENT_FIELDS = {
    "construct": {"building_type": _STRING, "position": _object({"x": _I32, "y": _I32})},
    "upgrade": {"building_id": _U32, "building_type": _STRING},
    "cancel_project": {"project_id": _U32},
    "set_building_workers": {"building_id": _U32, "workers": _U32},
    "set_storage_order": {"order": {"type": "array", "items": _RESOURCE}},
    "set_building_recipe": {"building_id": _U32, "recipe_id": _STRING},
    "publish_market_offers": {"offers": _OFFERS},
    "clear_market_offers": {},
    "order_caravan": {"receiver_id": _U32, "offers": _OFFERS},
    "demolish": {"building_id": _U32},
}


def _action_schemas(role: Role) -> dict[str, dict[str, Any]]:
    """Build typed action schemas for the role, including optional subsidy fields."""
    fields_by_action = _NATION_FIELDS if role == "nation" else _SETTLEMENT_FIELDS
    return {
        kind: _object(
            {"type": {"type": "string", "const": kind}, **fields},
            optional=("gold", "resources") if kind == "subsidize" else (),
        )
        for kind, fields in fields_by_action.items()
    }


_ACTION_SCHEMAS = {role: _action_schemas(role) for role in ("nation", "settlement")}
_ABSTAIN = _object({"kind": {"type": "string", "const": "abstain"}})
_SELECTION_SCHEMAS = {
    "stop": _object({"type": {"type": "string", "const": "stop"}}),
    "construct": _object({
        "type": {"type": "string", "const": "construct"},
        "building_type": _STRING, "site": _USIZE,
    }),
    "subsidize": _object({
        "type": {"type": "string", "const": "subsidize"},
        "settlement_id": _U32, "gold": {**_U32, "minimum": 1},
    }),
}
_SCALAR_SCHEMA_TYPES = {str: "string", bool: "boolean", int: "integer"}


def _selection_schemas(kind: str, context: DecisionContext) -> list[dict[str, Any]]:
    complete = context.decision_contract_version == 3
    if kind in _SELECTION_SCHEMAS and not (complete and kind == "subsidize"):
        return [_SELECTION_SCHEMAS[kind]]
    fields = {"type": {"type": "string", "const": kind}}
    for domain in context.candidates["actions"][kind][0]:
        value_type = type(domain["values"][0]) if "values" in domain else int
        fields[domain["name"]] = {"type": _SCALAR_SCHEMA_TYPES[value_type]}
    flat = _object(fields)
    compound_fields = COMPLETE_COMPOUND_FIELDS if complete else COMPOUND_FIELDS
    if kind not in compound_fields:
        return [flat]
    key, item_fields = compound_fields[kind]
    compound = {name: field for name, field in fields.items() if name not in item_fields}
    if not all(name in fields for name in item_fields):
        compound[key] = {
            "type": "array", "maxItems": 0,
            "items": _STRING if kind == "set_storage_order" else _OFFERS["items"],
        }
    elif kind == "subsidize":
        compound[key] = _NATION_FIELDS["subsidize"]["resources"]
    else:
        item = (
            fields[item_fields[0]] if kind in SCALAR_ITEMS
            else _object({name: fields[name] for name in item_fields})
        )
        minimum = 0 if complete and kind == "publish_market_offers" else 1
        compound[key] = {"type": "array", "minItems": minimum, "items": item}
    if complete:
        return [_object(compound)]
    return [flat, _object(compound)]


def _matches(schema: Mapping[str, Any], value: object) -> bool:
    """Check the JSON Schema subset used by the wire shape above."""
    kind = schema["type"]
    if kind == "object":
        if type(value) is not dict:
            return False
        if "propertyNames" in schema:
            return all(
                _matches(schema["propertyNames"], key)
                and _matches(schema["additionalProperties"], field)
                for key, field in value.items()
            )
        properties = schema["properties"]
        return value.keys() <= properties.keys() and set(schema["required"]) <= value.keys() and all(
            _matches(properties[key], field) for key, field in value.items()
        )
    if kind == "array":
        return type(value) is list and all(_matches(schema["items"], item) for item in value)
    if kind == "integer":
        return type(value) is int and schema["minimum"] <= value <= schema["maximum"]
    if kind == "number":
        return type(value) in (float, int) and schema["minimum"] <= value <= schema["maximum"]
    if kind == "boolean":
        return type(value) is bool
    return (
        type(value) is str
        and ("const" not in schema or value == schema["const"])
        and ("enum" not in schema or value in schema["enum"])
        and ("pattern" not in schema or re.fullmatch(schema["pattern"], value) is not None)
    )


def _choice_json(choice: object) -> str:
    """Serialize a choice as compact UTF-8 JSON within the reply size limit."""
    try:
        text = json.dumps(choice, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(text.encode("utf-8")) <= MAX_REPLY_BYTES:
            return text
    except (TypeError, ValueError, RecursionError) as error:
        raise InvalidChoiceError("choice must be UTF-8 JSON") from error
    raise InvalidChoiceError("choice exceeds the byte limit")


def _unique_keys(items: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build a JSON object from key-value pairs and reject duplicate keys."""
    result = dict(items)
    if len(result) != len(items):
        raise InvalidChoiceError("duplicate choice object key")
    return result


class DecisionCodec:
    """Serialize a role-specific prompt and normalize the model's JSON choice."""

    def build_prompt(
        self, observation: NationObservation | SettlementObservation, context: DecisionContext
    ) -> ModelRequest:
        """Encode the observation and permitted choices into a versioned model request."""
        if context.candidates is not None:
            return self._build_candidate_prompt(observation, context)
        role = context.role
        schemas = _ACTION_SCHEMAS[role]
        allowed = [schemas[key] for key in context.allowed_action_types if key in schemas]
        choices = [_ABSTAIN]
        if allowed:
            choices.append(_object({
                "kind": {"type": "string", "const": "actions"},
                "actions": {"type": "array", "minItems": 1, "maxItems": MAX_ACTIONS, "items": {"oneOf": allowed}},
            }))
        schema = {"oneOf": choices}
        prompt = (
            f"You choose {role} actions for turn {context.turn}. "
            "Return exactly one JSON object matching the schema below. "
            "Use abstain if you choose no action. The runner supplies the submitting actor ID. "
            "Listed actions can be rejected by the simulation.\n"
            f"Schema: {json.dumps(schema, separators=(',', ':'))}\n"
            f"Observation: {json.dumps(observation, separators=(',', ':'), sort_keys=True)}"
        )
        return ModelRequest(prompt, deepcopy(schema), PROMPT_VERSION, role, context.policy_seed)

    @staticmethod
    def _build_candidate_prompt(
        observation: NationObservation | SettlementObservation, context: DecisionContext,
    ) -> ModelRequest:
        stage = CandidatePacket(observation, context).stage
        types = stage.options if stage is not None else ("stop",)
        if stage is not None and context.decision_contract_version == 3 and context.role == "settlement":
            candidates = context.candidates
            potential = []
            if candidates["construct"]:
                potential.append("construct")
            potential.extend(kind for kind in ("cancel_project", "upgrade") if kind in candidates["actions"])
            types = tuple(dict.fromkeys((*types, *potential)))
        schema = {"oneOf": [_ABSTAIN, _object({
            "kind": {"type": "string", "const": "selections"},
            "selections": {
                "type": "array", "maxItems": context.command_limit + 1,
                "items": {"oneOf": [
                    schema for kind in types for schema in _selection_schemas(cast(str, kind), context)
                ]},
            },
        })]}
        grouped_instructions = (
            "For grouped actions, select scalar parameter values from a single row. Ranges include both endpoints. "
            "For trades, use offers to select multiple unique resources. For army splits, use units for multiple "
            "distinct indices and leave at least one unit in the original army. Each item must match a row. "
            if context.decision_contract_version != 1 else ""
        )
        if context.decision_contract_version == 3:
            grouped_instructions += (
                "Use workers for an exact staffing count and order for a full list of distinct materials. "
                "Subsidies use a resources object mapping materials to positive amounts and a gold amount; "
                "use an empty object for a gold-only subsidy. An empty resource in a row marks that option. "
                "For tax, rate_bits is the unsigned IEEE 754 binary32 encoding of a fraction from 0 to 1 "
                "(for example, 1056964608 is 0.5). Caravan funding can depend on national subsidies "
                "or earlier settlement commands. An earlier cancellation or demolition can free its site. "
                "Use next_project_id for the first project queued in this packet and consecutive IDs for later projects. "
            )
        if context.decision_contract_version == 3 and context.role == "settlement":
            observation = {**observation, "building_types": table(observation["building_types"]),
                           "territory": table(observation["territory"])}
        prompt = (
            f"You choose {context.role} actions for turn {context.turn} using decision contract "
            f"version {context.decision_contract_version}. Return exactly one JSON object. "
            f"Choose at most {context.command_limit} commands in execution order and optionally end with stop. "
            "Use abstain or stop first to skip all commands. Construction sites are zero-based indices "
            "in territory, listed by building type. Each construction claims its site and one slot "
            "of its limit group if present. Each subsidy reserves its gold from treasury. "
            f"{grouped_instructions}"
            "Listed actions can be rejected by the simulation.\n"
            f"Schema: {json.dumps(schema, separators=(',', ':'))}\n"
            f"Candidates: {json.dumps(context.candidates, separators=(',', ':'))}\n"
            f"Observation: {json.dumps(observation, separators=(',', ':'), sort_keys=True)}"
        )
        return ModelRequest(prompt, deepcopy(schema), PROMPT_VERSION, context.role, context.policy_seed)

    def decode_candidates(
        self, reply: str, observation: NationObservation | SettlementObservation, context: DecisionContext,
    ) -> NationChoice:
        """Resolve a complete text selection package against live candidate domains."""
        packet = CandidatePacket(observation, context)
        choice = self._parse(reply)
        if _matches(_ABSTAIN, choice):
            return packet.choice()
        if (
            type(choice) is not dict or choice.keys() != {"kind", "selections"}
            or choice["kind"] != "selections" or type(choice["selections"]) is not list
            or len(choice["selections"]) > context.command_limit + 1
        ):
            raise InvalidChoiceError("expected abstain or a bounded selection list")
        for selection in choice["selections"]:
            packet.append(selection)
        return packet.choice()

    def decode_nation(self, reply: str, action_types: tuple[str, ...]) -> NationChoice:
        """Parse the model reply as a nation choice restricted to the permitted action types."""
        return cast(NationChoice, self._decode(reply, "nation", action_types))

    def decode_settlement(self, reply: str, action_types: tuple[str, ...]) -> SettlementChoice:
        """Parse the model reply as a settlement choice restricted to the permitted action types."""
        return cast(SettlementChoice, self._decode(reply, "settlement", action_types))

    def _decode(self, reply: str, role: Role, action_types: tuple[str, ...]) -> dict[str, Any]:
        """Parse a size-limited JSON reply with unique keys and validate it for the role."""
        return self.validate(self._parse(reply), role, action_types)

    @staticmethod
    def _parse(reply: str) -> object:
        try:
            if (
                type(reply) is not str
                or len(reply) > MAX_REPLY_BYTES
                or len(reply.encode("utf-8")) > MAX_REPLY_BYTES
            ):
                raise InvalidChoiceError("model reply must be text within the byte limit")
            return json.loads(reply, object_pairs_hook=_unique_keys)
        except InvalidChoiceError:
            raise
        except (ValueError, RecursionError) as error:
            raise InvalidChoiceError("model reply must be a single UTF-8 JSON object") from error
    def validate(
        self, choice: object, role: Role, action_types: tuple[str, ...], *, command_limit: int = MAX_ACTIONS,
    ) -> dict[str, Any]:
        """Accept abstention or a bounded action list whose entries match the permitted role schemas."""
        if _matches(_ABSTAIN, choice):
            return {"kind": "abstain"}
        if (
            type(choice) is not dict
            or choice.keys() != {"kind", "actions"}
            or choice["kind"] != "actions"
            or type(choice["actions"]) is not list
            or not 1 <= len(choice["actions"]) <= command_limit
        ):
            raise InvalidChoiceError("expected abstain or a nonempty role action list")
        # Validate before JSON normalization so Python key coercion cannot hide invalid fields.
        schemas = _ACTION_SCHEMAS[role]
        for action in choice["actions"]:
            kind = action.get("type") if type(action) is dict else None
            if type(kind) is not str or kind not in action_types or kind not in schemas:
                raise InvalidChoiceError("action type is unavailable for this role")
            if not _matches(schemas[kind], action):
                raise InvalidChoiceError(f"invalid fields for {kind}")
        return json.loads(_choice_json(choice))
