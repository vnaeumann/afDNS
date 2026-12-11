"""JSON Schema validation for manifests, memos, and grant claims."""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from . import canonical
from .errors import AfdnsError

_SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"
_FORMAT_CHECKER = FormatChecker()
_MAX_REPORTED_ERRORS = 5
_MAX_ERROR_MESSAGE = 300


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict[str, Any]:
    """Load ``schemas/<name>.schema.json``; name may include a suffix."""
    if name.endswith(".schema.json"):
        filename = name
    elif name.endswith(".json"):
        filename = name
    elif name.endswith(".schema"):
        filename = name + ".json"
    else:
        filename = f"{name}.schema.json"
    path = _SCHEMA_DIR / filename
    return json.loads(path.read_text(encoding="utf-8"))


def _path(error: Any) -> str:
    pointer = "/" + "/".join(str(part) for part in error.absolute_path)
    return "$" if pointer == "/" else pointer


def _validate(instance: Any, schema_name: str, label: str) -> None:
    if not isinstance(instance, Mapping):
        raise AfdnsError(
            "invalid_request",
            f"{label} must be a JSON object",
            details={"errors": [{"path": "$", "message": "expected an object"}]},
        )
    validator = Draft202012Validator(
        load_schema(schema_name), format_checker=_FORMAT_CHECKER
    )
    errors: list[dict[str, str]] = []
    for error in validator.iter_errors(dict(instance)):
        errors.append(
            {
                "path": _path(error),
                "message": str(error.message)[:_MAX_ERROR_MESSAGE],
            }
        )
        if len(errors) >= _MAX_REPORTED_ERRORS:
            break
    if errors:
        first = errors[0]
        raise AfdnsError(
            "invalid_request",
            f"{label} failed schema validation: {first['path']} {first['message']}",
            details={"errors": errors},
        )
    try:
        canonical.canonical_bytes(dict(instance))
    except (TypeError, ValueError) as exc:
        # The schema allows JSON numbers; afDNS digests require canonical
        # integers (UAP amounts are integers). Reject early instead of failing
        # later inside digest().
        raise AfdnsError(
            "invalid_request",
            f"{label} is not canonicalizable: {exc}",
            details={
                "errors": [
                    {"path": "$", "message": str(exc)[:_MAX_ERROR_MESSAGE]}
                ]
            },
        ) from exc


def validate_manifest(manifest: Any) -> None:
    """Validate a manifest object (not the signature envelope)."""
    _validate(manifest, "manifest", "manifest")


def validate_memo(memo: Any) -> None:
    """Validate a memo object."""
    _validate(memo, "memo", "memo")


def validate_grant(claims: Any) -> None:
    """Validate decoded grant claims."""
    _validate(claims, "grant", "grant claims")


__all__ = ["load_schema", "validate_manifest", "validate_memo", "validate_grant"]
