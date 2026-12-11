"""MCP layer: tool catalog, header auth, and the memo/grant flow."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from mcp import Client

from afdns.errors import AfdnsError, Unauthorized
from afdns.mcp_server import create_mcp
from afdns.registry import Registry
from afdns.tools import AfdnsTools

TOOL_NAMES = {
    "search_agents",
    "resolve_agent",
    "request_connection",
    "get_memo",
    "list_memos",
    "respond_to_memo",
    "cancel_memo",
    "issue_grant",
    "verify_grant",
    "revoke_grant",
    "report_connection",
}

AGENT_ID = "agt_01JDISPUTE"
JKT = "NzbLsXh8uDCcd-6MNwXF4W_7noWXFZAfHkxZsRGC9Xs"


def _rfc3339(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture()
def registry(tmp_path):
    reg = Registry(tmp_path / "afdns.db")
    reg.create_root_key()
    try:
        yield reg
    finally:
        reg.close()


def _admit(reg: Registry, name: str, token: str) -> str:
    org = reg.admit_org(name, token=token)
    assert "org_id" in org, f"admit_org returned {sorted(org)}"
    return org["org_id"]


def _manifest(org_id: str) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    return {
        "schema_version": "0.1.0",
        "org_id": org_id,
        "agent_id": AGENT_ID,
        "display_name": "Dispute Resolution Agent",
        "description": "Reviews card dispute evidence and returns a decision.",
        "service_type": "agent",
        "execution": "seller-hosted",
        "capabilities": [
            {"id": "dispute.resolve", "name": "Resolve a card dispute"}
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
        "issued_at": _rfc3339(now - timedelta(minutes=1)),
        "expires_at": _rfc3339(now + timedelta(hours=1)),
    }


def _seed(reg: Registry) -> tuple[str, str]:
    buyer = _admit(reg, "Bank A", "tok-bank-a")
    seller = _admit(reg, "Bank B", "tok-bank-b")
    reg.publish_manifest(seller, _manifest(seller))
    return buyer, seller


def _data(result) -> dict[str, Any]:
    assert not result.is_error, result.content[0].text
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def _error(result) -> str:
    assert result.is_error, "expected a tool error"
    return result.content[0].text


async def _call(server, name: str, arguments: dict[str, Any]):
    async with Client(server) as client:
        return await client.call_tool(name, arguments)


async def _http_call(server, token: str | None, name: str, arguments: dict[str, Any]):
    """Call over the real streamable-HTTP transport with a bearer header."""
    import httpx
    from mcp.client.streamable_http import streamable_http_client

    app = server.streamable_http_app(
        stateless_http=True, json_response=True, host="testserver"
    )
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            headers=headers,
        ) as http:
            transport = streamable_http_client(
                "http://testserver/mcp", http_client=http
            )
            async with Client(transport) as client:
                return await client.call_tool(name, arguments)


def test_actor_resolves_bearer_and_default(registry: Registry) -> None:
    buyer, seller = _seed(registry)

    tools = AfdnsTools(registry)
    assert tools.actor({"Authorization": "Bearer tok-bank-a"}) == buyer
    assert tools.actor({"authorization": "Bearer tok-bank-b"}) == seller

    with pytest.raises(Unauthorized) as exc:
        tools.actor(None)
    assert exc.value.code == "unauthenticated"

    with pytest.raises(Unauthorized):
        tools.actor({"Authorization": "Basic abc"})
    with pytest.raises(Unauthorized):
        tools.actor({"Authorization": "Bearer not-a-real-token"})

    # A default org applies only when the header is absent, never as a
    # fallback for a bad header.
    defaults = AfdnsTools(registry, default_org=buyer)
    assert defaults.actor({}) == buyer
    with pytest.raises(Unauthorized):
        defaults.actor({"Authorization": "Bearer not-a-real-token"})


def test_issue_grant_requires_cnf(registry: Registry) -> None:
    tools = AfdnsTools(registry)
    with pytest.raises(AfdnsError) as exc:
        tools.issue_grant("org_x", memo_id="memo_x", cnf={})
    assert exc.value.code == "grant_proof_invalid"


def test_create_mcp_registers_all_tools(registry: Registry) -> None:
    async def names() -> set[str]:
        async with Client(create_mcp(registry)) as client:
            listed = await client.list_tools()
            return {tool.name for tool in listed.tools}

    assert asyncio.run(names()) == TOOL_NAMES


def test_no_auth_call_is_rejected(registry: Registry) -> None:
    result = asyncio.run(
        _call(create_mcp(registry), "search_agents", {"query": "dispute"})
    )
    text = _error(result)
    assert "unauthenticated" in text
    assert "Bearer" in text


def test_authenticated_search(registry: Registry) -> None:
    buyer, seller = _seed(registry)
    result = asyncio.run(
        _call(
            create_mcp(registry, default_org=buyer),
            "search_agents",
            {"query": "dispute"},
        )
    )
    data = _data(result)
    assert [item["agent_ref"] for item in data["items"]] == [
        f"urn:afdns:agent:{seller}:{AGENT_ID}"
    ]


def test_streamable_http_uses_bearer_header(registry: Registry) -> None:
    _, seller = _seed(registry)
    server = create_mcp(registry)  # no default_org: auth must come from headers

    async def scenario() -> None:
        result = await _http_call(
            server, "tok-bank-a", "search_agents", {"query": "dispute"}
        )
        data = _data(result)
        assert [item["agent_ref"] for item in data["items"]] == [
            f"urn:afdns:agent:{seller}:{AGENT_ID}"
        ]

        rejected = await _http_call(server, None, "search_agents", {})
        assert "unauthenticated" in _error(rejected)

        rejected = await _http_call(server, "not-a-real-token", "search_agents", {})
        assert "unauthenticated" in _error(rejected)

    asyncio.run(scenario())


def test_memo_grant_flow_cancel_and_revoke(registry: Registry) -> None:
    buyer, seller = _seed(registry)
    buyer_server = create_mcp(registry, default_org=buyer)
    seller_server = create_mcp(registry, default_org=seller)

    request = {
        "seller_org_id": seller,
        "seller_agent_id": AGENT_ID,
        "purpose": "resolve a disputed card transaction",
        "scopes": ["dispute:read"],
        "data_classes": ["transaction_id"],
        "requested_ttl_seconds": 3600,
        "max_calls": 100,
        "price_ack": {"unit": "UAP", "amount": 12, "mode": "per_call"},
    }

    async def flow() -> None:
        async with (
            Client(buyer_server) as buyer_client,
            Client(seller_server) as seller_client,
        ):
            memo = _data(
                await buyer_client.call_tool("request_connection", dict(request))
            )
            memo_id = memo["memo_id"]
            assert memo["state"] == "sent"

            viewed = _data(
                await seller_client.call_tool("get_memo", {"memo_id": memo_id})
            )
            assert viewed["seller"]["org_id"] == seller

            listed = _data(
                await seller_client.call_tool("list_memos", {"role": "seller"})
            )
            assert memo_id in [item["memo_id"] for item in listed["items"]]

            resolved = _data(
                await seller_client.call_tool(
                    "resolve_agent",
                    {"agent_ref": f"urn:afdns:agent:{seller}:{AGENT_ID}"},
                )
            )
            assert resolved["digest"].startswith("sha256:")

            accepted = _data(
                await seller_client.call_tool(
                    "respond_to_memo",
                    {
                        "memo_id": memo_id,
                        "action": "accept",
                        "approved_ttl_seconds": 3600,
                    },
                )
            )
            assert accepted["state"] == "accepted"

            issued = _data(
                await buyer_client.call_tool(
                    "issue_grant", {"memo_id": memo_id, "cnf": {"jkt": JKT}}
                )
            )
            assert issued["grant_id"].startswith("grt_")
            assert issued["grant"]

            verified = _data(
                await seller_client.call_tool(
                    "verify_grant",
                    {
                        "grant": issued["grant"],
                        "expected_audience": seller,
                        "expected_agent_id": AGENT_ID,
                    },
                )
            )
            assert verified["status"] == "active"
            assert verified["claims"]["sub"] == buyer
            assert verified["claims"]["grant_id"] == issued["grant_id"]

            reported = _data(
                await buyer_client.call_tool(
                    "report_connection",
                    {
                        "memo_id": memo_id,
                        "grant_id": issued["grant_id"],
                        "outcome": "completed",
                    },
                )
            )
            assert reported["event_id"].startswith("evt_")

            revoked = _data(
                await buyer_client.call_tool(
                    "revoke_grant", {"grant_id": issued["grant_id"]}
                )
            )
            assert revoked["grant_id"] == issued["grant_id"]

            after = _data(
                await seller_client.call_tool(
                    "verify_grant", {"grant": issued["grant"]}
                )
            )
            assert after["status"] == "revoked"

            # A second memo is cancelled before any grant exists.
            memo2 = _data(
                await buyer_client.call_tool(
                    "request_connection",
                    dict(request, idempotency_key="cancel-me"),
                )
            )
            cancelled = _data(
                await seller_client.call_tool(
                    "cancel_memo", {"memo_id": memo2["memo_id"]}
                )
            )
            assert cancelled["state"] == "revoked"

    asyncio.run(flow())
