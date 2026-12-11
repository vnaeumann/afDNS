"""MCP tool implementations.

Each method is a thin adapter over ``Registry``. The actor (the calling
organization) is resolved once per request from the transport headers and is
never taken from tool arguments.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .errors import AfdnsError, Unauthorized
from .registry import Registry


class AfdnsTools:
    """One method per MCP tool, bound to a registry."""

    def __init__(
        self,
        registry: Registry,
        *,
        default_org: str | None = None,
        root_url: str = "https://afdns.local",
    ) -> None:
        self.registry = registry
        self.default_org = default_org
        self.root_url = root_url

    def actor(self, headers: Mapping[str, str] | None) -> str:
        """Resolve the caller's org from ``Authorization: Bearer <token>``.

        Falls back to ``default_org`` only when no Authorization header is
        present at all (stdio development). A present but malformed or invalid
        header is never downgraded to the default organization.
        """
        auth: str | None = None
        if headers:
            for key, value in headers.items():
                if str(key).lower() == "authorization":
                    auth = value
                    break

        if auth is not None:
            scheme, _, token = auth.partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                raise Unauthorized(
                    message="Authorization header must use the Bearer scheme"
                )
            try:
                return self.registry.resolve_token(token.strip())
            except AfdnsError as exc:
                # Keep the public error stable even if the registry raises a
                # more specific internal code.
                raise Unauthorized(message="invalid bearer token") from exc

        if self.default_org:
            return self.default_org
        raise Unauthorized(
            message="missing bearer token; send Authorization: Bearer <token>"
        )

    def search_agents(
        self,
        actor_org: str,
        *,
        query: str | None = None,
        capability: str | None = None,
        protocol: str | None = None,
        service_type: str | None = None,
        org_id: str | None = None,
        max_price_uap: float | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        return self.registry.search_agents(
            query=query,
            capability=capability,
            protocol=protocol,
            service_type=service_type,
            org_id=org_id,
            max_price_uap=max_price_uap,
            cursor=cursor,
            limit=limit,
            viewer_org=actor_org,
        )

    def resolve_agent(
        self,
        actor_org: str,
        agent_ref: str,
        *,
        protocol: str | None = None,
    ) -> dict[str, Any]:
        return self.registry.resolve_agent(
            agent_ref, protocol=protocol, viewer_org=actor_org
        )

    def request_connection(
        self,
        actor_org: str,
        *,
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
        return self.registry.request_connection(
            actor_org,
            seller_org_id=seller_org_id,
            seller_agent_id=seller_agent_id,
            purpose=purpose,
            scopes=scopes,
            data_classes=data_classes or (),
            requested_ttl_seconds=requested_ttl_seconds,
            max_calls=max_calls,
            price_ack=price_ack,
            approval=approval,
            callback=callback,
            user_ref=user_ref,
            idempotency_key=idempotency_key,
        )

    def get_memo(self, actor_org: str, memo_id: str) -> dict[str, Any]:
        return self.registry.get_memo(actor_org, memo_id)

    def list_memos(
        self,
        actor_org: str,
        *,
        role: str | None = None,
        state: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        return self.registry.list_memos(
            actor_org, role=role, state=state, cursor=cursor, limit=limit
        )

    def respond_to_memo(
        self,
        actor_org: str,
        memo_id: str,
        *,
        action: str,
        approved_ttl_seconds: int | None = None,
        counter: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return self.registry.respond_to_memo(
            actor_org,
            memo_id,
            action=action,
            approved_ttl_seconds=approved_ttl_seconds,
            counter=counter,
            idempotency_key=idempotency_key,
        )

    def cancel_memo(
        self,
        actor_org: str,
        memo_id: str,
        *,
        reason_code: str | None = None,
    ) -> dict[str, Any]:
        return self.registry.cancel_memo(
            actor_org, memo_id, reason_code=reason_code
        )

    def issue_grant(
        self,
        actor_org: str,
        *,
        memo_id: str,
        cnf: dict[str, Any],
        requested_ttl_seconds: int | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(cnf, Mapping) or not (
            cnf.get("jkt") or cnf.get("x5t#S256")
        ):
            raise AfdnsError(
                "grant_proof_invalid",
                "cnf must contain a jkt or x5t#S256 proof-of-possession thumbprint",
            )
        return self.registry.issue_grant(
            actor_org,
            memo_id=memo_id,
            cnf=dict(cnf),
            requested_ttl_seconds=requested_ttl_seconds,
            idempotency_key=idempotency_key,
        )

    def verify_grant(
        self,
        actor_org: str,
        *,
        grant: str,
        expected_audience: str | None = None,
        expected_agent_id: str | None = None,
        dpop_proof: str | None = None,
        dpop_htm: str | None = None,
        dpop_htu: str | None = None,
        consume: bool = False,
    ) -> dict[str, Any]:
        return self.registry.verify_grant(
            grant,
            expected_audience=expected_audience,
            expected_agent_id=expected_agent_id,
            consume=consume,
            dpop_proof=dpop_proof,
            dpop_htm=dpop_htm,
            dpop_htu=dpop_htu,
            viewer_org=actor_org,
        )

    def revoke_grant(
        self,
        actor_org: str,
        grant_id: str,
        *,
        reason_code: str = "buyer_revoked",
    ) -> dict[str, Any]:
        return self.registry.revoke_grant(
            actor_org, grant_id, reason_code=reason_code
        )

    def report_connection(
        self,
        actor_org: str,
        *,
        memo_id: str,
        grant_id: str,
        outcome: str,
        receipt_digest: str | None = None,
        error_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        return self.registry.report_connection(
            actor_org,
            memo_id=memo_id,
            grant_id=grant_id,
            outcome=outcome,
            receipt_digest=receipt_digest,
            error_code=error_code,
            idempotency_key=idempotency_key,
        )


__all__ = ["AfdnsTools"]
