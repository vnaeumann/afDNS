"""Small measurement helpers for the afDNS experiments."""

from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * p
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (rank - low)


@dataclass
class Samples:
    name: str
    values_ms: list[float] = field(default_factory=list)
    errors: int = 0

    def add(self, seconds: float) -> None:
        self.values_ms.append(seconds * 1000.0)

    def summary(self) -> dict[str, Any]:
        values = self.values_ms
        return {
            "scenario": self.name,
            "n": len(values),
            "errors": self.errors,
            "mean_ms": round(statistics.fmean(values), 3) if values else 0.0,
            "p50_ms": round(percentile(values, 0.50), 3),
            "p95_ms": round(percentile(values, 0.95), 3),
            "p99_ms": round(percentile(values, 0.99), 3),
            "min_ms": round(min(values), 3) if values else 0.0,
            "max_ms": round(max(values), 3) if values else 0.0,
        }


def time_call(fn: Callable[[], Any]) -> tuple[Any, float]:
    start = time.perf_counter()
    result = fn()
    return result, time.perf_counter() - start


async def time_async(fn: Callable[[], Awaitable[Any]]) -> tuple[Any, float]:
    start = time.perf_counter()
    result = await fn()
    return result, time.perf_counter() - start


class CountingMiddleware:
    """ASGI middleware that counts requests and records durations.

    Wrap the whole app (REST + MCP) to get an exact request count per scenario.
    The counters are process-local and intentionally simple.
    """

    def __init__(self, app: Any) -> None:
        self.app = app
        self.count = 0
        self.by_path: dict[str, int] = {}
        self.durations_ms: list[float] = []

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        path = scope.get("path", "")
        self.count += 1
        self.by_path[path] = self.by_path.get(path, 0) + 1

        async def wrapped_send(message: dict) -> None:
            if message["type"] == "http.response.start":
                self.durations_ms.append((time.perf_counter() - start) * 1000.0)
            await send(message)

        await self.app(scope, receive, wrapped_send)

    def reset(self) -> None:
        self.count = 0
        self.by_path.clear()
        self.durations_ms.clear()

    def stats(self) -> dict[str, Any]:
        values = self.durations_ms
        return {
            "requests": self.count,
            "by_path": dict(sorted(self.by_path.items())),
            "p50_ms": round(percentile(values, 0.50), 3),
            "p95_ms": round(percentile(values, 0.95), 3),
        }
