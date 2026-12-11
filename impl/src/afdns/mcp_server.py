"""MCP server for afDNS.

Registers the eleven control-plane tools from ``spec/mcp.md``. Every tool
resolves the caller from the request's ``Authorization: Bearer`` header and
returns a JSON-serializable dict. Domain errors are surfaced as MCP tool
errors carrying the stable afDNS ``code``.
"""

from __future__ import annotations

from typing import Any

from mcp.server.caching import CacheHint
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .errors import AfdnsError
from .registry import Registry
from .tools import AfdnsTools


def create_mcp(registry: Registry, *, default_org: str | None = None) -> MCPServer:
    """Build the afDNS MCP server with all tools registered."""
    tools = AfdnsTools(registry, default_org=default_org)

    mcp = MCPServer(
        "afdns",
        version="0.1.0",
        instructions=(
            "afDNS discovery and consent control plane. Search and resolve "
            "agents, negotiate a memo, issue and verify grants. Grants are "
            "proof-of-possession bound; a successful call does not prove the "
            "seller enforced the scope."
        ),
        cache_hints={
            "tools/list": CacheHint(ttl_ms=60000, scope="private"),
            "server/discover": CacheHint(ttl_ms=60000, scope="private"),
        },
    )

    def call(ctx: Context, method, **kwargs: Any) -> dict[str, Any]:
        """Resolve the actor, run one tool method, and map domain errors."""
        try:
            actor = tools.actor(ctx.headers)
            return method(actor, **kwargs)
        except AfdnsError as exc:
            # errors.md: "code: actionable message". No grants, tokens, or
            # stack traces are included.
            raise ToolError(f"{exc.code}: {exc.message}") from None

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def search_agents(
        ctx: Context,
        query: str | None = None,
        capability: str | None = None,
        protocol: str | None = None,
        service_type: str | None = None,
        org_id: str | None = None,
        max_price_uap: float | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Search discoverable agents.

        Results are deterministic for the same query and index version and
        carry a manifest digest and cache TTL. Filter by capability, protocol,
        service type, seller org, or maximum price in UAP. Paginate with the
        returned next_cursor.
        """
        return call(
            ctx,
            tools.search_agents,
            query=query,
            capability=capability,
            protocol=protocol,
            service_type=service_type,
            org_id=org_id,
            max_price_uap=max_price_uap,
            cursor=cursor,
            limit=limit,
        )

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def resolve_agent(
        ctx: Context,
        agent_ref: str,
        protocol: str | None = None,
    ) -> dict[str, Any]:
        """Resolve an agent_ref URN to its signed manifest.

        Returns the envelope, digest, pointer TTL, revocation status, and
        resolution time. An expired or revoked manifest is an error; re-resolve
        instead of reusing a stale digest.
        """
        return call(ctx, tools.resolve_agent, agent_ref=agent_ref, protocol=protocol)

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=False))
    def request_connection(
        ctx: Context,
        seller_org_id: str,
        seller_agent_id: str,
        purpose: str,
        scopes: list[str],
        data_classes: list[str] | None = None,
        requested_ttl_seconds: int = 3600,
        max_calls: int = 100,
        price_ack: dict[str, Any] | None = None,
        approval: str = "human",
        callback: str | None = None,
        user_ref: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create a connection memo for a seller agent.

        The memo records the requested scopes, data classes, TTL, call cap, and
        price acknowledgement. It starts in state `sent`; the seller must accept
        before a grant can be issued. Use a stable idempotency_key to retry.
        """
        return call(
            ctx,
            tools.request_connection,
            seller_org_id=seller_org_id,
            seller_agent_id=seller_agent_id,
            purpose=purpose,
            scopes=scopes,
            data_classes=data_classes,
            requested_ttl_seconds=requested_ttl_seconds,
            max_calls=max_calls,
            price_ack=price_ack,
            approval=approval,
            callback=callback,
            user_ref=user_ref,
            idempotency_key=idempotency_key,
        )

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def get_memo(ctx: Context, memo_id: str) -> dict[str, Any]:
        """Read one memo by id.

        Only the buyer, the seller, or an authorized auditor may read it;
        other callers get `forbidden`.
        """
        return call(ctx, tools.get_memo, memo_id=memo_id)

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def list_memos(
        ctx: Context,
        role: str | None = None,
        state: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        """List the caller's memos.

        `role` is `buyer` or `seller`; `state` filters the memo state machine.
        Paginate with the returned next_cursor.
        """
        return call(
            ctx,
            tools.list_memos,
            role=role,
            state=state,
            cursor=cursor,
            limit=limit,
        )

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=False))
    def respond_to_memo(
        ctx: Context,
        memo_id: str,
        action: str,
        approved_ttl_seconds: int | None = None,
        counter: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Accept, deny, or counter a memo as the seller.

        `action` is `accept`, `deny`, or `counter`. A counter must narrow scope,
        TTL, or call count; a counter that expands any term is rejected with
        `counter_invalid`. Returns the updated memo.
        """
        return call(
            ctx,
            tools.respond_to_memo,
            memo_id=memo_id,
            action=action,
            approved_ttl_seconds=approved_ttl_seconds,
            counter=counter,
            idempotency_key=idempotency_key,
        )

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=True))
    def cancel_memo(
        ctx: Context,
        memo_id: str,
        reason_code: str | None = None,
    ) -> dict[str, Any]:
        """Cancel a memo before a grant is issued.

        The buyer or seller may cancel. Returns the memo id and state; the
        cancellation is recorded in the audit log.
        """
        return call(
            ctx, tools.cancel_memo, memo_id=memo_id, reason_code=reason_code
        )

    @mcp.tool(annotations=ToolAnnotations(idempotent_hint=True))
    def issue_grant(
        ctx: Context,
        memo_id: str,
        cnf: dict[str, Any],
        requested_ttl_seconds: int | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Issue a proof-of-possession-bound grant from an accepted memo.

        The caller must be the memo's buyer. `cnf` must contain `jkt` (DPoP) or
        `x5t#S256` (mTLS). TTL defaults to 3600 seconds and may never exceed the
        seller's approval. The returned grant is a secret: never cache it,
        log it, or pass it to another party.
        """
        return call(
            ctx,
            tools.issue_grant,
            memo_id=memo_id,
            cnf=cnf,
            requested_ttl_seconds=requested_ttl_seconds,
            idempotency_key=idempotency_key,
        )

    @mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
    def verify_grant(
        ctx: Context,
        grant: str,
        expected_audience: str | None = None,
        expected_agent_id: str | None = None,
        dpop_proof: str | None = None,
        dpop_htm: str | None = None,
        dpop_htu: str | None = None,
        consume: bool = False,
    ) -> dict[str, Any]:
        """Verify a grant's signature, audience, agent, expiry, and revocation.

        Returns `status` (`active`, `expired`, or `revoked`), the claims, and
        the revocation list version. Set `consume` to record first use and
        reject a replayed jti. If `dpop_proof` is supplied, also pass the
        request method and URI so the proof binding is checked. Success here
        does not prove the seller enforced the scope in its own authorization
        layer.
        """
        return call(
            ctx,
            tools.verify_grant,
            grant=grant,
            expected_audience=expected_audience,
            expected_agent_id=expected_agent_id,
            dpop_proof=dpop_proof,
            dpop_htm=dpop_htm,
            dpop_htu=dpop_htu,
            consume=consume,
        )

    @mcp.tool(annotations=ToolAnnotations(destructive_hint=True))
    def revoke_grant(
        ctx: Context,
        grant_id: str,
        reason_code: str = "buyer_revoked",
    ) -> dict[str, Any]:
        """Revoke a grant.

        The buyer, seller, or root may revoke. Revocation is idempotent: a
        repeated call returns `already_revoked`. The audit record is kept.
        """
        return call(
            ctx, tools.revoke_grant, grant_id=grant_id, reason_code=reason_code
        )

    @mcp.tool(
        annotations=ToolAnnotations(idempotent_hint=True, destructive_hint=False)
    )
    def report_connection(
        ctx: Context,
        memo_id: str,
        grant_id: str,
        outcome: str,
        receipt_digest: str | None = None,
        error_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Record the outcome of a connection as an append-only audit event.

        `outcome` is `completed`, `failed`, or `cancelled`. An optional
        receipt_digest is a SHA-256 over the parties' agreed receipt; the
        receipt payload itself is never uploaded.
        """
        return call(
            ctx,
            tools.report_connection,
            memo_id=memo_id,
            grant_id=grant_id,
            outcome=outcome,
            receipt_digest=receipt_digest,
            error_code=error_code,
            idempotency_key=idempotency_key,
        )

    return mcp


__all__ = ["create_mcp"]
