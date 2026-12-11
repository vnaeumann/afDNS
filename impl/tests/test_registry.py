"""Registry tests: manifest, discovery, memo, grant, revocation, audit.

Every test uses a temporary SQLite database and an injected clock.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone

import pytest

from afdns import canonical, crypto, timeutil
from afdns.errors import AfdnsError
from afdns.registry import Registry

START = datetime(2026, 5, 1, 9, 0, 0, tzinfo=timezone.utc)
ROOT = "https://root.afdns.test"
AGENT = "agt_01JDISPUTE000000000001"
KYC = "agt_01JKYC00000000000000002"
MODEL = "agt_01JMODEL000000000000003"
PRIVATE = "agt_01JPRIVATE000000000004"
PEERED = "agt_01JPEERED0000000000005"
EXTRA = ["agt_01JEXTRA000000000000006", "agt_01JEXTRA000000000000007",
         "agt_01JEXTRA000000000000008", "agt_01JEXTRA000000000000009",
         "agt_01JEXTRA00000000000000A"]
CNF = {"jkt": "A" * 43}


class Clock:
    def __init__(self, value: datetime = START) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value

    def advance(self, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def registry(tmp_path, clock):
    reg = Registry(tmp_path / "afdns.db", issuer=ROOT, clock=clock)
    reg.create_root_key()
    yield reg
    reg.close()


@pytest.fixture
def banks(registry):
    a = registry.admit_org("Bank A", token="token-bank-a")
    b = registry.admit_org("Bank B", token="token-bank-b")
    return a, b


def expect_code(code, fn):
    with pytest.raises(AfdnsError) as exc:
        fn()
    assert exc.value.code == code, exc.value
    return exc.value


def make_manifest(
    clock,
    org_id,
    agent_id,
    *,
    name="Dispute Resolution Agent",
    description="Reviews card dispute evidence and returns a decision.",
    capabilities=("dispute.resolve",),
    protocols=("a2a", "mcp"),
    price=12,
    visibility="public",
    service_type="agent",
    ttl=3600,
):
    entries = []
    for proto in protocols:
        if proto == "a2a":
            entries.append(
                {"type": "a2a", "card": "https://seller.test/card.json", "auth": "oauth2"}
            )
        elif proto == "mcp":
            entries.append(
                {
                    "type": "mcp",
                    "endpoint": "https://seller.test/mcp",
                    "transport": "streamable-http",
                    "auth": "oauth2",
                }
            )
        elif proto == "http":
            entries.append(
                {"type": "http", "endpoint": "https://seller.test/api", "auth": "api-key"}
            )
        else:
            entries.append({"type": proto, "auth": "none"})
    manifest = {
        "schema_version": "0.1.0",
        "org_id": org_id,
        "agent_id": agent_id,
        "display_name": name,
        "description": description,
        "service_type": service_type,
        "execution": "seller-hosted",
        "capabilities": [
            {"id": capability, "name": capability.replace(".", " ").title()}
            for capability in capabilities
        ],
        "protocols": entries,
        "visibility": visibility,
        "issued_at": timeutil.rfc3339(clock()),
        "expires_at": timeutil.rfc3339(clock() + timedelta(seconds=ttl)),
    }
    if price is not None:
        manifest["price"] = {"unit": "UAP", "amount": price, "mode": "per_call"}
    return manifest


def publish(registry, clock, org, agent_id=AGENT, **kwargs):
    return registry.publish_manifest(
        org["org_id"], make_manifest(clock, org["org_id"], agent_id, **kwargs)
    )


def request_memo(registry, buyer, seller, agent_id=AGENT, **kwargs):
    payload = {
        "seller_org_id": seller["org_id"],
        "seller_agent_id": agent_id,
        "purpose": "resolve a disputed card transaction",
        "scopes": ["dispute:read", "dispute:respond"],
        "data_classes": ["transaction_id"],
        "requested_ttl_seconds": 3600,
        "max_calls": 100,
    }
    payload.update(kwargs)
    return registry.request_connection(buyer["org_id"], **payload)


def accepted_memo(registry, buyer, seller, agent_id=AGENT, **kwargs):
    memo = request_memo(registry, buyer, seller, agent_id, **kwargs)
    registry.respond_to_memo(seller["org_id"], memo["memo_id"], action="accept")
    return registry.get_memo(buyer["org_id"], memo["memo_id"])


def issue(registry, buyer, memo, *, cnf=None, ttl=None):
    return registry.issue_grant(
        buyer["org_id"],
        memo_id=memo["memo_id"],
        cnf=dict(cnf or CNF),
        requested_ttl_seconds=ttl,
    )


# ---------------------------------------------------------------------------
# organizations and keys
# ---------------------------------------------------------------------------


def test_admit_org_returns_token_and_hides_secrets(registry):
    org = registry.admit_org("Bank A", dns_name="bank-a.test", token="token-bank-a")
    assert org["org_id"].startswith("org_")
    assert org["status"] == "active"
    assert org["token"] == "token-bank-a"
    assert len(org["keys"]) == 1
    stored = registry.get_org(org["org_id"])
    assert "token" not in stored
    assert "private_pem" not in json.dumps(stored)
    assert "private_pem" not in json.dumps(registry.jwks())


def test_resolve_token_and_unknown_token(registry):
    org = registry.admit_org("Bank A", token="token-bank-a")
    assert registry.resolve_token("token-bank-a") == org["org_id"]
    expect_code("unauthenticated", lambda: registry.resolve_token("nope"))
    expect_code("unauthenticated", lambda: registry.resolve_token(""))


def test_get_and_list_orgs(registry):
    a = registry.admit_org("Bank A", token="token-bank-a")
    b = registry.admit_org("Bank B", token="token-bank-b")
    listed = registry.list_orgs()
    assert {row["org_id"] for row in listed} == {a["org_id"], b["org_id"]}
    expect_code("not_found", lambda: registry.get_org("org_01JUNKNOWN000000000000"))


def test_jwks_contains_root_and_org_keys(registry, banks):
    keys = registry.jwks()["keys"]
    kids = {key["kid"] for key in keys}
    org = registry.get_org(banks[0]["org_id"])
    assert org["keys"][0]["kid"] in kids
    assert len(keys) == 3  # root + two org keys
    assert all(key["alg"] == "EdDSA" and key["use"] == "sig" for key in keys)


def test_create_root_key_is_single_active(registry):
    expect_code("conflict", registry.create_root_key)
    assert len(registry.jwks()["keys"]) == 1


# ---------------------------------------------------------------------------
# manifests and discovery
# ---------------------------------------------------------------------------


def test_publish_and_resolve(registry, clock, banks):
    a, b = banks
    published = publish(registry, clock, b)
    assert published["digest"].startswith("sha256:")
    assert published["agent_ref"] == f"urn:afdns:agent:{b['org_id']}:{AGENT}"
    signature = published["manifest"]["signature"]
    assert signature["kid"]
    signing_key = next(
        key for key in registry.jwks()["keys"] if key["kid"] == signature["kid"]
    )
    assert crypto.verify_jws(
        signature["jws"], signing_key, expected_typ="afdns-manifest+jws"
    ) == canonical.canonical_bytes(published["manifest"]["manifest"])
    resolved = registry.resolve_agent(published["agent_ref"], viewer_org=a["org_id"])
    assert resolved["digest"] == published["digest"]
    assert resolved["pointer_ttl_ms"] == 60000
    assert resolved["revocation_status"] == "active"
    assert canonical.digest(resolved["manifest"]["manifest"]) == published["digest"]
    assert registry.get_manifest(published["digest"])["manifest"]["display_name"] == (
        "Dispute Resolution Agent"
    )


def test_publish_rejects_org_mismatch(registry, clock, banks):
    a, b = banks
    manifest = make_manifest(clock, b["org_id"], AGENT)
    expect_code(
        "forbidden", lambda: registry.publish_manifest(a["org_id"], manifest)
    )


def test_publish_requires_signature_when_sign_false(registry, clock, banks):
    _, b = banks
    manifest = make_manifest(clock, b["org_id"], AGENT)
    expect_code(
        "invalid_request",
        lambda: registry.publish_manifest(b["org_id"], manifest, sign=False),
    )


def test_publish_rejects_expired_manifest(registry, clock, banks):
    _, b = banks
    manifest = make_manifest(clock, b["org_id"], AGENT, ttl=3600)
    manifest["expires_at"] = timeutil.rfc3339(clock() - timedelta(seconds=1))
    expect_code(
        "invalid_request", lambda: registry.publish_manifest(b["org_id"], manifest)
    )


def test_tampered_envelope_signature_rejected(registry, clock, banks):
    _, b = banks
    published = publish(registry, clock, b)
    envelope = published["manifest"]
    tampered = json.loads(json.dumps(envelope))
    tampered["manifest"]["display_name"] = "Tampered Agent"
    expect_code(
        "invalid_signature",
        lambda: registry.publish_manifest(b["org_id"], tampered, sign=False),
    )
    tampered = json.loads(json.dumps(envelope))
    tampered["manifest"]["display_name"] = "Tampered Agent"
    tampered["signature"]["jws"] = tampered["signature"]["jws"][:-4] + "AAAA"
    expect_code(
        "invalid_signature",
        lambda: registry.publish_manifest(b["org_id"], tampered, sign=False),
    )


def test_update_moves_pointer_and_keeps_old_digest(registry, clock, banks):
    a, b = banks
    first = publish(registry, clock, b, name="Dispute v1")
    clock.advance(10)
    second = publish(registry, clock, b, name="Dispute v2")
    assert first["digest"] != second["digest"]
    resolved = registry.resolve_agent(second["agent_ref"], viewer_org=a["org_id"])
    assert resolved["digest"] == second["digest"]
    assert registry.get_manifest(first["digest"])["manifest"]["display_name"] == "Dispute v1"
    result = registry.search_agents(query="dispute", viewer_org=a["org_id"])
    assert len(result["items"]) == 1
    assert result["items"][0]["digest"] == second["digest"]


def test_get_manifest_unknown(registry):
    expect_code("not_found", lambda: registry.get_manifest("sha256:" + "0" * 64))


def test_search_filters(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b, agent_id=AGENT, name="Dispute Resolution Agent",
            capabilities=("dispute.resolve",), protocols=("a2a", "mcp"), price=12)
    publish(registry, clock, b, agent_id=KYC, name="KYC Verification Agent",
            description="Verifies identity documents.",
            capabilities=("kyc.verify",), protocols=("mcp",), price=5)
    publish(registry, clock, b, agent_id=MODEL, name="Summary Model",
            description="Summarizes long text.",
            capabilities=("summarize.text",), protocols=("http",), price=None,
            service_type="model")

    assert len(registry.search_agents(viewer_org=a["org_id"])["items"]) == 3
    dispute = registry.search_agents(query="dispute", viewer_org=a["org_id"])
    assert [item["agent_id"] for item in dispute["items"]] == [AGENT]
    assert dispute["cacheScope"] == "public"
    kyc = registry.search_agents(capability="kyc.verify", viewer_org=a["org_id"])
    assert [item["agent_id"] for item in kyc["items"]] == [KYC]
    mcp = registry.search_agents(protocol="mcp", viewer_org=a["org_id"])
    assert {item["agent_id"] for item in mcp["items"]} == {AGENT, KYC}
    model = registry.search_agents(service_type="model", viewer_org=a["org_id"])
    assert [item["agent_id"] for item in model["items"]] == [MODEL]
    by_org = registry.search_agents(org_id=b["org_id"], viewer_org=a["org_id"])
    assert len(by_org["items"]) == 3
    cheap = registry.search_agents(max_price_uap=6, viewer_org=a["org_id"])
    assert {item["agent_id"] for item in cheap["items"]} == {KYC, MODEL}
    assert cheap["items"][0]["price"]["amount"] == 5
    assert registry.search_agents(query="nomatch", viewer_org=a["org_id"])["items"] == []
    expect_code(
        "invalid_request",
        lambda: registry.search_agents(protocol="ftp", viewer_org=a["org_id"]),
    )
    expect_code(
        "invalid_request",
        lambda: registry.search_agents(limit=500, viewer_org=a["org_id"]),
    )


def test_search_is_deterministic(registry, clock, banks):
    a, b = banks
    for index, agent_id in enumerate(EXTRA[:3]):
        publish(registry, clock, b, agent_id=agent_id, name=f"Agent {index}")
    first = [item["agent_id"] for item in registry.search_agents(viewer_org=a["org_id"])["items"]]
    second = [item["agent_id"] for item in registry.search_agents(viewer_org=a["org_id"])["items"]]
    assert first == second
    assert first == sorted(first, key=lambda value: (b["org_id"], value))


def test_search_pagination_and_cursor_expiry(registry, clock, banks):
    a, b = banks
    for agent_id in EXTRA:
        publish(registry, clock, b, agent_id=agent_id, name=f"Agent {agent_id[-4:]}")
    collected = []
    cursor = None
    while True:
        page = registry.search_agents(viewer_org=a["org_id"], limit=2, cursor=cursor)
        collected.extend(item["agent_id"] for item in page["items"])
        if not page["has_more"]:
            assert page["next_cursor"] is None
            break
        cursor = page["next_cursor"]
    assert sorted(collected) == sorted(EXTRA)
    assert len(collected) == len(set(collected)) == 5

    first = registry.search_agents(viewer_org=a["org_id"], limit=2)
    second = registry.search_agents(viewer_org=a["org_id"], limit=2, cursor=first["next_cursor"])
    publish(registry, clock, b, agent_id="agt_01JNEW0000000000000000B", name="New Agent")
    expect_code(
        "cursor_expired",
        lambda: registry.search_agents(
            viewer_org=a["org_id"], limit=2, cursor=second["next_cursor"]
        ),
    )


def test_search_visibility_public_private_peers(registry, clock, banks):
    a, b = banks
    public = publish(registry, clock, b, agent_id=AGENT, name="Public Agent")
    private = publish(registry, clock, b, agent_id=PRIVATE, name="Private Agent",
                      visibility="private")
    peered = publish(registry, clock, b, agent_id=PEERED, name="Peered Agent",
                     visibility="approved-peers")

    visible = {item["agent_id"] for item in registry.search_agents(viewer_org=a["org_id"])["items"]}
    assert visible == {AGENT}
    assert len(registry.search_agents(viewer_org=b["org_id"])["items"]) == 3
    assert registry.search_agents(viewer_org=b["org_id"])["cacheScope"] == "private"
    anonymous = {item["agent_id"] for item in registry.search_agents()["items"]}
    assert anonymous == {AGENT}

    expect_code("not_found", lambda: registry.resolve_agent(private["agent_ref"], viewer_org=a["org_id"]))
    assert registry.resolve_agent(private["agent_ref"], viewer_org=b["org_id"])["digest"] == private["digest"]
    expect_code("not_found", lambda: registry.get_manifest(private["digest"], viewer_org=a["org_id"]))
    assert registry.get_manifest(private["digest"], viewer_org=b["org_id"])["manifest"]["agent_id"] == PRIVATE
    expect_code("not_found", lambda: registry.resolve_agent(peered["agent_ref"], viewer_org=a["org_id"]))

    memo = request_memo(registry, a, b, agent_id=PEERED)
    registry.respond_to_memo(b["org_id"], memo["memo_id"], action="accept")
    visible = {item["agent_id"] for item in registry.search_agents(viewer_org=a["org_id"])["items"]}
    assert visible == {AGENT, PEERED}
    assert registry.resolve_agent(peered["agent_ref"], viewer_org=a["org_id"])["digest"] == peered["digest"]
    expect_code("not_found", lambda: registry.resolve_agent(private["agent_ref"], viewer_org=a["org_id"]))


def test_resolve_protocol_filter(registry, clock, banks):
    a, b = banks
    published = publish(registry, clock, b, protocols=("a2a", "mcp", "http"))
    resolved = registry.resolve_agent(published["agent_ref"], protocol="mcp", viewer_org=a["org_id"])
    assert [entry["type"] for entry in resolved["manifest"]["manifest"]["protocols"]] == ["mcp"]
    expect_code(
        "not_found",
        lambda: registry.resolve_agent(published["agent_ref"], protocol="ard", viewer_org=a["org_id"]),
    )
    expect_code(
        "invalid_request",
        lambda: registry.resolve_agent("not-a-urn", viewer_org=a["org_id"]),
    )


def test_resolve_expired_manifest_hidden(registry, clock, banks):
    a, b = banks
    published = publish(registry, clock, b, ttl=120)
    assert len(registry.search_agents(viewer_org=a["org_id"])["items"]) == 1
    clock.advance(121)
    assert registry.search_agents(viewer_org=a["org_id"])["items"] == []
    expect_code("stale_manifest", lambda: registry.resolve_agent(published["agent_ref"], viewer_org=a["org_id"]))
    expect_code("stale_manifest", lambda: registry.get_manifest(published["digest"]))


def test_withdraw_hides_agent_and_revokes_grants(registry, clock, banks):
    a, b = banks
    published = publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)

    withdrawn = registry.withdraw_agent(b["org_id"], AGENT)
    assert withdrawn["status"] == "withdrawn"
    expect_code("revoked", lambda: registry.resolve_agent(published["agent_ref"], viewer_org=a["org_id"]))
    assert registry.search_agents(viewer_org=a["org_id"])["items"] == []
    expect_code("revoked", lambda: registry.get_manifest(published["digest"]))
    check = registry.verify_grant(grant["grant"], viewer_org=b["org_id"])
    assert check["status"] == "revoked"
    assert check["reason"] == "grant_revoked"
    again = registry.withdraw_agent(b["org_id"], AGENT)
    assert again["status"] == "withdrawn"


# ---------------------------------------------------------------------------
# memos
# ---------------------------------------------------------------------------


def test_memo_happy_path(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = request_memo(registry, a, b)
    assert memo["state"] == "sent"
    assert memo["buyer"]["org_id"] == a["org_id"]
    assert memo["seller"]["org_id"] == b["org_id"]
    assert memo["price_ack"] == {"unit": "UAP", "amount": 12, "mode": "per_call"}
    assert memo["buyer_signature"]["alg"] == "EdDSA"
    buyer_key = next(
        key
        for key in registry.jwks()["keys"]
        if key["kid"] == memo["buyer_signature"]["kid"]
    )
    signed_terms = {
        key: value
        for key, value in memo.items()
        if key not in ("state", "buyer_signature", "seller_signature")
    }
    assert json.loads(
        crypto.verify_jws(
            memo["buyer_signature"]["jws"], buyer_key, expected_typ="afdns-memo+jws"
        )
    ) == signed_terms
    assert registry.get_memo(b["org_id"], memo["memo_id"])["memo_id"] == memo["memo_id"]
    accepted = registry.respond_to_memo(b["org_id"], memo["memo_id"], action="accept")
    assert accepted["state"] == "accepted"
    assert accepted["approved_ttl_seconds"] == 3600
    assert accepted["seller_signature"]["kid"]
    assert registry.get_memo(a["org_id"], memo["memo_id"])["state"] == "accepted"


def test_memo_wrong_party_forbidden(registry, clock, banks):
    a, b = banks
    c = registry.admit_org("Bank C", token="token-bank-c")
    publish(registry, clock, b)
    memo = request_memo(registry, a, b)
    expect_code("forbidden", lambda: registry.get_memo(c["org_id"], memo["memo_id"]))
    expect_code(
        "forbidden",
        lambda: registry.respond_to_memo(c["org_id"], memo["memo_id"], action="accept"),
    )
    expect_code(
        "forbidden", lambda: registry.cancel_memo(c["org_id"], memo["memo_id"])
    )
    expect_code("not_found", lambda: registry.get_memo(a["org_id"], "memo_01JNOPE0000000000000000"))


def test_memo_counter_must_narrow(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = request_memo(registry, a, b)
    expect_code(
        "counter_invalid",
        lambda: registry.respond_to_memo(
            b["org_id"], memo["memo_id"], action="counter",
            counter={"scopes": ["dispute:read", "admin:all"]},
        ),
    )
    expect_code(
        "counter_invalid",
        lambda: registry.respond_to_memo(
            b["org_id"], memo["memo_id"], action="counter",
            counter={"approved_ttl_seconds": 7200},
        ),
    )
    expect_code(
        "counter_invalid",
        lambda: registry.respond_to_memo(
            b["org_id"], memo["memo_id"], action="counter",
            counter={"max_calls": 101},
        ),
    )
    expect_code(
        "counter_invalid",
        lambda: registry.respond_to_memo(
            b["org_id"], memo["memo_id"], action="counter",
            counter={"price_ack": {"unit": "UAP", "amount": 13, "mode": "per_call"}},
        ),
    )


def test_memo_counter_and_buyer_accept(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = request_memo(registry, a, b)
    countered = registry.respond_to_memo(
        b["org_id"],
        memo["memo_id"],
        action="counter",
        counter={
            "scopes": ["dispute:read"],
            "approved_ttl_seconds": 1800,
            "max_calls": 50,
            "price_ack": {"unit": "UAP", "amount": 10, "mode": "per_call"},
            "reason": "narrowed for a first connection",
        },
    )
    assert countered["state"] == "countered"
    assert countered["counter"]["max_calls"] == 50
    accepted = registry.respond_to_memo(a["org_id"], memo["memo_id"], action="accept")
    assert accepted["state"] == "accepted"
    assert accepted["scopes"] == ["dispute:read"]
    assert accepted["max_calls"] == 50
    assert accepted["approved_ttl_seconds"] == 1800
    assert accepted["price_ack"]["amount"] == 10
    grant = issue(registry, a, accepted, ttl=900)
    assert grant["claims"]["scope"] == ["dispute:read"]
    assert grant["claims"]["budget"]["max"] == 50
    assert grant["claims"]["exp"] - grant["claims"]["iat"] == 900


def test_memo_buyer_cannot_counter(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = request_memo(registry, a, b)
    registry.respond_to_memo(
        b["org_id"], memo["memo_id"], action="counter", counter={"max_calls": 10}
    )
    expect_code(
        "memo_state_invalid",
        lambda: registry.respond_to_memo(
            a["org_id"], memo["memo_id"], action="counter", counter={"max_calls": 5}
        ),
    )


def test_memo_expiry_blocks_grant(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    clock.advance(24 * 3600 + 1)
    expect_code(
        "memo_expired",
        lambda: registry.issue_grant(a["org_id"], memo_id=memo["memo_id"], cnf=CNF),
    )
    assert registry.get_memo(a["org_id"], memo["memo_id"])["state"] == "expired"
    expect_code(
        "memo_expired",
        lambda: registry.respond_to_memo(b["org_id"], memo["memo_id"], action="accept"),
    )
    expect_code(
        "memo_expired",
        lambda: registry.cancel_memo(a["org_id"], memo["memo_id"]),
    )


def test_expire_memos_counts(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    first = request_memo(registry, a, b)
    second = request_memo(registry, a, b)
    clock.advance(24 * 3600 + 1)
    assert registry.expire_memos() == 2
    assert registry.get_memo(a["org_id"], first["memo_id"])["state"] == "expired"
    assert registry.get_memo(b["org_id"], second["memo_id"])["state"] == "expired"
    assert registry.expire_memos() == 0


def test_memo_idempotency(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    first = request_memo(registry, a, b, idempotency_key="memo-key-1")
    second = request_memo(registry, a, b, idempotency_key="memo-key-1")
    assert first["memo_id"] == second["memo_id"]
    expect_code(
        "idempotency_conflict",
        lambda: request_memo(registry, a, b, max_calls=5, idempotency_key="memo-key-1"),
    )


def test_memo_cancel_and_immutable_terms(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    cancelled = registry.cancel_memo(a["org_id"], memo["memo_id"], reason_code="buyer_revoked")
    assert cancelled["state"] == "revoked"
    expect_code(
        "memo_state_invalid",
        lambda: registry.respond_to_memo(b["org_id"], memo["memo_id"], action="accept"),
    )
    expect_code(
        "memo_state_invalid",
        lambda: registry.cancel_memo(b["org_id"], memo["memo_id"]),
    )


def test_seller_accept_ttl_cannot_exceed_request(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = request_memo(registry, a, b, requested_ttl_seconds=600)
    expect_code(
        "invalid_request",
        lambda: registry.respond_to_memo(
            b["org_id"], memo["memo_id"], action="accept", approved_ttl_seconds=601
        ),
    )
    accepted = registry.respond_to_memo(
        b["org_id"], memo["memo_id"], action="accept", approved_ttl_seconds=300
    )
    assert accepted["approved_ttl_seconds"] == 300


def test_list_memos_role_state_and_pagination(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memos = [request_memo(registry, a, b) for _ in range(3)]
    registry.respond_to_memo(b["org_id"], memos[0]["memo_id"], action="accept")
    buyer_list = registry.list_memos(a["org_id"], role="buyer")
    assert len(buyer_list["items"]) == 3
    assert len(registry.list_memos(b["org_id"], role="seller")["items"]) == 3
    accepted = registry.list_memos(a["org_id"], role="buyer", state="accepted")
    assert [memo["memo_id"] for memo in accepted["items"]] == [memos[0]["memo_id"]]
    page = registry.list_memos(a["org_id"], limit=2)
    assert page["has_more"] is True
    rest = registry.list_memos(a["org_id"], limit=2, cursor=page["next_cursor"])
    assert rest["has_more"] is False


# ---------------------------------------------------------------------------
# grants
# ---------------------------------------------------------------------------


def test_issue_grant_requires_acceptance(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = request_memo(registry, a, b)
    expect_code(
        "memo_not_accepted",
        lambda: registry.issue_grant(a["org_id"], memo_id=memo["memo_id"], cnf=CNF),
    )
    registry.respond_to_memo(b["org_id"], memo["memo_id"], action="deny")
    expect_code(
        "memo_not_accepted",
        lambda: registry.issue_grant(a["org_id"], memo_id=memo["memo_id"], cnf=CNF),
    )


def test_grant_issue_and_verify(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    result = issue(registry, a, memo)
    claims = result["claims"]
    assert result["grant_id"] == claims["grant_id"]
    assert claims["iss"] == ROOT
    assert claims["sub"] == a["org_id"]
    assert claims["aud"] == b["org_id"]
    assert claims["agent_id"] == AGENT
    assert claims["memo_id"] == memo["memo_id"]
    assert claims["scope"] == memo["scopes"]
    assert claims["budget"] == {"unit": "calls", "max": 100}
    assert claims["exp"] - claims["iat"] == 3600
    assert claims["cnf"] == CNF
    assert claims["price_version"] == "uap:12:per_call"
    assert result["expires_at"] == timeutil.rfc3339(timeutil.from_unix(claims["exp"]))

    header = json.loads(
        base64.urlsafe_b64decode(result["grant"].split(".")[0] + "==")
    )
    assert header["alg"] == "EdDSA" and header["typ"] == "afdns-grant+jwt"
    root_jwk = next(
        key for key in registry.jwks()["keys"] if key["kid"] == header["kid"]
    )
    payload = crypto.verify_jws(
        result["grant"], root_jwk, expected_typ="afdns-grant+jwt"
    )
    assert json.loads(payload)["grant_id"] == result["grant_id"]

    checked = registry.verify_grant(
        result["grant"], expected_audience=b["org_id"], expected_agent_id=AGENT
    )
    assert checked["status"] == "active"
    assert checked["claims"] == claims
    assert checked["revocation_version"] == 0
    assert registry.get_memo(a["org_id"], memo["memo_id"])["state"] == "grant_issued"


def test_grant_wrong_audience_and_agent(registry, clock, banks):
    a, b = banks
    c = registry.admit_org("Bank C", token="token-bank-c")
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)
    expect_code(
        "grant_audience_mismatch",
        lambda: registry.verify_grant(grant["grant"], expected_audience=a["org_id"]),
    )
    expect_code(
        "grant_audience_mismatch",
        lambda: registry.verify_grant(grant["grant"], expected_agent_id=KYC),
    )
    expect_code(
        "grant_audience_mismatch",
        lambda: registry.verify_grant(grant["grant"], viewer_org=c["org_id"]),
    )


def test_grant_expired_status(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo, ttl=60)
    clock.advance(60 + 61)
    checked = registry.verify_grant(grant["grant"], viewer_org=b["org_id"])
    assert checked["status"] == "expired"
    assert checked["reason"] == "grant_expired"
    introspected = registry.introspect_grant(b["org_id"], grant["grant"])
    assert introspected["status"] == "expired"


def test_grant_replay_with_consume(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)
    assert registry.verify_grant(grant["grant"], viewer_org=b["org_id"])["status"] == "active"
    assert registry.verify_grant(
        grant["grant"], viewer_org=b["org_id"], consume=True
    )["status"] == "active"
    assert registry.get_memo(a["org_id"], memo["memo_id"])["state"] == "active"
    expect_code(
        "grant_replayed",
        lambda: registry.verify_grant(
            grant["grant"], viewer_org=b["org_id"], consume=True
        ),
    )


def test_grant_revoke_and_idempotent(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)
    revoked = registry.revoke_grant(b["org_id"], grant["grant_id"], reason_code="seller_revoked")
    assert revoked["status"] == "revoked"
    checked = registry.verify_grant(grant["grant"], viewer_org=b["org_id"])
    assert checked["status"] == "revoked"
    assert checked["reason"] == "grant_revoked"
    again = registry.revoke_grant(a["org_id"], grant["grant_id"])
    assert again["status"] == "already_revoked"
    introspected = registry.introspect_grant(b["org_id"], grant["grant"])
    assert introspected["status"] == "revoked"
    expect_code(
        "forbidden", lambda: registry.introspect_grant(a["org_id"], grant["grant"])
    )


def test_grant_only_buyer_and_cnf_required(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    expect_code(
        "forbidden",
        lambda: registry.issue_grant(b["org_id"], memo_id=memo["memo_id"], cnf=CNF),
    )
    expect_code(
        "grant_proof_invalid",
        lambda: registry.issue_grant(a["org_id"], memo_id=memo["memo_id"], cnf={}),
    )
    expect_code(
        "grant_proof_invalid",
        lambda: registry.issue_grant(
            a["org_id"], memo_id=memo["memo_id"], cnf={"jkt": "a", "x5t#S256": "b"}
        ),
    )


def test_grant_ttl_caps(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo, ttl=700)
    assert grant["claims"]["exp"] - grant["claims"]["iat"] == 700

    over = accepted_memo(registry, a, b)
    expect_code(
        "ttl_exceeds_approval",
        lambda: registry.issue_grant(
            a["org_id"], memo_id=over["memo_id"], cnf=CNF, requested_ttl_seconds=86401
        ),
    )

    low = request_memo(registry, a, b, requested_ttl_seconds=600)
    registry.respond_to_memo(
        b["org_id"], low["memo_id"], action="accept", approved_ttl_seconds=300
    )
    low = registry.get_memo(a["org_id"], low["memo_id"])
    expect_code(
        "ttl_exceeds_approval",
        lambda: registry.issue_grant(
            a["org_id"], memo_id=low["memo_id"], cnf=CNF, requested_ttl_seconds=301
        ),
    )
    low_grant = issue(registry, a, low, ttl=300)
    assert low_grant["claims"]["exp"] - low_grant["claims"]["iat"] == 300


def test_grant_dpop_and_mtls_proofs(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    private_pem, public_jwk = crypto.generate_key()
    jkt = crypto.dpop_thumbprint(public_jwk)
    grant = issue(registry, a, memo, cnf={"jkt": jkt})
    proof = crypto.sign_dpop(
        private_pem,
        public_jwk,
        htm="POST",
        htu="https://seller.test/mcp",
        iat=timeutil.unix_seconds(clock()),
    )
    assert registry.verify_grant(
        grant["grant"],
        viewer_org=b["org_id"],
        dpop_proof=proof,
        dpop_htm="POST",
        dpop_htu="https://seller.test/mcp",
    )["status"] == "active"
    assert registry.verify_grant(
        grant["grant"], viewer_org=b["org_id"], dpop_proof=proof
    )["status"] == "active"
    expect_code(
        "grant_proof_invalid",
        lambda: registry.verify_grant(
            grant["grant"],
            viewer_org=b["org_id"],
            dpop_proof=proof,
            dpop_htm="GET",
            dpop_htu="https://seller.test/mcp",
        ),
    )

    other_pem, other_jwk = crypto.generate_key()
    wrong = crypto.sign_dpop(
        other_pem,
        other_jwk,
        htm="POST",
        htu="https://seller.test/mcp",
        iat=timeutil.unix_seconds(clock()),
    )
    expect_code(
        "grant_proof_invalid",
        lambda: registry.verify_grant(
            grant["grant"],
            viewer_org=b["org_id"],
            dpop_proof=wrong,
            dpop_htm="POST",
            dpop_htu="https://seller.test/mcp",
        ),
    )

    mtls_memo = accepted_memo(registry, a, b)
    thumbprint = "B" * 64
    mtls_grant = issue(registry, a, mtls_memo, cnf={"x5t#S256": thumbprint})
    assert registry.verify_grant(
        mtls_grant["grant"], viewer_org=b["org_id"], mtls_thumbprint=thumbprint
    )["status"] == "active"
    expect_code(
        "grant_proof_invalid",
        lambda: registry.verify_grant(
            mtls_grant["grant"], viewer_org=b["org_id"], mtls_thumbprint="C" * 64
        ),
    )


def test_grant_idempotency(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    first = registry.issue_grant(
        a["org_id"], memo_id=memo["memo_id"], cnf=CNF, idempotency_key="grant-key-1"
    )
    second = registry.issue_grant(
        a["org_id"], memo_id=memo["memo_id"], cnf=CNF, idempotency_key="grant-key-1"
    )
    assert first == second
    expect_code(
        "idempotency_conflict",
        lambda: registry.issue_grant(
            a["org_id"],
            memo_id=memo["memo_id"],
            cnf={"jkt": "D" * 43},
            idempotency_key="grant-key-1",
        ),
    )


# ---------------------------------------------------------------------------
# revocation and delisting
# ---------------------------------------------------------------------------


def test_revocation_list_signature_version_and_ttl(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)

    initial = registry.revocation_list()
    assert initial["version"] == 0
    assert initial["entries"] == []
    assert initial["schema_version"] == "0.1.0"
    issued = timeutil.parse_rfc3339(initial["issued_at"])
    expires = timeutil.parse_rfc3339(initial["expires_at"])
    assert (expires - issued).total_seconds() == 30
    root_jwk = next(
        key for key in registry.jwks()["keys"] if key["kid"] == initial["signature"]["kid"]
    )
    unsigned = {key: value for key, value in initial.items() if key != "signature"}
    assert crypto.verify_jws(
        initial["signature"]["jws"], root_jwk, expected_typ="afdns-revocation+jws"
    ) == canonical.canonical_bytes(unsigned)

    registry.revoke_grant(b["org_id"], grant["grant_id"], reason_code="seller_revoked")
    current = registry.revocation_list()
    assert current["version"] == 1
    assert len(current["entries"]) == 1
    assert current["entries"][0]["type"] == "grant"
    assert current["entries"][0]["grant_id"] == grant["grant_id"]
    assert current["entries"][0]["reason_code"] == "seller_revoked"
    delta = registry.revocation_list(since=1)
    assert delta["version"] == 1
    assert delta["entries"] == []


def test_delisting_revokes_grants_hides_agents_and_keeps_audit(registry, clock, banks):
    a, b = banks
    published = publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)

    record = registry.delist_org(b["org_id"])
    assert record["status"] == "delisted"
    expect_code("forbidden", lambda: registry.publish_manifest(
        b["org_id"], make_manifest(clock, b["org_id"], KYC)
    ))
    expect_code("revoked", lambda: registry.resolve_agent(published["agent_ref"], viewer_org=a["org_id"]))
    assert registry.search_agents(viewer_org=a["org_id"])["items"] == []
    checked = registry.verify_grant(grant["grant"], viewer_org=b["org_id"])
    assert checked["status"] == "revoked"
    expect_code("unauthenticated", lambda: registry.resolve_token("token-bank-b"))
    b_kids = {key["kid"] for key in registry.get_org(b["org_id"])["keys"]}
    assert b_kids.isdisjoint({key["kid"] for key in registry.jwks()["keys"]})

    listing = registry.revocation_list()
    types = [entry["type"] for entry in listing["entries"]]
    assert {"org", "key", "agent", "grant"} <= set(types)
    assert registry.delist_org(b["org_id"])["status"] == "delisted"

    audit = registry.audit_events(b["org_id"], limit=100)
    assert any(event["type"] == "org.delisted" for event in audit["items"])
    assert any(event["type"] == "manifest.published" for event in audit["items"])


# ---------------------------------------------------------------------------
# connection reports and audit
# ---------------------------------------------------------------------------


def test_report_connection_and_audit(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)
    digest = "sha256:" + "f" * 64

    report = registry.report_connection(
        a["org_id"],
        memo_id=memo["memo_id"],
        grant_id=grant["grant_id"],
        outcome="completed",
        receipt_digest=digest,
    )
    assert report["event_id"].startswith("evt_")
    assert registry.get_memo(a["org_id"], memo["memo_id"])["state"] == "completed"
    events = registry.audit_events(
        a["org_id"], event_type="connection.reported", limit=10
    )["items"]
    assert len(events) == 1
    assert events[0]["decision"] == "completed"
    assert events[0]["receipt_digest"] == digest
    expect_code(
        "memo_state_invalid",
        lambda: registry.report_connection(
            a["org_id"],
            memo_id=memo["memo_id"],
            grant_id=grant["grant_id"],
            outcome="completed",
        ),
    )


def test_report_connection_idempotency(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)
    first = registry.report_connection(
        a["org_id"],
        memo_id=memo["memo_id"],
        grant_id=grant["grant_id"],
        outcome="failed",
        error_code="seller_unavailable",
        idempotency_key="report-1",
    )
    second = registry.report_connection(
        a["org_id"],
        memo_id=memo["memo_id"],
        grant_id=grant["grant_id"],
        outcome="failed",
        error_code="seller_unavailable",
        idempotency_key="report-1",
    )
    assert first == second
    expect_code(
        "idempotency_conflict",
        lambda: registry.report_connection(
            a["org_id"],
            memo_id=memo["memo_id"],
            grant_id=grant["grant_id"],
            outcome="completed",
            idempotency_key="report-1",
        ),
    )


def test_audit_filters_and_pagination(registry, clock, banks):
    a, b = banks
    publish(registry, clock, b)
    memo = accepted_memo(registry, a, b)
    grant = issue(registry, a, memo)

    created = registry.audit_events(a["org_id"], event_type="memo.created")["items"]
    assert len(created) == 1
    assert created[0]["memo_id"] == memo["memo_id"]

    by_memo = registry.audit_events(a["org_id"], memo_id=memo["memo_id"], limit=100)["items"]
    assert {event["type"] for event in by_memo} >= {"memo.created", "memo.accepted"}
    by_grant = registry.audit_events(a["org_id"], grant_id=grant["grant_id"], limit=100)["items"]
    assert by_grant[0]["grant_id"] == grant["grant_id"]

    first_page = registry.audit_events(a["org_id"], limit=2)
    assert first_page["has_more"] is True
    second_page = registry.audit_events(a["org_id"], limit=2, cursor=first_page["next_cursor"])
    seen = [event["event_id"] for event in first_page["items"] + second_page["items"]]
    assert len(seen) == len(set(seen))

    since_future = timeutil.rfc3339(clock() + timedelta(hours=1))
    assert registry.audit_events(a["org_id"], since=since_future)["items"] == []
    assert registry.audit_events(b["org_id"], org_id=b["org_id"])["items"]

    # A seller's own manifest events are not visible to the buyer.
    buyer_manifest_events = registry.audit_events(a["org_id"], event_type="manifest.published")
    assert buyer_manifest_events["items"] == []
    with pytest.raises(AfdnsError):
        registry.audit_events("org_01JUNKNOWN000000000000", limit=10)
