"""Memo terms, counter narrowing, and state helpers.

The registry owns persistence and the clock; these functions are pure so the
term rules are easy to test and reason about.
"""

from __future__ import annotations

from typing import Any

from .errors import AfdnsError

MEMO_SCHEMA_VERSION = "0.1.0"
MEMO_TTL_SECONDS = 24 * 60 * 60
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 86400

ACTIVE_STATES = frozenset({"sent", "viewed", "countered", "accepted"})
OPEN_STATES = frozenset({"sent", "viewed", "countered", "accepted", "grant_issued"})
TERMINAL_STATES = frozenset({"denied", "expired", "revoked", "completed", "failed"})
ALL_STATES = frozenset(
    {
        "draft",
        "sent",
        "viewed",
        "countered",
        "accepted",
        "grant_issued",
        "active",
        "completed",
        "failed",
        "denied",
        "expired",
        "revoked",
    }
)

_PRICE_MODES = {"per_call", "per_session", "per_outcome", "subscription"}


def signable_terms(memo: dict[str, Any]) -> dict[str, Any]:
    """Terms covered by a party signature; state and signatures are excluded."""
    return {
        key: value
        for key, value in memo.items()
        if key not in ("state", "buyer_signature", "seller_signature")
    }


def check_price_ack(value: Any) -> None:
    if not isinstance(value, dict):
        raise AfdnsError("invalid_request", "price_ack must be an object")
    if value.get("unit") != "UAP":
        raise AfdnsError("invalid_request", "price_ack.unit must be UAP")
    amount = value.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount < 0:
        raise AfdnsError("invalid_request", "price_ack.amount must be non-negative")
    if value.get("mode") not in _PRICE_MODES:
        raise AfdnsError("invalid_request", "price_ack.mode is invalid")


def check_ttl(value: Any, *, field: str = "approved_ttl_seconds") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AfdnsError("invalid_request", f"{field} must be an integer")
    if not MIN_TTL_SECONDS <= value <= MAX_TTL_SECONDS:
        raise AfdnsError(
            "invalid_request",
            f"{field} must be between {MIN_TTL_SECONDS} and {MAX_TTL_SECONDS}",
        )
    return value


def check_counter(memo: dict[str, Any], counter: Any) -> None:
    """A counter may narrow scopes, TTL, calls, or price -- never expand them."""
    if not isinstance(counter, dict):
        raise AfdnsError("invalid_request", "counter must be an object")

    scopes = counter.get("scopes")
    if scopes is not None:
        if not isinstance(scopes, list) or not scopes:
            raise AfdnsError("counter_invalid", "counter.scopes must be a non-empty list")
        requested = set(memo["scopes"])
        if not set(scopes).issubset(requested):
            extra = sorted(set(scopes) - requested)
            raise AfdnsError(
                "counter_invalid",
                "counter expands the requested scopes",
                details={"extra_scopes": extra},
            )

    ttl = counter.get("approved_ttl_seconds")
    if ttl is not None:
        check_ttl(ttl, field="counter.approved_ttl_seconds")
        requested_ttl = memo["requested_ttl_seconds"]
        if ttl > requested_ttl:
            raise AfdnsError(
                "counter_invalid",
                "counter TTL exceeds the requested TTL",
                details={"requested_ttl_seconds": requested_ttl},
            )

    calls = counter.get("max_calls")
    if calls is not None:
        if isinstance(calls, bool) or not isinstance(calls, int) or calls < 1:
            raise AfdnsError("counter_invalid", "counter.max_calls must be positive")
        if calls > memo["max_calls"]:
            raise AfdnsError(
                "counter_invalid",
                "counter call cap exceeds the request",
                details={"max_calls": memo["max_calls"]},
            )

    price = counter.get("price_ack")
    if price is not None:
        check_price_ack(price)
        original = memo.get("price_ack") or {}
        if price["amount"] > original.get("amount", 0):
            raise AfdnsError(
                "counter_invalid",
                "counter price exceeds the acknowledged price",
                details={"price_ack": original},
            )


def apply_counter(memo: dict[str, Any], counter: dict[str, Any]) -> None:
    """Fold an accepted counter into the memo's effective terms."""
    if counter.get("scopes") is not None:
        memo["scopes"] = list(counter["scopes"])
    if counter.get("max_calls") is not None:
        memo["max_calls"] = counter["max_calls"]
    if counter.get("price_ack") is not None:
        memo["price_ack"] = dict(counter["price_ack"])
    ttl = counter.get("approved_ttl_seconds", memo["requested_ttl_seconds"])
    memo["approved_ttl_seconds"] = ttl
    memo["counter"] = dict(counter)


__all__ = [
    "MEMO_SCHEMA_VERSION",
    "MEMO_TTL_SECONDS",
    "MIN_TTL_SECONDS",
    "MAX_TTL_SECONDS",
    "ACTIVE_STATES",
    "OPEN_STATES",
    "TERMINAL_STATES",
    "ALL_STATES",
    "signable_terms",
    "check_price_ack",
    "check_ttl",
    "check_counter",
    "apply_counter",
]
