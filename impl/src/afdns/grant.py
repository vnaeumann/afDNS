"""Grant claims, proof-of-possession binding, and token helpers."""

from __future__ import annotations

import base64
import hmac
import json
from datetime import datetime
from typing import Any

from . import canonical, crypto, ids, timeutil
from .errors import AfdnsError

GRANT_TTL_DEFAULT = 3600
GRANT_TTL_MAX = 86400
CLOCK_SKEW_SECONDS = 60
GRANT_TYP = "afdns-grant+jwt"
_PROOF_MAX_AGE_SECONDS = 300


def validate_cnf(cnf: Any) -> dict[str, str]:
    """Require exactly one proof-of-possession thumbprint binding."""
    if not isinstance(cnf, dict):
        raise AfdnsError("grant_proof_invalid", "cnf is required")
    unknown = set(cnf) - {"jkt", "x5t#S256"}
    if unknown:
        raise AfdnsError(
            "grant_proof_invalid",
            "cnf has unsupported members",
            details={"members": sorted(unknown)},
        )
    if ("jkt" in cnf) == ("x5t#S256" in cnf):
        raise AfdnsError(
            "grant_proof_invalid", "cnf must contain exactly one of jkt or x5t#S256"
        )
    name = "jkt" if "jkt" in cnf else "x5t#S256"
    value = cnf[name]
    if not isinstance(value, str) or not value or len(value) > 128:
        raise AfdnsError(
            "grant_proof_invalid", f"cnf.{name} must be a non-empty string"
        )
    return {name: value}


def check_ttl(requested: int | None, approved: int) -> int:
    if requested is None:
        ttl = min(GRANT_TTL_DEFAULT, approved)
    else:
        if isinstance(requested, bool) or not isinstance(requested, int):
            raise AfdnsError("invalid_request", "requested_ttl_seconds must be an integer")
        ttl = requested
    if ttl < 1:
        raise AfdnsError("invalid_request", "requested_ttl_seconds must be positive")
    if ttl > GRANT_TTL_MAX:
        raise AfdnsError(
            "ttl_exceeds_approval",
            f"grant TTL may not exceed {GRANT_TTL_MAX} seconds",
            http_status=400,
        )
    if ttl > approved:
        raise AfdnsError(
            "ttl_exceeds_approval",
            "requested TTL exceeds the seller's approval",
            details={"approved_ttl_seconds": approved},
            http_status=400,
        )
    return ttl


def build_claims(
    *,
    issuer: str,
    memo: dict[str, Any],
    grant_id: str,
    cnf: dict[str, str],
    ttl_seconds: int,
    now: datetime,
) -> dict[str, Any]:
    iat = timeutil.unix_seconds(now)
    claims: dict[str, Any] = {
        "iss": issuer,
        "sub": memo["buyer"]["org_id"],
        "aud": memo["seller"]["org_id"],
        "agent_id": memo["seller"]["agent_id"],
        "scope": list(memo["scopes"]),
        "memo_id": memo["memo_id"],
        "grant_id": grant_id,
        "jti": ids.new_id("jti"),
        "iat": iat,
        "exp": iat + ttl_seconds,
        "cnf": dict(cnf),
        "budget": {"unit": "calls", "max": memo["max_calls"]},
    }
    price = memo.get("price_ack")
    if isinstance(price, dict):
        amount = price.get("amount")
        if isinstance(amount, float) and amount.is_integer():
            amount = int(amount)
        claims["price_version"] = f"uap:{amount}:{price.get('mode')}"
    user_ref = (memo.get("buyer") or {}).get("user_ref")
    if user_ref:
        claims["user_ref"] = user_ref
    return claims


def sign_claims(claims: dict[str, Any], private_pem: str, kid: str) -> str:
    return crypto.sign_jws(canonical.canonical_bytes(claims), private_pem, kid, GRANT_TYP)


def _b64url_decode(segment: str) -> bytes:
    if len(segment) % 4 == 1:
        raise ValueError("invalid base64url length")
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def header(token: str) -> dict[str, Any]:
    """Decode an unverified JWS header to resolve ``kid``."""
    if not isinstance(token, str):
        raise AfdnsError("invalid_signature", "grant must be a compact JWS string")
    parts = token.split(".")
    if len(parts) != 3:
        raise AfdnsError("invalid_signature", "grant must have three JWS segments")
    try:
        value = json.loads(_b64url_decode(parts[0]))
    except (ValueError, TypeError, json.JSONDecodeError):
        raise AfdnsError("invalid_signature", "grant header is not valid JSON") from None
    if not isinstance(value, dict):
        raise AfdnsError("invalid_signature", "grant header must be an object")
    return value


def verify_token(token: str, public_jwk: dict[str, Any]) -> dict[str, Any]:
    """Verify the root signature and return decoded claims."""
    payload = crypto.verify_jws(token, public_jwk, expected_typ=GRANT_TYP)
    try:
        claims = json.loads(payload)
    except (ValueError, TypeError, json.JSONDecodeError):
        raise AfdnsError("invalid_signature", "grant payload is not valid JSON") from None
    if not isinstance(claims, dict):
        raise AfdnsError("invalid_signature", "grant claims must be an object")
    required = (
        "iss",
        "sub",
        "aud",
        "agent_id",
        "scope",
        "memo_id",
        "grant_id",
        "jti",
        "iat",
        "exp",
        "cnf",
    )
    missing = [name for name in required if name not in claims]
    if missing:
        raise AfdnsError(
            "invalid_signature",
            "grant claims are missing required members",
            details={"missing": missing},
        )
    if isinstance(claims["exp"], bool) or not isinstance(claims["exp"], int):
        raise AfdnsError("invalid_signature", "grant exp must be an integer")
    if isinstance(claims["iat"], bool) or not isinstance(claims["iat"], int):
        raise AfdnsError("invalid_signature", "grant iat must be an integer")
    if claims["exp"] < claims["iat"]:
        raise AfdnsError("invalid_signature", "grant exp is before iat")
    if not isinstance(claims["cnf"], dict) or not claims["cnf"]:
        raise AfdnsError("invalid_signature", "grant cnf must be a non-empty object")
    if not isinstance(claims["scope"], list) or not claims["scope"]:
        raise AfdnsError("invalid_signature", "grant scope must be a non-empty list")
    return claims


def check_proof(
    cnf: dict[str, str],
    *,
    dpop_proof: str | None,
    dpop_htm: str | None,
    dpop_htu: str | None,
    mtls_thumbprint: str | None,
    now: datetime,
) -> None:
    """Verify an optional DPoP or mTLS proof against the grant's ``cnf``."""
    if dpop_proof is not None:
        if not isinstance(dpop_proof, str):
            raise AfdnsError("grant_proof_invalid", "DPoP proof must be a compact JWS")
        if "jkt" not in cnf:
            raise AfdnsError(
                "grant_proof_invalid", "grant cnf is mTLS-bound, not DPoP-bound"
            )
        if (dpop_htm is None) != (dpop_htu is None):
            raise AfdnsError(
                "grant_proof_invalid",
                "DPoP verification needs both the request method and URI",
            )
        htm, htu = dpop_htm, dpop_htu
        if htm is None:
            # A direct registry call has no HTTP request context. Fall back to
            # the proof's own htm/htu; callers that know the request (MCP/HTTP)
            # should pass the expected values and get the binding checked.
            try:
                parts = dpop_proof.split(".")
                proof_claims = json.loads(_b64url_decode(parts[1]))
            except (ValueError, TypeError, IndexError, json.JSONDecodeError):
                raise AfdnsError("grant_proof_invalid", "DPoP proof is malformed") from None
            if not isinstance(proof_claims, dict):
                raise AfdnsError("grant_proof_invalid", "DPoP proof is malformed")
            htm = proof_claims.get("htm")
            htu = proof_claims.get("htu")
        crypto.verify_dpop(
            dpop_proof,
            htm=htm,
            htu=htu,
            jkt=cnf["jkt"],
            max_age_seconds=_PROOF_MAX_AGE_SECONDS,
            now=now,
        )
    if mtls_thumbprint is not None:
        if "x5t#S256" not in cnf:
            raise AfdnsError(
                "grant_proof_invalid", "grant cnf is DPoP-bound, not mTLS-bound"
            )
        if not isinstance(mtls_thumbprint, str) or not hmac.compare_digest(
            mtls_thumbprint, cnf["x5t#S256"]
        ):
            raise AfdnsError(
                "grant_proof_invalid", "mTLS thumbprint does not match cnf"
            )


__all__ = [
    "GRANT_TTL_DEFAULT",
    "GRANT_TTL_MAX",
    "CLOCK_SKEW_SECONDS",
    "GRANT_TYP",
    "validate_cnf",
    "check_ttl",
    "build_claims",
    "sign_claims",
    "header",
    "verify_token",
    "check_proof",
]
