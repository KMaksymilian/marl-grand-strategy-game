"""Resolve the TypeSafe credential only when a live backend is requested."""

import os
from pathlib import Path


_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
_NAME = "TYPESAFE_API_KEY"


def _local_key():
    """Read one literal assignment. Never execute, expand or export file contents."""
    try:
        lines = _ENV_FILE.read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        raise ValueError("Cannot read local .env file as UTF-8.") from None
    key = None
    for line in lines:
        name, sep, value = line.partition("=")
        if sep and name.strip() == _NAME:
            if key is not None:
                raise ValueError("Duplicate TYPESAFE_API_KEY in local .env file.")
            key = value.strip()
            if len(key) >= 2 and key[0] in ("'", '"') and key[-1] == key[0]:
                key = key[1:-1]
    return key


def require_api_key() -> str:
    key = os.environ.get(_NAME)
    if key is None:
        key = _local_key()
    if not key or not key.strip():
        raise ValueError("TYPESAFE_API_KEY is missing.\nConfigure the environment variable or local .env file.")
    if any(not 33 <= ord(char) <= 126 for char in key):
        raise ValueError("Invalid TYPESAFE_API_KEY format.")
    return key
