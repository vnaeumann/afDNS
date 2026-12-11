"""Ed25519 keys, compact JWS, JWK thumbprints, and DPoP proofs."""

from __future__ import annotations

from functools import lru_cache

import base64
import hashlib
import hmac
import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from . import canonical, ids, timeutil
from .errors import AfdnsError

_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]*$")
_DPOP_TYP = "dpop+jwt"
_CLOCK_SKEW_SECONDS = 60


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or _B64URL_RE.fullmatch(text) is None:
        raise ValueError("invalid base64url value")
    if len(text) % 4 == 1:
        raise ValueError("invalid base64url length")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _public_jwk(public_key: Ed25519PublicKey, kid: str | None = None) -> dict[str, str]:
    raw = public_key.public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    jwk = {
        "kty": "OKP",
        "crv": "Ed25519",
        "x": _b64url_encode(raw),
    }
    jwk["kid"] = kid or jwk_thumbprint(jwk)
    return jwk


def _load_private_key(private_pem: str | bytes) -> Ed25519PrivateKey:
    if isinstance(private_pem, bytes):
        private_pem = private_pem.decode("ascii")
    key = serialization.load_pem_private_key(private_pem.encode("ascii"), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("private key is not Ed25519")
    return key


@lru_cache(maxsize=256)
def _cached_private_key(private_pem: str) -> Ed25519PrivateKey:
    if isinstance(private_pem, bytes):
        private_pem = private_pem.decode("ascii")
    return _load_private_key(private_pem)


def _public_key_from_jwk(jwk: dict[str, Any]) -> Ed25519PublicKey:
    if not isinstance(jwk, dict):
        raise ValueError("JWK must be an object")
    if jwk.get("kty") != "OKP" or jwk.get("crv") != "Ed25519":
        raise ValueError("JWK must be an Ed25519 OKP key")
    x = jwk.get("x")
    if not isinstance(x, str):
        raise ValueError("JWK lacks x")
    raw = _b64url_decode(x)
    if len(raw) != 32:
        raise ValueError("Ed25519 public key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def generate_key() -> tuple[str, dict[str, str]]:
    """Return ``(private_pem, public_jwk)`` for a new Ed25519 key."""
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    return private_pem, _public_jwk(private_key.public_key())


def public_jwk_from_private_pem(private_pem: str | bytes) -> dict[str, str]:
    """Derive the public JWK (with kid) from a stored private PEM."""
    return _public_jwk(_cached_private_key(private_pem).public_key())


def jwk_thumbprint(jwk: dict[str, Any]) -> str:
    """RFC 7638 SHA-256 thumbprint, base64url without padding."""
    if not isinstance(jwk, dict):
        raise ValueError("JWK must be an object")
    if jwk.get("kty") != "OKP" or jwk.get("crv") != "Ed25519":
        raise ValueError("only Ed25519 OKP JWKs are supported")
    x = jwk.get("x")
    if not isinstance(x, str) or not x:
        raise ValueError("JWK lacks x")
    required = {"crv": "Ed25519", "kty": "OKP", "x": x}
    return _b64url_encode(hashlib.sha256(canonical.canonical_bytes(required)).digest())


def dpop_thumbprint(jwk: dict[str, Any]) -> str:
    """DPoP ``jkt`` for an Ed25519 JWK (same value as the JWK thumbprint)."""
    return jwk_thumbprint(jwk)


def _sign_compact(
    header: dict[str, Any], payload: Any, private_pem: str | bytes
) -> str:
    header_b64 = _b64url_encode(canonical.canonical_bytes(header))
    payload_b64 = _b64url_encode(canonical.canonical_bytes(payload))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = _cached_private_key(private_pem).sign(signing_input)
    return f"{header_b64}.{payload_b64}.{_b64url_encode(signature)}"


def sign_jws(
    payload: bytes,
    private_pem: str,
    kid: str,
    typ: str = "JWT",
) -> str:
    """Sign bytes as a compact JWS with ``alg=EdDSA``."""
    if not isinstance(payload, (bytes, bytearray)):
        raise TypeError("payload must be bytes")
    header = {"alg": "EdDSA", "kid": kid, "typ": typ}
    header_b64 = _b64url_encode(canonical.canonical_bytes(header))
    payload_b64 = _b64url_encode(bytes(payload))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = _cached_private_key(private_pem).sign(signing_input)
    return f"{header_b64}.{payload_b64}.{_b64url_encode(signature)}"


def _parse_token(
    token: str,
) -> tuple[dict[str, Any], bytes, bytes, bytes]:
    if not isinstance(token, str):
        raise ValueError("JWS must be a string")
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("JWS must have three segments")
    header = json.loads(_b64url_decode(parts[0]))
    if not isinstance(header, dict):
        raise ValueError("JWS header must be an object")
    payload = _b64url_decode(parts[1])
    signature = _b64url_decode(parts[2])
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    return header, payload, signing_input, signature


def _verify_signature(
    header: dict[str, Any],
    signing_input: bytes,
    signature: bytes,
    public_jwk: dict[str, Any],
) -> None:
    if header.get("alg") != "EdDSA":
        raise AfdnsError("invalid_signature", "unsupported JWS algorithm")
    if header.get("crit") is not None or header.get("b64") is not None:
        raise AfdnsError("invalid_signature", "unsupported critical JWS header")
    try:
        key = _public_key_from_jwk(public_jwk)
    except ValueError as exc:
        raise AfdnsError("invalid_signature", "invalid verification key") from exc
    try:
        key.verify(signature, signing_input)
    except InvalidSignature as exc:
        raise AfdnsError("invalid_signature", "JWS signature does not verify") from exc


def verify_jws(
    token: str,
    public_jwk: dict[str, Any],
    *,
    expected_typ: str | None = None,
) -> bytes:
    """Verify a compact EdDSA JWS and return its payload bytes."""
    try:
        header, payload, signing_input, signature = _parse_token(token)
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise AfdnsError("invalid_signature", "malformed JWS") from exc
    if expected_typ is not None and header.get("typ") != expected_typ:
        raise AfdnsError("invalid_signature", "unexpected JWS typ")
    _verify_signature(header, signing_input, signature, public_jwk)
    return payload


def sign_dpop(
    private_pem: str,
    public_jwk: dict[str, Any],
    *,
    htm: str,
    htu: str,
    iat: int | None = None,
    jti: str | None = None,
) -> str:
    """Build a DPoP proof JWS for tests and dev clients."""
    if iat is None:
        iat = timeutil.unix_seconds(timeutil.now())
    header = {
        "alg": "EdDSA",
        "typ": _DPOP_TYP,
        "jwk": {name: public_jwk[name] for name in ("kty", "crv", "x")},
    }
    claims = {
        "htm": htm,
        "htu": htu,
        "iat": int(iat),
        "jti": jti or ids.new_ulid(),
    }
    return _sign_compact(header, claims, private_pem)


def _normalize_htu(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    scheme = parts.scheme.lower()
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80
    netloc = host if port in (None, default_port) else f"{host}:{port}"
    return f"{scheme}://{netloc}{parts.path or '/'}"


def verify_dpop(
    proof: str,
    *,
    htm: str,
    htu: str,
    jkt: str,
    max_age_seconds: int = 300,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Verify a DPoP proof and its thumbprint binding.

    Raises ``AfdnsError(code="grant_proof_invalid")`` on any failure.
    Callers remain responsible for replay detection on ``jti``.
    """

    def fail(detail: str) -> None:
        raise AfdnsError("grant_proof_invalid", detail)

    try:
        header, payload, signing_input, signature = _parse_token(proof)
    except (ValueError, TypeError, json.JSONDecodeError):
        fail("DPoP proof is not a valid compact JWS")

    if header.get("alg") != "EdDSA":
        fail("DPoP proof alg must be EdDSA")
    typ = header.get("typ")
    if typ is not None and typ != _DPOP_TYP:
        fail("DPoP proof typ must be dpop+jwt")
    header_jwk = header.get("jwk")
    if not isinstance(header_jwk, dict):
        fail("DPoP proof header lacks jwk")
    try:
        _verify_signature(header, signing_input, signature, header_jwk)
    except AfdnsError:
        fail("DPoP proof signature does not verify")

    try:
        claims = json.loads(payload)
        proof_thumbprint = jwk_thumbprint(header_jwk)
    except (ValueError, TypeError, json.JSONDecodeError):
        fail("DPoP proof is malformed")
    if not isinstance(claims, dict):
        fail("DPoP proof payload must be an object")

    if (
        not isinstance(jkt, str)
        or not jkt.isascii()
        or not hmac.compare_digest(proof_thumbprint, jkt)
    ):
        fail("DPoP key does not match the grant cnf.jkt")

    if claims.get("htm") != htm:
        fail("DPoP htm does not match the request method")
    expected_htu = _normalize_htu(htu)
    if expected_htu is None or _normalize_htu(claims.get("htu")) != expected_htu:
        fail("DPoP htu does not match the request URI")

    iat = claims.get("iat")
    if isinstance(iat, bool) or not isinstance(iat, int):
        fail("DPoP iat must be an integer")
    current = timeutil.unix_seconds(now if now is not None else timeutil.now())
    if iat > current + _CLOCK_SKEW_SECONDS:
        fail("DPoP iat is in the future")
    if current - iat > max_age_seconds:
        fail("DPoP proof is too old")

    jti = claims.get("jti")
    if not isinstance(jti, str) or not 1 <= len(jti) <= 128:
        fail("DPoP jti must be a non-empty string")
    return claims


__all__ = [
    "generate_key",
    "public_jwk_from_private_pem",
    "sign_jws",
    "verify_jws",
    "jwk_thumbprint",
    "dpop_thumbprint",
    "sign_dpop",
    "verify_dpop",
]
