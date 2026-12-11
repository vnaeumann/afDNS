"""HTTP control-plane API for afDNS.

Routes mirror ``spec/openapi.yaml``. The registry is the only service this
layer calls; administrative operations (org admission, manifest publishing)
stay local to the CLI.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import threading
import time
from collections import Counter, deque
from contextlib import asynccontextmanager
from typing import Any, Literal

import orjson

from fastapi import Body, Depends, FastAPI, Header, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .errors import AfdnsError, InternalError, Unauthorized
from .ids import build_agent_ref, new_id

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"

_ORG_PATTERN = r"^org_[A-Za-z0-9]{6,64}$"
_AGENT_PATTERN = r"^agt_[A-Za-z0-9]{6,64}$"
_MEMO_PATTERN = r"^memo_[A-Za-z0-9]{6,64}$"
_GRANT_PATTERN = r"^grt_[A-Za-z0-9]{6,64}$"
_DIGEST_PATTERN = r"^sha256:[a-f0-9]{64}$"
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

_MEMO_FIELDS = (
    "seller_org_id",
    "seller_agent_id",
    "purpose",
    "scopes",
    "data_classes",
    "requested_ttl_seconds",
    "max_calls",
    "approval",
)


def _request_id(request: Request) -> str:
    rid = getattr(request.state, "request_id", None)
    if not rid:
        rid = new_id("req")
        request.state.request_id = rid
    return rid


def _json(
    payload: Any,
    *,
    status_code: int = 200,
    cache_control: str | None = None,
    etag: str | None = None,
    vary: str | None = None,
) -> Response:
    body = orjson.dumps(payload)
    headers: dict[str, str] = {}
    if cache_control:
        headers["Cache-Control"] = cache_control
    if vary:
        headers["Vary"] = vary
    if etag is None:
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
    if etag:
        headers["ETag"] = etag
    return Response(
        content=body, status_code=status_code, headers=headers, media_type="application/json"
    )


def _normalize_error(exc: AfdnsError) -> AfdnsError:
    """Keep problem codes stable when a message was passed as the first arg.

    ``errors.AfdnsError`` takes ``code`` first, while its subclasses read
    naturally as ``NotFound("message")``. Until that constructor accepts a
    message for subclasses, rewrite message-shaped codes to the subclass code.
    """
    if _CODE_RE.fullmatch(exc.code or ""):
        return exc
    code = getattr(type(exc), "default_code", None) or "internal_error"
    return AfdnsError(
        code,
        exc.message,
        details=exc.details,
        retryable=exc.retryable,
        http_status=exc.http_status,
    )


def _problem_response(request: Request, exc: AfdnsError, *, headers: dict[str, str] | None = None) -> Response:
    exc = _normalize_error(exc)
    rid = _request_id(request)
    problem = exc.to_problem(rid)
    response_headers = {"Cache-Control": "no-store", "X-Request-Id": rid}
    if headers:
        response_headers.update(headers)
    return Response(
        content=json.dumps(problem, separators=(",", ":")),
        status_code=exc.http_status,
        headers=response_headers,
        media_type=PROBLEM_MEDIA_TYPE,
    )


_HTTP_STATUS_CODES = {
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
    503: "dependency_unavailable",
}


class _RequestStats:
    """Thread-safe counters and duration samples for ``/__stats``."""

    def __init__(self, max_samples: int = 10_000) -> None:
        self._lock = threading.Lock()
        self._requests = 0
        self._by_route: Counter[str] = Counter()
        self._by_status: Counter[str] = Counter()
        self._total_ms = 0.0
        self._durations: deque[float] = deque(maxlen=max_samples)

    def record(self, method: str, route: str, status: int, duration_ms: float) -> None:
        with self._lock:
            self._requests += 1
            self._by_route[f"{method} {route}"] += 1
            self._by_status[str(status)] += 1
            self._total_ms += duration_ms
            self._durations.append(duration_ms)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            requests = self._requests
            by_route = dict(sorted(self._by_route.items()))
            by_status = dict(sorted(self._by_status.items()))
            total_ms = self._total_ms
            durations = sorted(self._durations)
        return {
            "requests": requests,
            "by_route": by_route,
            "by_status": by_status,
            "total_ms": round(total_ms, 3),
            "p50_ms": round(_percentile(durations, 50), 3),
            "p95_ms": round(_percentile(durations, 95), 3),
        }


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    index = max(0, min(len(sorted_values) - 1, math.ceil(pct / 100 * len(sorted_values)) - 1))
    return sorted_values[index]


class _StatsMiddleware:
    def __init__(self, app: Any, stats: _RequestStats) -> None:
        self.app = app
        self.stats = stats

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def send_wrapper(message: dict) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            route = scope.get("route")
            template = getattr(route, "path", None) or "<unmatched>"
            self.stats.record(
                scope.get("method", "?"),
                template,
                status,
                (time.perf_counter() - started) * 1000.0,
            )


class _RequestIdMiddleware:
    """Attach a request id to ``request.state`` and every response."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = Headers(scope=scope).get("x-request-id", "")
        rid = incoming if _REQUEST_ID_RE.fullmatch(incoming) else new_id("req")
        state = scope.setdefault("state", {})
        state["request_id"] = rid
        header = (b"x-request-id", rid.encode("latin-1"))

        async def send_wrapper(message: dict) -> None:
            if message["type"] == "http.response.start":
                raw = message.setdefault("headers", [])
                if not any(key.lower() == b"x-request-id" for key, _ in raw):
                    raw.append(header)
            await send(message)

        await self.app(scope, receive, send_wrapper)


class _ConditionalMiddleware:
    """Turn a matching ``If-None-Match`` into a 304 with no body."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = Headers(scope=scope).get("if-none-match", "")
        tags = {part.strip() for part in incoming.split(",") if part.strip()}
        if not tags:
            await self.app(scope, receive, send)
            return
        suppressed = False

        async def send_wrapper(message: dict) -> None:
            nonlocal suppressed
            if message["type"] == "http.response.start":
                if message["status"] == 200:
                    raw = message.get("headers", [])
                    etag = next(
                        (value.decode("latin-1") for key, value in raw if key.lower() == b"etag"),
                        None,
                    )
                    if etag and ("*" in tags or etag in tags):
                        message["status"] = 304
                        message["headers"] = [
                            (key, value)
                            for key, value in raw
                            if key.lower() not in (b"content-length", b"content-type")
                        ]
                        suppressed = True
            elif message["type"] == "http.response.body" and suppressed:
                if message.get("more_body"):
                    return
                await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            await send(message)

        await self.app(scope, receive, send_wrapper)


def _require_fields(body: dict[str, Any], fields: tuple[str, ...], what: str) -> None:
    missing = [name for name in fields if name not in body]
    if missing:
        raise AfdnsError(
            "invalid_request",
            f"missing required field: {missing[0]}",
            details={"missing": missing, "object": what},
        )


def _mcp_lifespan(mcp_app: Any):
    """Run the mounted MCP app's lifespan in the parent.

    Starlette mounts do not run a sub-application's lifespan. The MCP app's
    lifespan starts the streamable-HTTP session manager, so the parent has to
    enter it explicitly.
    """

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        router = getattr(mcp_app, "router", None)
        context = getattr(router, "lifespan_context", None)
        if context is None:
            yield
            return
        async with context(mcp_app) as state:
            yield state

    return lifespan


def create_app(registry: Any, mcp_app: Any = None, *, mcp_mount_path: str = "/mcp") -> FastAPI:
    """Build the FastAPI application around a ``Registry``."""

    stats = _RequestStats()
    app = FastAPI(
        title="afDNS Control Plane API",
        version="0.1.0-draft",
        lifespan=_mcp_lifespan(mcp_app) if mcp_app is not None else None,
    )
    app.add_middleware(_StatsMiddleware, stats)
    app.add_middleware(_ConditionalMiddleware)
    app.add_middleware(_RequestIdMiddleware)

    def actor(request: Request) -> str:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token:
            raise Unauthorized(message="missing bearer token")
        try:
            return registry.resolve_token(token)
        except AfdnsError as exc:
            raise Unauthorized(message="invalid bearer token") from exc
        except Exception as exc:  # noqa: BLE001 - auth boundary maps all failures to 401
            logger.warning("token resolution failed: %s", type(exc).__name__)
            raise Unauthorized(message="invalid bearer token") from exc

    Org = Depends(actor)

    @app.exception_handler(AfdnsError)
    async def _handle_afdns_error(request: Request, exc: AfdnsError) -> Response:
        return _problem_response(request, exc)

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(request: Request, exc: RequestValidationError) -> Response:
        errors = []
        for item in exc.errors()[:5]:
            errors.append(
                {
                    "loc": [str(part) for part in item.get("loc", ())],
                    "msg": str(item.get("msg", "")),
                    "type": str(item.get("type", "")),
                }
            )
        first = errors[0] if errors else {"loc": [], "msg": "invalid request"}
        location = ".".join(part for part in first["loc"] if part != "body") or "request"
        problem = AfdnsError(
            "invalid_request",
            f"{location}: {first['msg']}",
            details={"errors": errors},
        )
        return _problem_response(request, problem)

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_error(request: Request, exc: StarletteHTTPException) -> Response:
        code = _HTTP_STATUS_CODES.get(
            exc.status_code, "invalid_request" if exc.status_code < 500 else "internal_error"
        )
        problem = AfdnsError(code, str(exc.detail or code), http_status=exc.status_code)
        return _problem_response(request, problem)

    @app.exception_handler(Exception)
    async def _handle_unexpected(request: Request, exc: Exception) -> Response:
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return _problem_response(request, InternalError("unexpected server error"))

    # -- discovery ---------------------------------------------------------

    @app.get("/v1/agents", tags=["discovery"], operation_id="searchAgents")
    def search_agents(
        org: str = Org,
        query: str | None = Query(None, max_length=500),
        capability: str | None = Query(None, max_length=120),
        protocol: Literal["a2a", "mcp", "ard", "http"] | None = Query(None),
        service_type: Literal["agent", "tool", "model", "workflow"] | None = Query(None),
        org_id: str | None = Query(None, pattern=_ORG_PATTERN),
        max_price_uap: float | None = Query(None, ge=0),
        cursor: str | None = Query(None),
        limit: int = Query(20, ge=1, le=100),
    ) -> Response:
        result = registry.search_agents(
            query=query,
            capability=capability,
            protocol=protocol,
            service_type=service_type,
            org_id=org_id,
            max_price_uap=max_price_uap,
            cursor=cursor,
            limit=limit,
            viewer_org=org,
        )
        cache_scope = result.get("cacheScope", "private")
        cache_control = (
            "public, max-age=30" if cache_scope == "public" else "private, max-age=30"
        )
        return _json(result, cache_control=cache_control, vary="Authorization")

    @app.get(
        "/v1/agents/{org_id}/{agent_id}",
        tags=["discovery"],
        operation_id="resolveAgent",
    )
    def resolve_agent(
        org_id: str = Path(pattern=_ORG_PATTERN),
        agent_id: str = Path(pattern=_AGENT_PATTERN),
        protocol: Literal["a2a", "mcp", "ard", "http"] | None = Query(None),
        org: str = Org,
    ) -> Response:
        result = registry.resolve_agent(
            build_agent_ref(org_id, agent_id), protocol=protocol, viewer_org=org
        )
        return _json(
            result,
            cache_control="private, max-age=30, must-revalidate",
            etag='"' + result["digest"] + '"',
            vary="Authorization",
        )

    @app.get(
        "/v1/manifests/{digest}",
        tags=["discovery"],
        operation_id="getManifest",
    )
    def get_manifest(digest: str = Path(pattern=_DIGEST_PATTERN), org: str = Org) -> Response:
        result = registry.get_manifest(digest, viewer_org=org)
        visibility = (result.get("manifest") or {}).get("visibility")
        if visibility == "public":
            return _json(
                result,
                cache_control="public, max-age=3600, immutable",
                etag='"' + digest + '"',
            )
        return _json(
            result,
            cache_control="private, max-age=60",
            etag='"' + digest + '"',
            vary="Authorization",
        )

    # -- memos -------------------------------------------------------------

    @app.get("/v1/memos", tags=["memo"], operation_id="listMemos")
    def list_memos(
        org: str = Org,
        role: Literal["buyer", "seller"] | None = Query(None),
        state: str | None = Query(None),
        cursor: str | None = Query(None),
        limit: int = Query(20, ge=1, le=100),
    ) -> Response:
        # Not in openapi.yaml yet; memo.md documents list_memos and the client
        # needs it. Kept behind the same auth and visibility rules.
        result = registry.list_memos(org, role=role, state=state, cursor=cursor, limit=limit)
        return _json(result, cache_control="no-store")

    @app.post("/v1/memos", tags=["memo"], operation_id="createMemo", status_code=201)
    def create_memo(
        body: dict[str, Any] = Body(...),
        org: str = Org,
        idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128),
    ) -> Response:
        _require_fields(body, _MEMO_FIELDS, "memo")
        result = registry.request_connection(
            org,
            seller_org_id=body["seller_org_id"],
            seller_agent_id=body["seller_agent_id"],
            purpose=body["purpose"],
            scopes=body["scopes"],
            data_classes=body.get("data_classes", ()),
            requested_ttl_seconds=body["requested_ttl_seconds"],
            max_calls=body["max_calls"],
            price_ack=body.get("price_ack"),
            approval=body["approval"],
            callback=body.get("callback"),
            user_ref=body.get("user_ref"),
            idempotency_key=idempotency_key or body.get("idempotency_key"),
        )
        return _json(result, status_code=201, cache_control="no-store", etag="")

    @app.get("/v1/memos/{memo_id}", tags=["memo"], operation_id="getMemo")
    def get_memo(memo_id: str = Path(pattern=_MEMO_PATTERN), org: str = Org) -> Response:
        return _json(registry.get_memo(org, memo_id), cache_control="no-store", etag="")

    @app.post(
        "/v1/memos/{memo_id}/respond",
        tags=["memo"],
        operation_id="respondToMemo",
    )
    def respond_to_memo(
        body: dict[str, Any] = Body(...),
        memo_id: str = Path(pattern=_MEMO_PATTERN),
        org: str = Org,
        idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128),
    ) -> Response:
        _require_fields(body, ("action",), "memo response")
        result = registry.respond_to_memo(
            org,
            memo_id,
            action=body["action"],
            approved_ttl_seconds=body.get("approved_ttl_seconds"),
            counter=body.get("counter"),
            idempotency_key=idempotency_key or body.get("idempotency_key"),
        )
        return _json(result, cache_control="no-store", etag="")

    @app.post(
        "/v1/memos/{memo_id}/cancel",
        tags=["memo"],
        operation_id="cancelMemo",
    )
    def cancel_memo(
        memo_id: str = Path(pattern=_MEMO_PATTERN),
        body: dict[str, Any] | None = Body(None),
        org: str = Org,
        idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128),
    ) -> Response:
        body = body or {}
        registry.cancel_memo(org, memo_id, reason_code=body.get("reason_code"))
        return _json({"memo_id": memo_id, "state": "revoked"}, cache_control="no-store", etag="")

    # -- grants ------------------------------------------------------------

    @app.post("/v1/grants", tags=["grants"], operation_id="issueGrant", status_code=201)
    def issue_grant(
        body: dict[str, Any] = Body(...),
        org: str = Org,
        idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128),
    ) -> Response:
        _require_fields(body, ("memo_id", "cnf"), "grant request")
        result = registry.issue_grant(
            org,
            memo_id=body["memo_id"],
            cnf=body["cnf"],
            requested_ttl_seconds=body.get("requested_ttl_seconds"),
            idempotency_key=idempotency_key or body.get("idempotency_key"),
        )
        return _json(result, status_code=201, cache_control="no-store", etag="")

    @app.post(
        "/v1/grants/introspect",
        tags=["grants"],
        operation_id="introspectGrant",
    )
    def introspect_grant(body: dict[str, Any] = Body(...), org: str = Org) -> Response:
        _require_fields(body, ("grant",), "grant introspection")
        result = registry.introspect_grant(org, body["grant"])
        return _json(result, cache_control="no-store", etag="")

    @app.post(
        "/v1/grants/{grant_id}/revoke",
        tags=["grants"],
        operation_id="revokeGrant",
    )
    def revoke_grant(
        grant_id: str = Path(pattern=_GRANT_PATTERN),
        body: dict[str, Any] | None = Body(None),
        org: str = Org,
        idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128),
    ) -> Response:
        reason = (body or {}).get("reason_code") or "buyer_revoked"
        result = registry.revoke_grant(org, grant_id, reason_code=reason)
        if not isinstance(result, dict) or "status" not in result:
            result = {"grant_id": grant_id, "status": "revoked"}
        return _json(result, cache_control="no-store", etag="")

    # -- connection reports ------------------------------------------------

    @app.post(
        "/v1/connections/report",
        tags=["audit"],
        operation_id="reportConnection",
    )
    def report_connection(
        body: dict[str, Any] = Body(...),
        org: str = Org,
        idempotency_key: str | None = Header(None, alias="Idempotency-Key", max_length=128),
    ) -> Response:
        _require_fields(body, ("memo_id", "grant_id", "outcome"), "connection report")
        result = registry.report_connection(
            org,
            memo_id=body["memo_id"],
            grant_id=body["grant_id"],
            outcome=body["outcome"],
            receipt_digest=body.get("receipt_digest"),
            error_code=body.get("error_code"),
            idempotency_key=idempotency_key or body.get("idempotency_key"),
        )
        return _json(result, cache_control="no-store", etag="")

    # -- revocation, keys, health -----------------------------------------

    @app.get("/v1/revocations", tags=["revocation"], operation_id="listRevocations")
    def revocations(since: int | None = Query(None, ge=0), org: str = Org) -> Response:
        result = registry.revocation_list(since=since)
        return _json(
            result,
            cache_control="public, max-age=30, must-revalidate",
            etag='"' + str(result.get("version", 0)) + '"',
        )

    @app.get("/.well-known/afdns/jwks.json", tags=["keys"], operation_id="getJwks")
    def jwks() -> Response:
        return _json(registry.jwks(), cache_control="public, max-age=300")

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> Response:
        return _json({"status": "ok", "version": __version__}, etag="")

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> Response:
        try:
            registry.ping()
        except Exception:  # noqa: BLE001 - readiness must not leak internals
            return _json({"status": "unavailable"}, status_code=503, etag="")
        return _json({"status": "ready"}, etag="")

    @app.get("/__stats", include_in_schema=False)
    def request_stats() -> Response:
        return _json(stats.snapshot(), etag="")

    if mcp_app is not None:
        app.mount(mcp_mount_path, mcp_app, name="mcp")

    return app


def create_combined_app(registry: Any, *, host: str = "127.0.0.1") -> FastAPI:
    """Build the HTTP app with the MCP streamable-HTTP server mounted at /mcp."""

    from .mcp_server import create_mcp

    mcp = create_mcp(registry)
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        host=host,
    )
    return create_app(registry, mcp_app=mcp_app, mcp_mount_path="/")


__all__ = ["create_app", "create_combined_app"]
