"""afDNS errors and RFC 9457 problem documents.

Codes, HTTP statuses, and retryability follow ``spec/errors.md``.
"""

from __future__ import annotations

from typing import Any

PROBLEM_BASE = "https://afdns.example/problems/"

# code -> (http status, retryable, title)
_CODE_INFO: dict[str, tuple[int, bool, str]] = {
    "invalid_request": (400, False, "Invalid request"),
    "unsupported_version": (400, False, "Unsupported version"),
    "invalid_signature": (400, False, "Invalid signature"),
    "unauthenticated": (401, False, "Authentication required"),
    "forbidden": (403, False, "Forbidden"),
    "not_found": (404, False, "Not found"),
    "method_not_allowed": (405, False, "Method not allowed"),
    "conflict": (409, False, "Conflict"),
    "memo_state_invalid": (409, False, "Memo state does not allow this action"),
    "memo_expired": (410, False, "Memo expired"),
    "memo_not_accepted": (409, False, "Memo not accepted"),
    "counter_invalid": (400, False, "Invalid counter"),
    "idempotency_conflict": (409, False, "Idempotency key conflict"),
    "grant_expired": (401, False, "Grant expired"),
    "grant_audience_mismatch": (403, False, "Grant audience mismatch"),
    "grant_replayed": (401, False, "Grant replayed"),
    "grant_revoked": (401, False, "Grant revoked"),
    "grant_proof_invalid": (401, False, "Grant proof invalid"),
    "revoked": (403, False, "Revoked"),
    "stale_manifest": (409, True, "Stale manifest"),
    "revocation_stale": (503, True, "Revocation list stale"),
    "cursor_expired": (410, True, "Cursor expired"),
    "rate_limited": (429, True, "Rate limited"),
    "payload_too_large": (413, False, "Payload too large"),
    "unsupported_media_type": (415, False, "Unsupported media type"),
    "dependency_unavailable": (503, True, "Dependency unavailable"),
    "internal_error": (500, True, "Internal error"),
}


class AfdnsError(Exception):
    """Base error carrying a stable afDNS code."""

    default_code: str | None = None
    http_status: int = 400
    retryable: bool = False

    def __init__(
        self,
        code: str | None = None,
        message: str = "",
        *,
        details: dict[str, Any] | None = None,
        retryable: bool | None = None,
        http_status: int | None = None,
    ) -> None:
        # Call sites use both AfdnsError(code, message) and
        # NotFound("human readable message"). If a single positional value is
        # not a known code, treat it as the message and fall back to the
        # subclass default.
        if code is not None and code not in _CODE_INFO and not message and self.default_code:
            message = code
            code = None
        resolved = code or self.default_code
        if not resolved:
            raise TypeError("AfdnsError requires a code")
        self.code = resolved
        self.message = message or resolved
        info = _CODE_INFO.get(resolved)
        self.http_status = (
            http_status
            if http_status is not None
            else info[0]
            if info
            else type(self).http_status
        )
        self.retryable = (
            retryable
            if retryable is not None
            else info[1]
            if info
            else type(self).retryable
        )
        self.details = dict(details) if details is not None else None
        super().__init__(self.message)

    @property
    def title(self) -> str:
        info = _CODE_INFO.get(self.code)
        return info[2] if info else self.code.replace("_", " ").capitalize()

    def to_problem(self, request_id: str | None = None) -> dict[str, Any]:
        problem: dict[str, Any] = {
            "type": PROBLEM_BASE + self.code.replace("_", "-"),
            "title": self.title,
            "status": self.http_status,
            "code": self.code,
            "detail": self.message,
            "request_id": request_id,
            "retryable": self.retryable,
        }
        if self.details:
            problem["details"] = self.details
        return problem


class Unauthorized(AfdnsError):
    default_code = "unauthenticated"
    http_status = 401


class Forbidden(AfdnsError):
    default_code = "forbidden"
    http_status = 403


class NotFound(AfdnsError):
    default_code = "not_found"
    http_status = 404


class Conflict(AfdnsError):
    default_code = "conflict"
    http_status = 409


class Gone(AfdnsError):
    default_code = "memo_expired"
    http_status = 410


class RateLimited(AfdnsError):
    default_code = "rate_limited"
    http_status = 429
    retryable = True


class DependencyUnavailable(AfdnsError):
    default_code = "dependency_unavailable"
    http_status = 503
    retryable = True


class InternalError(AfdnsError):
    default_code = "internal_error"
    http_status = 500
    retryable = True


__all__ = [
    "PROBLEM_BASE",
    "AfdnsError",
    "Unauthorized",
    "Forbidden",
    "NotFound",
    "Conflict",
    "Gone",
    "RateLimited",
    "DependencyUnavailable",
    "InternalError",
]
