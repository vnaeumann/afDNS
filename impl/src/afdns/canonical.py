"""RFC 8785-style canonical JSON for afDNS documents.

This is the JCS subset the spec uses: strings, integers, booleans, null,
arrays, and objects. Object keys sort by UTF-16 code units. Floats are
accepted only when they are integral and renderable exactly (for example
``12.0`` -> ``12``); the spec uses integer UAP amounts.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any


def _encode_string(value: str) -> str:
    if any("\ud800" <= char <= "\udfff" for char in value):
        raise ValueError("canonical JSON rejects unpaired surrogates")
    # Python and ECMAScript agree on JSON string escaping for valid Unicode:
    # quote, backslash, and C0 controls; everything else is emitted raw.
    return json.dumps(value, ensure_ascii=False)


def _encode(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical JSON rejects NaN and infinity")
        if not value.is_integer() or abs(value) >= 1e21:
            raise ValueError(
                f"canonical JSON cannot represent float {value!r}; "
                "afDNS documents use integers"
            )
        return str(int(value))
    if isinstance(value, str):
        return _encode_string(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_encode(item) for item in value) + "]"
    if isinstance(value, dict):
        for key in value:
            if not isinstance(key, str):
                raise TypeError("canonical JSON object keys must be strings")
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return (
            "{"
            + ",".join(
                _encode_string(key) + ":" + _encode(value[key]) for key in keys
            )
            + "}"
        )
    raise TypeError(f"canonical JSON cannot encode {type(value).__name__}")


def canonical_json(obj: Any) -> str:
    """Canonical JSON text for obj."""
    return _encode(obj)


def canonical_bytes(obj: Any) -> bytes:
    """UTF-8 canonical JSON bytes for obj."""
    return _encode(obj).encode("utf-8")


def digest(obj: Any) -> str:
    """``sha256:`` plus lowercase hex over the canonical bytes of obj."""
    return "sha256:" + hashlib.sha256(canonical_bytes(obj)).hexdigest()


__all__ = ["canonical_json", "canonical_bytes", "digest"]
