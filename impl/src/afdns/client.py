"""Python client for the afDNS HTTP control-plane API."""

from __future__ import annotations

from typing import Any

import httpx

from .errors import AfdnsError
from .ids import parse_agent_ref

_FALLBACK_CODES = {
    400: "invalid_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    410: "memo_expired",
    413: "payload_too_large",
    415: "unsupported_media_type",
    429: "rate_limited",
    500: "internal_error",
    503: "dependency_unavailable",
}


class AfdnsClientError(Exception):
    """Typed client failure carrying the afDNS error code."""

    def __init__(
        self,
        code: str,
        message: str = "",
        *,
        status: int | None = None,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> None:
        self.code = code
        self.message = message or code
        self.status = status
        self.retryable = retryable
        self.details = details
        self.request_id = request_id
        super().__init__(f"{self.code}: {self.message}" if message else self.code)

    def __repr__(self) -> str:
        return (
            f"AfdnsClientError(code={self.code!r}, status={self.status!r}, "
            f"retryable={self.retryable!r})"
        )


def _params(**values: Any) -> dict[str, Any] | None:
    params = {name: value for name, value in values.items() if value is not None}
    return params or None


class AfdnsClient:
    """Small synchronous wrapper over ``spec/openapi.yaml``."""

    def __init__(self, base_url: str, token: str, *, timeout: float = 10) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._http = httpx.Client(
            timeout=timeout,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "AfdnsClient":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # -- transport ---------------------------------------------------------

    def _call(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        try:
            response = self._http.request(
                method,
                self.base_url + path,
                json=json_body,
                params=params,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise AfdnsClientError(
                "dependency_unavailable",
                f"request failed: {type(exc).__name__}",
                retryable=True,
            ) from exc

        if response.status_code >= 400:
            try:
                problem = response.json()
            except ValueError:
                problem = {}
            if not isinstance(problem, dict):
                problem = {}
            code = problem.get("code") or _FALLBACK_CODES.get(
                response.status_code, "internal_error"
            )
            raise AfdnsClientError(
                str(code),
                str(problem.get("detail") or problem.get("title") or response.reason_phrase),
                status=response.status_code,
                retryable=bool(problem.get("retryable", False)),
                details=problem.get("details"),
                request_id=problem.get("request_id") or response.headers.get("x-request-id"),
            )

        if not response.content:
            return {}
        try:
            payload = response.json()
        except ValueError as exc:
            raise AfdnsClientError(
                "internal_error",
                "response body was not JSON",
                status=response.status_code,
            ) from exc
        return payload if isinstance(payload, dict) else {"items": payload}

    # -- discovery ---------------------------------------------------------

    def search_agents(
        self,
        *,
        query: str | None = None,
        capability: str | None = None,
        protocol: str | None = None,
        service_type: str | None = None,
        org_id: str | None = None,
        max_price_uap: float | None = None,
        cursor: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        return self._call(
            "GET",
            "/v1/agents",
            params=_params(
                query=query,
                capability=capability,
                protocol=protocol,
                service_type=service_type,
                org_id=org_id,
                max_price_uap=max_price_uap,
                cursor=cursor,
                limit=limit,
            ),
        )

    def resolve_agent(self, agent_ref: str, *, protocol: str | None = None) -> dict[str, Any]:
        try:
            org_id, agent_id = parse_agent_ref(agent_ref)
        except AfdnsError as exc:
            raise AfdnsClientError(
                "invalid_request", exc.message, details=exc.details
            ) from exc
        return self._call(
            "GET",
            f"/v1/agents/{org_id}/{agent_id}",
            params=_params(protocol=protocol),
        )

    def get_manifest(self, digest: str) -> dict[str, Any]:
        return self._call("GET", f"/v1/manifests/{digest}")

    # -- memos -------------------------------------------------------------

    def request_connection(
        self,
        *,
        seller_org_id: str,
        seller_agent_id: str,
        purpose: str,
        scopes: list[str],
        data_classes: list[str] | tuple[str, ...] = (),
        requested_ttl_seconds: int = 3600,
        max_calls: int = 100,
        price_ack: dict[str, Any] | None = None,
        approval: str = "human",
        callback: str | None = None,
        user_ref: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "seller_org_id": seller_org_id,
            "seller_agent_id": seller_agent_id,
            "purpose": purpose,
            "scopes": list(scopes),
            "data_classes": list(data_classes),
            "requested_ttl_seconds": requested_ttl_seconds,
            "max_calls": max_calls,
            "approval": approval,
        }
        if price_ack is not None:
            body["price_ack"] = price_ack
        if callback is not None:
            body["callback"] = callback
        if user_ref is not None:
            body["user_ref"] = user_ref
        return self._call(
            "POST", "/v1/memos", json_body=body, idempotency_key=idempotency_key
        )

    def list_memos(
        self,
        *,
        role: str | None = None,
        state: str | None = None,
        cursor: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        return self._call(
            "GET",
            "/v1/memos",
            params=_params(role=role, state=state, cursor=cursor, limit=limit),
        )

    def get_memo(self, memo_id: str) -> dict[str, Any]:
        return self._call("GET", f"/v1/memos/{memo_id}")

    def respond_to_memo(
        self,
        memo_id: str,
        *,
        action: str,
        approved_ttl_seconds: int | None = None,
        counter: dict[str, Any] | None = None,
        seller_signature: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"action": action}
        if approved_ttl_seconds is not None:
            body["approved_ttl_seconds"] = approved_ttl_seconds
        if counter is not None:
            body["counter"] = counter
        if seller_signature is not None:
            body["seller_signature"] = seller_signature
        return self._call(
            "POST",
            f"/v1/memos/{memo_id}/respond",
            json_body=body,
            idempotency_key=idempotency_key,
        )

    def cancel_memo(
        self,
        memo_id: str,
        *,
        reason_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        body = {"reason_code": reason_code} if reason_code else None
        return self._call(
            "POST",
            f"/v1/memos/{memo_id}/cancel",
            json_body=body,
            idempotency_key=idempotency_key,
        )

    # -- grants ------------------------------------------------------------

    def issue_grant(
        self,
        memo_id: str,
        cnf: dict[str, Any],
        *,
        requested_ttl_seconds: int | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"memo_id": memo_id, "cnf": cnf}
        if requested_ttl_seconds is not None:
            body["requested_ttl_seconds"] = requested_ttl_seconds
        return self._call(
            "POST", "/v1/grants", json_body=body, idempotency_key=idempotency_key
        )

    def introspect_grant(self, grant: str) -> dict[str, Any]:
        return self._call("POST", "/v1/grants/introspect", json_body={"grant": grant})

    def revoke_grant(
        self,
        grant_id: str,
        *,
        reason_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        body = {"reason_code": reason_code} if reason_code else None
        return self._call(
            "POST",
            f"/v1/grants/{grant_id}/revoke",
            json_body=body,
            idempotency_key=idempotency_key,
        )

    def report_connection(
        self,
        memo_id: str,
        grant_id: str,
        outcome: str,
        *,
        receipt_digest: str | None = None,
        error_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "memo_id": memo_id,
            "grant_id": grant_id,
            "outcome": outcome,
        }
        if receipt_digest is not None:
            body["receipt_digest"] = receipt_digest
        if error_code is not None:
            body["error_code"] = error_code
        return self._call(
            "POST",
            "/v1/connections/report",
            json_body=body,
            idempotency_key=idempotency_key,
        )

    # -- revocation and keys ----------------------------------------------

    def revocations(self, *, since: int | None = None) -> dict[str, Any]:
        return self._call("GET", "/v1/revocations", params=_params(since=since))

    def jwks(self) -> dict[str, Any]:
        return self._call("GET", "/.well-known/afdns/jwks.json")


__all__ = ["AfdnsClient", "AfdnsClientError"]
