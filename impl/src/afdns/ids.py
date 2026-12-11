"""Dependency-free Crockford Base32 ULIDs and afDNS identifiers."""

from __future__ import annotations

import os
import re
import time

from .errors import AfdnsError

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
ULID_LENGTH = 26
_ULID_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
_TIMESTAMP_MASK = (1 << 48) - 1
_AGENT_REF_SCHEME = "urn:afdns:agent:"


def _encode_ulid(value: int) -> str:
    chars = [""] * ULID_LENGTH
    for index in range(ULID_LENGTH - 1, -1, -1):
        chars[index] = ALPHABET[value & 31]
        value >>= 5
    return "".join(chars)


def new_ulid(timestamp_ms: int | None = None) -> str:
    """Return a 26-character Crockford Base32 ULID.

    48 bits of millisecond timestamp followed by 80 random bits.
    """
    if timestamp_ms is None:
        timestamp_ms = int(time.time() * 1000)
    if not 0 <= timestamp_ms <= _TIMESTAMP_MASK:
        raise ValueError("ULID timestamp out of range")
    randomness = int.from_bytes(os.urandom(10), "big")
    return _encode_ulid((timestamp_ms << 80) | randomness)


def is_ulid(value: object) -> bool:
    """True when value is a canonical ULID string."""
    return (
        isinstance(value, str)
        and _ULID_RE.fullmatch(value) is not None
        and value[0] in "01234567"
    )


def _normalize_prefix(prefix: str) -> str:
    if not isinstance(prefix, str):
        raise TypeError("id prefix must be a string")
    name = prefix[:-1] if prefix.endswith("_") else prefix
    if re.fullmatch(r"[a-z][a-z0-9]*", name) is None:
        raise ValueError(f"invalid id prefix: {prefix!r}")
    return name


def new_id(prefix: str) -> str:
    """Return ``<prefix>_<ULID>``; accepts ``org`` or ``org_``."""
    return f"{_normalize_prefix(prefix)}_{new_ulid()}"


def is_valid_id(value: object, prefix: str) -> bool:
    """Schema-level check: ``<prefix>_`` plus 6-64 alphanumeric characters."""
    if not isinstance(value, str):
        return False
    name = prefix[:-1] if prefix.endswith("_") else prefix
    return re.fullmatch(rf"{re.escape(name)}_[A-Za-z0-9]{{6,64}}", value) is not None


def validate_id(value: object, prefix: str, field: str | None = None) -> str:
    """Return value if it is a valid identifier, else raise invalid_request."""
    if not is_valid_id(value, prefix):
        raise AfdnsError(
            "invalid_request",
            f"invalid {field or prefix.rstrip('_')} identifier",
            details={"field": field or prefix.rstrip("_"), "value": str(value)[:120]},
        )
    return value  # type: ignore[return-value]


def build_agent_ref(org_id: str, agent_id: str) -> str:
    """Build ``urn:afdns:agent:<org_id>:<agent_id>`` after validating both."""
    validate_id(org_id, "org", "org_id")
    validate_id(agent_id, "agt", "agent_id")
    return f"{_AGENT_REF_SCHEME}{org_id}:{agent_id}"


def parse_agent_ref(ref: str) -> tuple[str, str]:
    """Parse ``urn:afdns:agent:<org_id>:<agent_id>``.

    Raises ``AfdnsError(code="invalid_request")`` on malformed input.
    """
    if isinstance(ref, str):
        parts = ref.split(":")
        if (
            len(parts) == 5
            and parts[0].lower() == "urn"
            and parts[1].lower() == "afdns"
            and parts[2].lower() == "agent"
            and is_valid_id(parts[3], "org")
            and is_valid_id(parts[4], "agt")
        ):
            return parts[3], parts[4]
    raise AfdnsError(
        "invalid_request",
        "invalid agent reference",
        details={"agent_ref": str(ref)[:200]},
    )


__all__ = [
    "ALPHABET",
    "ULID_LENGTH",
    "new_ulid",
    "is_ulid",
    "new_id",
    "is_valid_id",
    "validate_id",
    "build_agent_ref",
    "parse_agent_ref",
]
