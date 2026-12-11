"""HTTP API tests using FastAPI TestClient and a temporary SQLite registry."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from afdns import ids, timeutil
from afdns.http_api import create_app
from afdns.registry import Registry

ISSUER = "https://afdns.test"
JKT = "test-thumbprint-0123456789abcdef"


def _manifest(org_id: str, agent_id: str, *, display_name: str, capability: str) -> dict[str, Any]:
    now = timeutil.now()
    return {
        "schema_version": "0.1.0",
        "org_id": org_id,
        "agent_id": agent_id,
        "display_name": display_name,
        "description": f"Test agent for {capability}.",
        "service_type": "agent",
        "execution": "seller-hosted",
        "capabilities": [{"id": capability, "name": capability.title()}],
        "protocols": [
            {
                "type": "a2a",
                "auth": "oauth2",
                "card": "https://bank-b.example/.well-known/agent-card.json",
            },
            {
                "type": "mcp",
                "auth": "oauth2",
                "endpoint": "https://bank-b.example/mcp",
            },
        ],
        "price": {"unit": "UAP", "amount": 12, "mode": "per_call"},
        "issued_at": timeutil.rfc3339(now),
        "expires_at": timeutil.rfc3339(now + timedelta(days=30)),
        "visibility": "public",
    }


@pytest.fixture()
def world(tmp_path) -> SimpleNamespace:
    registry = Registry(str(tmp_path / "afdns.db"), issuer=ISSUER)
    registry.create_root_key()
    bank_a = registry.admit_org("Bank A", dns_name="bank-a.example")
    bank_b = registry.admit_org("Bank B", dns_name="bank-b.example")

    agent_id = ids.new_id("agt")
    published = registry.publish_manifest(
        bank_b["org_id"],
        _manifest(
            bank_b["org_id"],
            agent_id,
            display_name="Dispute Resolution Agent",
            capability="dispute.resolve",
        ),
    )
    agent = {
        "org_id": bank_b["org_id"],
        "agent_id": agent_id,
        "agent_ref": published["agent_ref"],
        "digest": published["digest"],
    }

    app = create_app(registry)
    with TestClient(app) as client:
        yield SimpleNamespace(
            registry=registry,
            client=client,
            bank_a=bank_a,
            bank_b=bank_b,
            agent=agent,
            buyer_headers={"Authorization": f"Bearer {bank_a['token']}"},
            seller_headers={"Authorization": f"Bearer {bank_b['token']}"},
        )
    registry.close()


def _memo_body(world: SimpleNamespace, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "seller_org_id": world.agent["org_id"],
        "seller_agent_id": world.agent["agent_id"],
        "purpose": "resolve a disputed card transaction",
        "scopes": ["dispute.resolve"],
        "data_classes": ["transaction_id"],
        "requested_ttl_seconds": 3600,
        "max_calls": 100,
        "price_ack": {"unit": "UAP", "amount": 12, "mode": "per_call"},
        "approval": "human",
    }
    body.update(overrides)
    return body


def _create_memo(world: SimpleNamespace, **overrides: Any) -> dict[str, Any]:
    response = world.client.post(
        "/v1/memos", json=_memo_body(world, **overrides), headers=world.buyer_headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def _accept(world: SimpleNamespace, memo_id: str) -> dict[str, Any]:
    response = world.client.post(
        f"/v1/memos/{memo_id}/respond",
        json={"action": "accept", "approved_ttl_seconds": 3600},
        headers=world.seller_headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _issue_grant(world: SimpleNamespace, memo_id: str) -> dict[str, Any]:
    response = world.client.post(
        "/v1/grants",
        json={"memo_id": memo_id, "cnf": {"jkt": JKT}},
        headers=world.buyer_headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _assert_problem(response: Any, *, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    problem = response.json()
    assert problem["status"] == status
    assert problem["code"] == code
    assert problem["type"].startswith("https://")
    assert problem["title"]
    assert isinstance(problem["retryable"], bool)
    assert problem["request_id"]
    assert response.headers["x-request-id"] == problem["request_id"]
    return problem


# -- health, keys, auth ---------------------------------------------------


def test_healthz_is_public(world: SimpleNamespace) -> None:
    response = world.client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.headers["x-request-id"].startswith("req_")


def test_jwks_is_public_and_lists_root_and_org_keys(world: SimpleNamespace) -> None:
    response = world.client.get("/.well-known/afdns/jwks.json")
    assert response.status_code == 200
    assert "max-age=300" in response.headers["cache-control"]
    keys = response.json()["keys"]
    assert len(keys) >= 3
    assert all(key["kty"] == "OKP" and key["kid"] for key in keys)


def test_search_requires_bearer_token(world: SimpleNamespace) -> None:
    response = world.client.get("/v1/agents", params={"query": "dispute"})
    problem = _assert_problem(response, status=401, code="unauthenticated")
    assert world.bank_a["token"] not in problem["detail"]


def test_invalid_token_is_unauthenticated(world: SimpleNamespace) -> None:
    response = world.client.get(
        "/v1/agents",
        params={"query": "dispute"},
        headers={"Authorization": "Bearer not-a-real-token"},
    )
    _assert_problem(response, status=401, code="unauthenticated")


# -- discovery ------------------------------------------------------------


def test_search_agents_returns_agent_summary(world: SimpleNamespace) -> None:
    response = world.client.get(
        "/v1/agents", params={"query": "dispute"}, headers=world.buyer_headers
    )
    assert response.status_code == 200, response.text
    assert response.headers["etag"].startswith('"')
    assert "max-age=30" in response.headers["cache-control"]
    payload = response.json()
    assert payload["has_more"] is False
    assert payload["next_cursor"] is None
    assert payload["index_version"].startswith("idx_")
    (item,) = payload["items"]
    for key in (
        "agent_ref",
        "org_id",
        "agent_id",
        "display_name",
        "service_type",
        "protocols",
        "digest",
        "ttl_ms",
    ):
        assert key in item
    assert item["digest"] == world.agent["digest"]
    assert item["protocols"] == ["a2a", "mcp"]
    assert item["price"] == {"unit": "UAP", "amount": 12, "mode": "per_call"}


def test_search_filters(world: SimpleNamespace) -> None:
    def search(**params: Any) -> dict[str, Any]:
        response = world.client.get(
            "/v1/agents", params=params, headers=world.buyer_headers
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert len(search()["items"]) == 1

    assert len(search(query="dispute", capability="dispute.resolve")["items"]) == 1
    assert search(capability="kyc.verify")["items"] == []
    assert len(search(protocol="mcp")["items"]) == 1
    assert search(protocol="http")["items"] == []
    assert len(search(service_type="agent")["items"]) == 1
    assert search(service_type="model")["items"] == []
    assert search(max_price_uap=5)["items"] == []
    assert len(search(max_price_uap=12)["items"]) == 1

    bad = world.client.get(
        "/v1/agents", params={"protocol": "smtp"}, headers=world.buyer_headers
    )
    _assert_problem(bad, status=400, code="invalid_request")

    bad_limit = world.client.get(
        "/v1/agents", params={"limit": 0}, headers=world.buyer_headers
    )
    _assert_problem(bad_limit, status=400, code="invalid_request")


def test_resolve_agent_returns_signed_envelope(world: SimpleNamespace) -> None:
    response = world.client.get(
        f"/v1/agents/{world.agent['org_id']}/{world.agent['agent_id']}",
        headers=world.buyer_headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["agent_ref"] == world.agent["agent_ref"]
    assert payload["digest"] == world.agent["digest"]
    assert payload["revocation_status"] == "active"
    assert payload["pointer_ttl_ms"] >= 0
    assert set(payload["manifest"]) == {"manifest", "signature"}
    assert payload["manifest"]["manifest"]["display_name"] == "Dispute Resolution Agent"

    mcp_only = world.client.get(
        f"/v1/agents/{world.agent['org_id']}/{world.agent['agent_id']}",
        params={"protocol": "mcp"},
        headers=world.buyer_headers,
    )
    assert mcp_only.status_code == 200
    assert [p["type"] for p in mcp_only.json()["manifest"]["manifest"]["protocols"]] == [
        "mcp"
    ]

    missing_protocol = world.client.get(
        f"/v1/agents/{world.agent['org_id']}/{world.agent['agent_id']}",
        params={"protocol": "http"},
        headers=world.buyer_headers,
    )
    _assert_problem(missing_protocol, status=404, code="not_found")


def test_get_manifest_by_digest(world: SimpleNamespace) -> None:
    response = world.client.get(
        f"/v1/manifests/{world.agent['digest']}", headers=world.buyer_headers
    )
    assert response.status_code == 200, response.text
    assert response.headers["etag"] == f'"{world.agent["digest"]}"'
    assert "immutable" in response.headers["cache-control"]
    envelope = response.json()
    assert envelope["manifest"]["agent_id"] == world.agent["agent_id"]
    assert envelope["signature"]["alg"] == "EdDSA"

    missing = world.client.get(
        f"/v1/manifests/sha256:{'0' * 64}", headers=world.buyer_headers
    )
    _assert_problem(missing, status=404, code="not_found")

    malformed = world.client.get("/v1/manifests/not-a-digest", headers=world.buyer_headers)
    _assert_problem(malformed, status=400, code="invalid_request")


# -- memos ----------------------------------------------------------------


def test_memo_create_get_and_list(world: SimpleNamespace) -> None:
    memo = _create_memo(world)
    assert memo["state"] == "sent"
    assert memo["buyer"]["org_id"] == world.bank_a["org_id"]
    assert memo["seller"] == {
        "org_id": world.agent["org_id"],
        "agent_id": world.agent["agent_id"],
    }
    assert memo["buyer_signature"]["alg"] == "EdDSA"

    response = world.client.get(
        f"/v1/memos/{memo['memo_id']}", headers=world.buyer_headers
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["memo_id"] == memo["memo_id"]

    seller_view = world.client.get(
        f"/v1/memos/{memo['memo_id']}", headers=world.seller_headers
    )
    assert seller_view.status_code == 200

    listing = world.client.get(
        "/v1/memos", params={"role": "buyer"}, headers=world.buyer_headers
    )
    assert listing.status_code == 200
    assert [item["memo_id"] for item in listing.json()["items"]] == [memo["memo_id"]]


def test_memo_accept_then_grant_and_introspect(world: SimpleNamespace) -> None:
    memo = _create_memo(world)
    accepted = _accept(world, memo["memo_id"])
    assert accepted["state"] == "accepted"
    assert accepted["approved_ttl_seconds"] == 3600
    assert accepted["seller_signature"]["alg"] == "EdDSA"

    issued = _issue_grant(world, memo["memo_id"])
    assert issued["grant_id"].startswith("grt_")
    assert issued["claims"]["sub"] == world.bank_a["org_id"]
    assert issued["claims"]["aud"] == world.agent["org_id"]
    assert issued["claims"]["agent_id"] == world.agent["agent_id"]
    assert issued["claims"]["memo_id"] == memo["memo_id"]
    assert issued["claims"]["cnf"] == {"jkt": JKT}
    assert issued["expires_at"]

    verified = world.registry.verify_grant(
        issued["grant"],
        expected_audience=world.agent["org_id"],
        expected_agent_id=world.agent["agent_id"],
        viewer_org=world.agent["org_id"],
    )
    assert verified["status"] == "active"

    introspection = world.client.post(
        "/v1/grants/introspect",
        json={"grant": issued["grant"]},
        headers=world.seller_headers,
    )
    assert introspection.status_code == 200
    assert introspection.json()["status"] == "active"
    assert introspection.json()["claims"]["grant_id"] == issued["grant_id"]


def test_memo_rejects_non_party(world: SimpleNamespace) -> None:
    memo = _create_memo(world)
    outsider = world.registry.admit_org("Bank C", dns_name="bank-c.example")
    response = world.client.get(
        f"/v1/memos/{memo['memo_id']}",
        headers={"Authorization": f"Bearer {outsider['token']}"},
    )
    _assert_problem(response, status=403, code="forbidden")


def test_cancel_memo(world: SimpleNamespace) -> None:
    memo = _create_memo(world)
    response = world.client.post(
        f"/v1/memos/{memo['memo_id']}/cancel",
        json={"reason_code": "buyer_revoked"},
        headers=world.buyer_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"memo_id": memo["memo_id"], "state": "revoked"}

    stored = world.client.get(
        f"/v1/memos/{memo['memo_id']}", headers=world.seller_headers
    )
    assert stored.json()["state"] == "revoked"

    grant = world.client.post(
        "/v1/grants",
        json={"memo_id": memo["memo_id"], "cnf": {"jkt": JKT}},
        headers=world.buyer_headers,
    )
    _assert_problem(grant, status=409, code="memo_not_accepted")


def test_grant_requires_accepted_memo(world: SimpleNamespace) -> None:
    memo = _create_memo(world)
    response = world.client.post(
        "/v1/grants",
        json={"memo_id": memo["memo_id"], "cnf": {"jkt": JKT}},
        headers=world.buyer_headers,
    )
    _assert_problem(response, status=409, code="memo_not_accepted")


def test_memo_idempotency(world: SimpleNamespace) -> None:
    headers = {**world.buyer_headers, "Idempotency-Key": "memo-key-1"}
    first = world.client.post("/v1/memos", json=_memo_body(world), headers=headers)
    second = world.client.post("/v1/memos", json=_memo_body(world), headers=headers)
    assert first.status_code == second.status_code == 201
    assert first.json()["memo_id"] == second.json()["memo_id"]

    conflict = world.client.post(
        "/v1/memos",
        json=_memo_body(world, purpose="a different purpose"),
        headers=headers,
    )
    _assert_problem(conflict, status=409, code="idempotency_conflict")


def test_memo_validation_errors(world: SimpleNamespace) -> None:
    response = world.client.post(
        "/v1/memos", json={"purpose": "missing fields"}, headers=world.buyer_headers
    )
    problem = _assert_problem(response, status=400, code="invalid_request")
    assert "seller_org_id" in problem["details"]["missing"]

    malformed = world.client.post(
        "/v1/memos",
        content=b"{not json",
        headers={**world.buyer_headers, "Content-Type": "application/json"},
    )
    _assert_problem(malformed, status=400, code="invalid_request")


# -- grants, reports, revocation -----------------------------------------


def test_revoke_grant_is_idempotent(world: SimpleNamespace) -> None:
    memo = _create_memo(world)
    _accept(world, memo["memo_id"])
    issued = _issue_grant(world, memo["memo_id"])

    first = world.client.post(
        f"/v1/grants/{issued['grant_id']}/revoke",
        json={"reason_code": "buyer_revoked"},
        headers=world.buyer_headers,
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "revoked"

    second = world.client.post(
        f"/v1/grants/{issued['grant_id']}/revoke", headers=world.buyer_headers
    )
    assert second.status_code == 200
    assert second.json()["status"] == "already_revoked"

    introspection = world.client.post(
        "/v1/grants/introspect",
        json={"grant": issued["grant"]},
        headers=world.seller_headers,
    )
    assert introspection.json()["status"] == "revoked"


def test_revocation_list(world: SimpleNamespace) -> None:
    memo = _create_memo(world)
    _accept(world, memo["memo_id"])
    issued = _issue_grant(world, memo["memo_id"])
    world.client.post(
        f"/v1/grants/{issued['grant_id']}/revoke", headers=world.buyer_headers
    )

    response = world.client.get(
        "/v1/revocations", params={"since": 0}, headers=world.buyer_headers
    )
    assert response.status_code == 200
    assert "max-age=30" in response.headers["cache-control"]
    assert response.headers["etag"]
    payload = response.json()
    assert payload["schema_version"] == "0.1.0"
    assert payload["version"] >= 1
    assert payload["signature"]["alg"] == "EdDSA"
    entry = next(e for e in payload["entries"] if e["type"] == "grant")
    assert entry["subject"] == issued["grant_id"]
    assert entry["grant_id"] == issued["grant_id"]
    assert entry["memo_id"] == memo["memo_id"]


def test_connection_report(world: SimpleNamespace) -> None:
    memo = _create_memo(world)
    _accept(world, memo["memo_id"])
    issued = _issue_grant(world, memo["memo_id"])

    response = world.client.post(
        "/v1/connections/report",
        json={
            "memo_id": memo["memo_id"],
            "grant_id": issued["grant_id"],
            "outcome": "completed",
        },
        headers=world.buyer_headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["event_id"].startswith("evt_")
    assert payload["recorded_at"]

    again = world.client.post(
        "/v1/connections/report",
        json={
            "memo_id": memo["memo_id"],
            "grant_id": issued["grant_id"],
            "outcome": "completed",
        },
        headers=world.buyer_headers,
    )
    _assert_problem(again, status=409, code="memo_state_invalid")


# -- problem shape, request ids, stats -----------------------------------


def test_private_manifest_cache_headers_and_visibility(world: SimpleNamespace) -> None:
    manifest = _manifest(
        world.bank_b["org_id"],
        ids.new_id("agt"),
        display_name="Private Agent",
        capability="private.work",
    )
    manifest["visibility"] = "private"
    published = world.registry.publish_manifest(world.bank_b["org_id"], manifest)

    hidden = world.client.get(
        f"/v1/manifests/{published['digest']}", headers=world.buyer_headers
    )
    assert hidden.status_code == 404

    visible = world.client.get(
        f"/v1/manifests/{published['digest']}", headers=world.seller_headers
    )
    assert visible.status_code == 200
    assert "private" in visible.headers["cache-control"]
    assert "authorization" in visible.headers["vary"].lower()

    search = world.client.get("/v1/agents", headers=world.seller_headers)
    assert "private" in search.headers["cache-control"]
    assert "authorization" in search.headers["vary"].lower()


def test_conditional_get_returns_304(world: SimpleNamespace) -> None:
    first = world.client.get(
        f"/v1/manifests/{world.agent['digest']}", headers=world.buyer_headers
    )
    assert first.status_code == 200
    etag = first.headers["etag"]

    again = world.client.get(
        f"/v1/manifests/{world.agent['digest']}",
        headers={**world.buyer_headers, "If-None-Match": etag},
    )
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["etag"] == etag

    search = world.client.get(
        "/v1/agents", params={"query": "dispute"}, headers=world.buyer_headers
    )
    search_etag = search.headers["etag"]
    cached = world.client.get(
        "/v1/agents",
        params={"query": "dispute"},
        headers={**world.buyer_headers, "If-None-Match": search_etag},
    )
    assert cached.status_code == 304
    assert cached.content == b""


def test_readyz_reads_the_database(world: SimpleNamespace) -> None:
    response = world.client.get("/readyz")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_unknown_route_and_wrong_method_are_problems(world: SimpleNamespace) -> None:
    _assert_problem(world.client.get("/v1/nope"), status=404, code="not_found")
    _assert_problem(world.client.get("/v1/grants"), status=405, code="method_not_allowed")


def test_request_id_is_echoed(world: SimpleNamespace) -> None:
    response = world.client.get(
        "/v1/agents",
        params={"query": "dispute"},
        headers={**world.buyer_headers, "X-Request-Id": "req_client_supplied_1"},
    )
    assert response.status_code == 200
    assert response.headers["x-request-id"] == "req_client_supplied_1"


def test_stats_counts_requests(world: SimpleNamespace) -> None:
    world.client.get("/healthz")
    world.client.get("/v1/agents", params={"query": "dispute"}, headers=world.buyer_headers)
    world.client.get("/v1/agents", params={"query": "dispute"}, headers=world.buyer_headers)
    world.client.get("/v1/agents")  # 401 still counted

    response = world.client.get("/__stats")
    assert response.status_code == 200
    stats = response.json()
    assert stats["requests"] == 4
    assert stats["by_route"]["GET /healthz"] == 1
    assert stats["by_route"]["GET /v1/agents"] == 3
    assert stats["by_status"]["200"] == 3
    assert stats["by_status"]["401"] == 1
    assert stats["total_ms"] >= 0
    assert 0 <= stats["p50_ms"] <= stats["p95_ms"]
