"""Aggregate Jev usage from complete CLI episode directories, without contacting providers."""

import argparse
from collections import Counter
import json
from math import isfinite
from pathlib import Path

from ml_brain.connection.environment import _load_json
from ml_brain.evaluation.journal import _file_sha256
from ml_brain.evaluation.replay import _records


def _decision(counts, choice):
    counts["decisions"] += 1
    counts["timeouts"] += choice["status"] == "timeout"
    counts["errors"] += choice["status"] in ("backend_error", "invalid_output")
    counts["backend_errors"] += choice["status"] == "backend_error"
    counts["invalid_outputs"] += choice["status"] == "invalid_output"
    provider = choice.get("provider")
    if provider is None:
        # A queued actor can expire before the first provider callback.
        counts["unreported_decisions"] += 1
        return
    counts["catalog_lookups"] += provider.get("catalog_hit") is not None
    counts["catalog_hits"] += provider.get("catalog_hit") is True
    calls = provider.get("calls", [])
    requests = provider["api_calls"]
    if type(requests) is not int or requests < len(calls):
        raise ValueError("invalid provider request count")
    counts["requests"] += requests
    counts["unitemized_requests"] += requests - len(calls)
    if provider.get("elapsed_s") is not None:
        counts["decision_seconds"] += provider["elapsed_s"]
        counts["timed_decisions"] += 1
    for call in calls:
        if call.get("transport_s") is not None:
            counts["transport_seconds"] += call["transport_s"]
            counts["timed_requests"] += 1
        for field in ("questions", "context_bytes", "request_bytes"):
            counts[field] += call[field]
    for kind in ("input", "output", "cached"):
        field = f"{kind}_tokens"
        # Older records may only supply an aggregate. Never infer full coverage.
        known = [c[field] for c in calls if c.get(field) is not None]
        counts[f"unknown_{kind}_calls"] += requests - len(known)
        if not calls and requests and provider.get(field) is not None:
            known = [provider[field]]
        if known:
            if any(type(n) is not int or n < 0 for n in known):
                raise ValueError("invalid provider token count")
            counts[f"confirmed_{field}"] += sum(known)


def estimate(counts, input_per_million, output_per_million):
    """Illustrative sensitivity model. Size proxies do not represent provider usage."""
    incoming = counts["request_bytes"] / 4
    outgoing = counts["response_bytes"] / 4
    return dict(estimated_input_tokens=incoming, estimated_output_tokens=outgoing,
                estimated_usd=(incoming * input_per_million + outgoing * output_per_million) / 1e6)


def _episode(directory, counts, by_role):
    manifest = _load_json((directory / "manifest.json").read_bytes())
    path = directory / "turns.jsonl"
    if manifest["status"] != "complete" or _file_sha256(path) != manifest["checksums"][path.name]:
        raise ValueError("incomplete or modified episode")
    agents = {
        key for key, spec in manifest["execution"]["agents"].items()
        if spec["kind"] == "model" and manifest["backends"][spec["backend"]]["provider"] == "typesafe"
    }
    records = _records(path, partial=False)
    if next(records)["kind"] != "reset":
        raise ValueError("missing reset")
    for turn in range(manifest["horizon"]):
        intent = next(records)
        if intent["kind"] != "intent" or intent["turn"] != turn:
            raise ValueError("missing intent")
        # Actor IDs are role-local and assignments can change after a step.
        actors = {(b["role"], b["entity_id"]) for b in intent["bindings"] if b["agent_key"] in agents}
        for choice in intent["choices"]:
            if (choice["role"], choice["entity_id"]) in actors:
                _decision(counts, choice)
                _decision(by_role[choice["role"]], choice)
        event = next(records)
        if event["kind"] != "result" or event["turn"] != turn + 1:
            raise ValueError("missing result")
        for role in ("nation", "settlement"):
            for row in event["result"][f"{role}_decisions"]:
                if (role, row[f"{role}_id"]) in actors:
                    for item in row["results"]:
                        status = item["outcome"]["status"]
                        if status not in ("applied", "rejected"):
                            raise ValueError("invalid action result")
                        counts[status] += 1
                        by_role[role][status] += 1
        counts["turns"] += 1
    if next(records, None) is not None:
        raise ValueError("unexpected trailing record")
    counts["episodes"] += 1


class _RateError(ValueError):
    """Rates that cannot yield a finite estimate."""


def summarize(directories, *, input_rate=None, output_rate=None):
    """Pool counts before dividing. Cached tokens are a separate provider statistic."""
    if input_rate is not None or output_rate is not None:
        if any(rate is None or not isfinite(rate) or rate < 0 for rate in (input_rate, output_rate)):
            raise _RateError("supply both finite nonnegative USD rates per million tokens")
    counts = Counter(dict.fromkeys((
        "episodes", "turns", "decisions", "timeouts", "errors", "requests", "questions",
        "backend_errors", "invalid_outputs", "timed_decisions", "timed_requests",
        "applied", "rejected", "catalog_lookups", "catalog_hits", "request_bytes", "context_bytes",
        "unreported_decisions", "unitemized_requests", "unknown_input_calls", "unknown_output_calls",
        "unknown_cached_calls",
    ), 0))
    by_role = {role: counts.copy() for role in ("nation", "settlement")}
    for directory in directories:
        _episode(Path(directory), counts, by_role)
    result = {**_ratios(counts), "by_role": {
        role: _ratios(row, include_episodes=False) for role, row in by_role.items()
    }}
    # A two-rate estimate uses reported input and output as-is. The provider
    # does not supply an invoice or specify cache billing in these records.
    result.update(estimated_usd=None, billed_usd=None)
    if input_rate is not None:
        result.update(input_usd_per_million=input_rate, output_usd_per_million=output_rate)
        if result["usage_complete"] and counts["requests"]:
            result["estimated_usd"] = (
                counts["confirmed_input_tokens"] / 1e6 * input_rate
                + counts["confirmed_output_tokens"] / 1e6 * output_rate
            )
            if not isfinite(result["estimated_usd"]):
                raise _RateError("estimated cost exceeds numeric range")
    return result


def _ratios(counts, include_episodes=True):
    if not include_episodes:
        counts.pop("episodes")
        counts.pop("turns")
    commands = counts["applied"] + counts["rejected"]
    complete = not (counts["unreported_decisions"] or counts["unknown_input_calls"] or counts["unknown_output_calls"])
    tokens = counts["confirmed_input_tokens"] + counts["confirmed_output_tokens"]
    for kind in ("input", "output", "cached"):
        unknown = counts["unreported_decisions"] or counts[f"unknown_{kind}_calls"]
        counts.setdefault(f"confirmed_{kind}_tokens", None if unknown else 0)
    return {
        **counts,
        "decision_seconds": counts.get("decision_seconds"),
        "transport_seconds": counts.get("transport_seconds"),
        "usage_complete": complete,
        "commands": commands,
        "requests_per_command": counts["requests"] / commands if commands else None,
        "tokens_per_decision": tokens / counts["decisions"] if complete and counts["decisions"] else None,
        "tokens_per_applied_action": tokens / counts["applied"] if complete and counts["applied"] else None,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episodes", nargs="+", type=Path)
    parser.add_argument("--input-rate", type=float, help="USD per million reported input tokens.")
    parser.add_argument("--output-rate", type=float, help="USD per million reported output tokens.")
    args = parser.parse_args(argv)
    try:
        result = summarize(args.episodes, input_rate=args.input_rate, output_rate=args.output_rate)
    except _RateError as exc:
        parser.error(str(exc))
    except (OSError, KeyError, ValueError, TypeError, AttributeError, StopIteration):
        parser.error("expected complete CLI episodes with verified turn journals")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
