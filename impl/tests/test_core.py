"""Tests for the afDNS core primitives."""

from __future__ import annotations

import base64
import copy
import hashlib
import json

import pytest

from afdns import canonical, crypto, ids, timeutil, validation
from afdns.errors import (
    AfdnsError,
    Conflict,
    DependencyUnavailable,
    Forbidden,
    Gone,
    InternalError,
    NotFound,
    RateLimited,
    Unauthorized,
)


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# --- ULIDs and identifiers -------------------------------------------------


def test_ulid_uniqueness_and_format():
    values = {ids.new_ulid() for _ in range(2000)}
    assert len(values) == 2000
    for value in values:
        assert len(value) == 26
        assert ids.is_ulid(value)
        assert value[0] in "01234567"


def test_new_id_prefix_and_validation_helpers():
    org_id = ids.new_id("org")
    assert org_id.startswith("org_")
    assert len(org_id) == 30
    with_underscore = ids.new_id("org_")
    assert with_underscore.startswith("org_") and ids.is_valid_id(with_underscore, "org")
    assert ids.is_valid_id(org_id, "org")
    assert not ids.is_valid_id(org_id, "agt")
    # Spec example identifiers are shorter than a ULID but schema-valid.
    assert ids.is_valid_id("org_01JBANKB", "org")
    assert not ids.is_ulid("org_01JBANKB")


def test_parse_agent_ref_roundtrip_and_rejection():
    org_id = ids.new_id("org")
    agent_id = ids.new_id("agt")
    ref = ids.build_agent_ref(org_id, agent_id)
    assert ref == f"urn:afdns:agent:{org_id}:{agent_id}"
    assert ids.parse_agent_ref(ref) == (org_id, agent_id)

    for bad in (
        "",
        "urn:afdns:agent:org_only",
        f"urn:afdns:agent:org_01JBANKB:not-an-agent",
        f"urn:afdns:user:{org_id}:{agent_id}",
    ):
        with pytest.raises(AfdnsError) as exc:
            ids.parse_agent_ref(bad)
        assert exc.value.code == "invalid_request"


# --- Canonical JSON --------------------------------------------------------


def test_canonical_bytes_known_vectors():
    assert canonical.canonical_bytes({"b": 1, "a": 2}) == b'{"a":2,"b":1}'
    assert (
        canonical.canonical_bytes(
            {"z": [1, True, None, "x"], "a": {"d": 4, "c": 3}}
        )
        == b'{"a":{"c":3,"d":4},"z":[1,true,null,"x"]}'
    )
    assert (
        canonical.canonical_bytes({"s": 'a"\\\n\t\x01'})
        == b'{"s":"a\\"\\\\\\n\\t\\u0001"}'
    )
    assert canonical.canonical_bytes({"empty": {}, "arr": []}) == (
        b'{"arr":[],"empty":{}}'
    )


def test_canonical_utf16_key_ordering():
    # U+1F600 sorts before U+FFFD in UTF-16 (D83D < FFFD), unlike code points.
    encoded = canonical.canonical_json({"\ufffd": 1, "\U0001F600": 2})
    assert encoded == '{"\U0001F600":2,"\ufffd":1}'


def test_canonical_numbers_and_rejections():
    assert canonical.canonical_bytes({"a": 12.0}) == b'{"a":12}'
    assert canonical.canonical_bytes({"a": -0.0}) == b'{"a":0}'
    for bad in (1.5, float("nan"), float("inf"), 1e21):
        with pytest.raises(ValueError):
            canonical.canonical_bytes({"x": bad})
    with pytest.raises(TypeError):
        canonical.canonical_bytes({1: "not-a-string-key"})
    with pytest.raises(TypeError):
        canonical.canonical_bytes(object())
    with pytest.raises(ValueError):
        canonical.canonical_bytes("\ud800")


def test_digest_stability_and_known_vector():
    assert (
        canonical.digest({"a": 1})
        == "sha256:015abd7f5cc57a2dd94b7590f04ad8084273905ee33ec5cebeae62276a97f862"
    )
    first = {"b": [1, 2], "a": {"y": True, "x": None}}
    second = {"a": {"x": None, "y": True}, "b": [1, 2]}
    assert canonical.digest(first) == canonical.digest(second)
    assert canonical.digest(first).startswith("sha256:")
    assert len(canonical.digest(first)) == len("sha256:") + 64


# --- Keys and JWS ----------------------------------------------------------


def test_jwk_shape_and_thumbprint():
    private_pem, jwk = crypto.generate_key()
    assert isinstance(private_pem, str)
    assert private_pem.startswith("-----BEGIN PRIVATE KEY-----")
    assert set(jwk) == {"kty", "crv", "x", "kid"}
    assert jwk["kty"] == "OKP"
    assert jwk["crv"] == "Ed25519"
    assert len(_b64url_decode(jwk["x"])) == 32

    required = json.dumps(
        {"crv": "Ed25519", "kty": "OKP", "x": jwk["x"]},
        separators=(",", ":"),
        sort_keys=True,
    ).encode()
    expected = _b64url(hashlib.sha256(required).digest())
    assert jwk["kid"] == expected
    assert crypto.jwk_thumbprint(jwk) == expected
    assert crypto.dpop_thumbprint(jwk) == expected
    assert crypto.public_jwk_from_private_pem(private_pem) == jwk


def test_sign_verify_roundtrip_and_jws_shape():
    private_pem, jwk = crypto.generate_key()
    payload = b'{"grant_id":"grt_test"}'
    kid = "org_bankb_key_1"
    token = crypto.sign_jws(payload, private_pem, kid, "afdns-grant+jwt")

    parts = token.split(".")
    assert len(parts) == 3
    header = json.loads(_b64url_decode(parts[0]))
    assert header == {"alg": "EdDSA", "kid": kid, "typ": "afdns-grant+jwt"}
    assert crypto.verify_jws(token, jwk) == payload
    assert crypto.verify_jws(token, jwk, expected_typ="afdns-grant+jwt") == payload

    with pytest.raises(AfdnsError) as exc:
        crypto.verify_jws(token, jwk, expected_typ="other-typ")
    assert exc.value.code == "invalid_signature"


def test_verify_rejects_tampering_and_bad_algorithms():
    private_pem, jwk = crypto.generate_key()
    payload = b'{"a":1}'
    token = crypto.sign_jws(payload, private_pem, "kid", "JWT")
    header_b64, payload_b64, sig_b64 = token.split(".")

    tampered_payload = _b64url(b'{"a":2}')
    with pytest.raises(AfdnsError) as exc:
        crypto.verify_jws(f"{header_b64}.{tampered_payload}.{sig_b64}", jwk)
    assert exc.value.code == "invalid_signature"

    # Flip the first signature character: the last one can share padding bits.
    flipped = "B" if sig_b64[0] == "A" else "A"
    with pytest.raises(AfdnsError) as exc:
        crypto.verify_jws(f"{header_b64}.{payload_b64}.{flipped}{sig_b64[1:]}", jwk)
    assert exc.value.code == "invalid_signature"

    other_pem, other_jwk = crypto.generate_key()
    with pytest.raises(AfdnsError) as exc:
        crypto.verify_jws(token, other_jwk)
    assert exc.value.code == "invalid_signature"

    none_header = _b64url(b'{"alg":"none","typ":"JWT"}')
    with pytest.raises(AfdnsError) as exc:
        crypto.verify_jws(f"{none_header}.{payload_b64}.", jwk)
    assert exc.value.code == "invalid_signature"

    with pytest.raises(AfdnsError) as exc:
        crypto.verify_jws("not.a.jws", jwk)
    assert exc.value.code == "invalid_signature"


# --- DPoP ------------------------------------------------------------------


def test_dpop_accepts_matching_proof():
    private_pem, jwk = crypto.generate_key()
    htm = "POST"
    htu = "https://bank-b.example/mcp"
    proof = crypto.sign_dpop(private_pem, jwk, htm=htm, htu=htu)
    claims = crypto.verify_dpop(
        proof, htm=htm, htu=htu, jkt=crypto.dpop_thumbprint(jwk)
    )
    assert claims["htm"] == htm
    assert claims["htu"] == htu
    assert isinstance(claims["iat"], int)
    assert isinstance(claims["jti"], str) and claims["jti"]

    # Default HTTPS port is normalized for htu comparison.
    proof = crypto.sign_dpop(
        private_pem, jwk, htm=htm, htu="https://bank-b.example:443/mcp"
    )
    crypto.verify_dpop(proof, htm=htm, htu=htu, jkt=crypto.dpop_thumbprint(jwk))


def test_dpop_rejects_wrong_bindings_and_stale_proofs():
    private_pem, jwk = crypto.generate_key()
    htm = "POST"
    htu = "https://bank-b.example/mcp"
    jkt = crypto.dpop_thumbprint(jwk)
    now_seconds = timeutil.unix_seconds(timeutil.now())
    proof = crypto.sign_dpop(private_pem, jwk, htm=htm, htu=htu, iat=now_seconds)

    for kwargs in (
        {"htm": "GET", "htu": htu, "jkt": jkt},
        {"htm": htm, "htu": "https://bank-b.example/other", "jkt": jkt},
        {"htm": htm, "htu": htu, "jkt": "a" * 43},
    ):
        with pytest.raises(AfdnsError) as exc:
            crypto.verify_dpop(proof, **kwargs)
        assert exc.value.code == "grant_proof_invalid"

    other_pem, other_jwk = crypto.generate_key()
    wrong_key_proof = crypto.sign_dpop(
        other_pem, other_jwk, htm=htm, htu=htu, iat=now_seconds
    )
    with pytest.raises(AfdnsError) as exc:
        crypto.verify_dpop(wrong_key_proof, htm=htm, htu=htu, jkt=jkt)
    assert exc.value.code == "grant_proof_invalid"

    stale = crypto.sign_dpop(
        private_pem, jwk, htm=htm, htu=htu, iat=now_seconds - 600
    )
    with pytest.raises(AfdnsError) as exc:
        crypto.verify_dpop(stale, htm=htm, htu=htu, jkt=jkt, max_age_seconds=300)
    assert exc.value.code == "grant_proof_invalid"

    future = crypto.sign_dpop(
        private_pem, jwk, htm=htm, htu=htu, iat=now_seconds + 120
    )
    with pytest.raises(AfdnsError) as exc:
        crypto.verify_dpop(future, htm=htm, htu=htu, jkt=jkt)
    assert exc.value.code == "grant_proof_invalid"


# --- Schema validation -----------------------------------------------------


def _manifest() -> dict:
    return {
        "schema_version": "0.1.0",
        "org_id": "org_01JBANKB",
        "agent_id": "agt_01JDISPUTE",
        "display_name": "Dispute Resolution Agent",
        "description": "Reviews card dispute evidence and returns a decision.",
        "service_type": "agent",
        "execution": "seller-hosted",
        "version": "2.1.0",
        "capabilities": [
            {
                "id": "dispute.resolve",
                "name": "Resolve a card dispute",
                "description": "Returns uphold, reject, or escalate.",
            }
        ],
        "protocols": [
            {
                "type": "mcp",
                "endpoint": "https://bank-b.example/mcp",
                "transport": "streamable-http",
                "auth": "oauth2",
            }
        ],
        "price": {"unit": "UAP", "amount": 12, "mode": "per_call"},
        "data_classes": ["transaction_id"],
        "visibility": "public",
        "issued_at": "2026-11-20T10:00:00Z",
        "expires_at": "2026-11-21T10:00:00Z",
    }


def _memo() -> dict:
    return {
        "memo_id": "memo_01JABCDEF",
        "schema_version": "0.1.0",
        "state": "sent",
        "buyer": {
            "org_id": "org_01JBANKA",
            "agent_id": "agt_01JACCOUNT",
            "user_ref": "usr_ref_7",
        },
        "seller": {"org_id": "org_01JBANKB", "agent_id": "agt_01JDISPUTE"},
        "purpose": "resolve a disputed card transaction",
        "scopes": ["dispute:read", "dispute:respond"],
        "data_classes": ["transaction_id", "customer_reference"],
        "requested_ttl_seconds": 3600,
        "max_calls": 100,
        "price_ack": {"unit": "UAP", "amount": 12, "mode": "per_call"},
        "approval": "human",
        "created_at": "2026-11-20T10:00:00Z",
        "expires_at": "2026-11-21T10:00:00Z",
        "buyer_signature": {
            "alg": "EdDSA",
            "kid": "org_bank_a_key_1",
            "jws": "x" * 64,
        },
    }


def _grant() -> dict:
    return {
        "iss": "https://afdns.example",
        "sub": "org_01JBANKA",
        "aud": "org_01JBANKB",
        "agent_id": "agt_01JDISPUTE",
        "scope": ["dispute:read", "dispute:respond"],
        "memo_id": "memo_01JABCDEF",
        "grant_id": "grt_01JABCDEF",
        "jti": ids.new_ulid(),
        "iat": 1780000000,
        "exp": 1780003600,
        "cnf": {"jkt": "x" * 43},
        "budget": {"unit": "calls", "max": 100},
        "price_version": "uap:12:per_call",
        "policy_version": 42,
    }


def _assert_invalid(func, obj: dict) -> None:
    with pytest.raises(AfdnsError) as exc:
        func(obj)
    assert exc.value.code == "invalid_request"
    assert exc.value.http_status == 400
    assert exc.value.details is not None
    errors = exc.value.details["errors"]
    assert errors and {"path", "message"} <= set(errors[0])


def test_manifest_schema_accepts_and_rejects():
    manifest = _manifest()
    validation.validate_manifest(manifest)
    assert validation.load_schema("manifest")["title"] == "afDNS manifest"

    missing = copy.deepcopy(manifest)
    del missing["display_name"]
    _assert_invalid(validation.validate_manifest, missing)

    no_endpoint = copy.deepcopy(manifest)
    no_endpoint["protocols"] = [{"type": "mcp", "auth": "oauth2"}]
    _assert_invalid(validation.validate_manifest, no_endpoint)

    bad_visibility = copy.deepcopy(manifest)
    bad_visibility["visibility"] = "everyone"
    _assert_invalid(validation.validate_manifest, bad_visibility)

    unknown_field = copy.deepcopy(manifest)
    unknown_field["surprise"] = True
    _assert_invalid(validation.validate_manifest, unknown_field)

    # The schema allows any number, but afDNS digests use integer UAP amounts.
    fractional = copy.deepcopy(manifest)
    fractional["price"]["amount"] = 12.5
    _assert_invalid(validation.validate_manifest, fractional)


def test_memo_schema_accepts_and_rejects():
    memo = _memo()
    validation.validate_memo(memo)

    bad_ttl = copy.deepcopy(memo)
    bad_ttl["requested_ttl_seconds"] = 10
    _assert_invalid(validation.validate_memo, bad_ttl)

    missing_signature = copy.deepcopy(memo)
    del missing_signature["buyer_signature"]
    _assert_invalid(validation.validate_memo, missing_signature)

    bad_state = copy.deepcopy(memo)
    bad_state["state"] = "unknown"
    _assert_invalid(validation.validate_memo, bad_state)

    unknown_field = copy.deepcopy(memo)
    unknown_field["payload"] = {"secret": True}
    _assert_invalid(validation.validate_memo, unknown_field)


def test_grant_schema_accepts_and_rejects():
    claims = _grant()
    validation.validate_grant(claims)

    missing_cnf = copy.deepcopy(claims)
    del missing_cnf["cnf"]
    _assert_invalid(validation.validate_grant, missing_cnf)

    bad_aud = copy.deepcopy(claims)
    bad_aud["aud"] = "not-an-org"
    _assert_invalid(validation.validate_grant, bad_aud)

    bad_scope = copy.deepcopy(claims)
    bad_scope["scope"] = []
    _assert_invalid(validation.validate_grant, bad_scope)

    unknown_field = copy.deepcopy(claims)
    unknown_field["raw_user_id"] = "user@example.com"
    _assert_invalid(validation.validate_grant, unknown_field)


# --- Errors and time -------------------------------------------------------


def test_error_to_problem_shape():
    error = AfdnsError(
        "invalid_request",
        "field display_name is required",
        details={"field": "display_name"},
    )
    assert error.to_problem("req_01JABC") == {
        "type": "https://afdns.example/problems/invalid-request",
        "title": "Invalid request",
        "status": 400,
        "code": "invalid_request",
        "detail": "field display_name is required",
        "request_id": "req_01JABC",
        "retryable": False,
        "details": {"field": "display_name"},
    }
    assert "details" not in AfdnsError("not_found", "missing").to_problem()
    assert AfdnsError("not_found", "missing").to_problem()["request_id"] is None


def test_error_positional_message_uses_subclass_code():
    error = NotFound("memo not found")
    assert error.code == "not_found"
    assert error.message == "memo not found"
    assert error.to_problem()["status"] == 404


def test_error_subclass_defaults_and_statuses():
    cases = [
        (Unauthorized, "unauthenticated", 401, False),
        (Forbidden, "forbidden", 403, False),
        (NotFound, "not_found", 404, False),
        (Conflict, "conflict", 409, False),
        (Gone, "memo_expired", 410, False),
        (RateLimited, "rate_limited", 429, True),
        (DependencyUnavailable, "dependency_unavailable", 503, True),
        (InternalError, "internal_error", 500, True),
    ]
    for cls, code, status, retryable in cases:
        error = cls()
        assert error.code == code
        assert error.http_status == status
        assert error.retryable is retryable
        assert error.to_problem()["status"] == status

    assert Forbidden("grant_audience_mismatch", "wrong seller").http_status == 403
    assert Gone("cursor_expired", "old cursor").retryable is True
    assert AfdnsError("stale_manifest", "expired").retryable is True


def test_time_helpers():
    dt = timeutil.parse_rfc3339("2026-11-20T15:30:00+05:30")
    assert timeutil.rfc3339(dt) == "2026-11-20T10:00:00Z"
    assert timeutil.unix_seconds(dt) == 1795168800
    assert timeutil.rfc3339(timeutil.from_unix(1795168800)) == "2026-11-20T10:00:00Z"
    assert timeutil.rfc3339(timeutil.now()).endswith("Z")

    with pytest.raises(ValueError):
        timeutil.parse_rfc3339("2026-11-20T10:00:00")
    with pytest.raises(ValueError):
        timeutil.parse_rfc3339("yesterday")
