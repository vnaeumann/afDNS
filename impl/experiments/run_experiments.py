"""Run afDNS implementation experiments.

Usage:
    cd impl
    .venv/bin/python -m experiments.run_experiments --iterations 100

The script seeds a temp SQLite database, starts the ASGI app in-process, and
measures REST paths. MCP measurements are added when the server module is
available.
"""

from __future__ import annotations

import argparse
import asyncio
import concurrent.futures
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

from afdns.registry import Registry
from experiments.metrics import CountingMiddleware, Samples

HERE = Path(__file__).resolve().parent


def manifest_for(org_id: str, agent_id: str, name: str, capability: str, *,
                 protocol: str = "mcp", description: str | None = None) -> dict:
    """Build a manifest that satisfies spec/schemas/manifest.schema.json."""
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    exp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 86400))
    entry: dict[str, Any] = {"type": protocol, "auth": "oauth2"}
    if protocol == "a2a":
        entry["card"] = f"https://{agent_id}.example/.well-known/agent-card.json"
    elif protocol == "mcp":
        entry["endpoint"] = f"https://{agent_id}.example/mcp"
        entry["transport"] = "streamable-http"
    else:
        entry["endpoint"] = f"https://{agent_id}.example/api"
        entry["openapi"] = f"https://{agent_id}.example/openapi.json"
    return {
        "schema_version": "0.1.0",
        "org_id": org_id,
        "agent_id": agent_id,
        "display_name": name,
        "description": description or f"{name} for the afDNS experiment",
        "service_type": "agent",
        "execution": "seller-hosted",
        "capabilities": [{"id": capability, "name": capability, "description": capability}],
        "protocols": [entry],
        "price": {"unit": "UAP", "amount": 12, "mode": "per_call"},
        "data_classes": ["transaction_id"],
        "visibility": "public",
        "issued_at": now,
        "expires_at": exp,
    }


def seed(db_path: str) -> tuple[Registry, dict[str, Any]]:
    reg = Registry(db_path)
    reg.create_root_key()
    bank_a = reg.admit_org("Bank A", token="token-bank-a")
    bank_b = reg.admit_org("Bank B", token="token-bank-b")
    # The registry may return either {"org": ...} or the record itself.
    a = bank_a.get("org", bank_a)
    b = bank_b.get("org", bank_b)
    token_a = bank_a.get("token") or a.get("token") or "token-bank-a"
    token_b = bank_b.get("token") or b.get("token") or "token-bank-b"
    pub = reg.publish_manifest(
        b["org_id"],
        manifest_for(b["org_id"], "agt_DISPUTE0001", "Dispute Agent", "dispute.resolve", protocol="a2a"),
    )
    reg.publish_manifest(
        b["org_id"],
        manifest_for(b["org_id"], "agt_KYC00000001", "KYC Agent", "kyc.verify"),
    )
    reg.publish_manifest(
        a["org_id"],
        manifest_for(a["org_id"], "agt_ACCOUNT0001", "Account Agent", "account.summary", protocol="http"),
    )
    return reg, {
        "a": a,
        "b": b,
        "token_a": token_a,
        "token_b": token_b,
        "agent_ref": pub.get("agent_ref"),
        "agent_id": "agt_DISPUTE0001",
        "seller_org": b["org_id"],
        "buyer_org": a["org_id"],
    }


def _free_port() -> int:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class LiveServer:
    """Run an ASGI app in a thread and return its loopback URL."""

    def __init__(self, app: Any, *, host: str = "127.0.0.1") -> None:
        self.app = app
        self.host = host
        self.port = _free_port()
        self._server = None
        self._thread = None

    def __enter__(self) -> str:
        import threading

        import uvicorn

        config = uvicorn.Config(
            self.app,
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        deadline = time.time() + 15
        while not self._server.started and time.time() < deadline:
            time.sleep(0.02)
        if not self._server.started:
            raise RuntimeError("uvicorn did not start")
        return f"http://{self.host}:{self.port}"

    def __exit__(self, *exc: Any) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_memo(client: httpx.Client, ctx: dict[str, Any], *, idx: int = 0) -> dict:
    body = {
        "seller_org_id": ctx["seller_org"],
        "seller_agent_id": ctx["agent_id"],
        "purpose": "resolve a disputed card transaction",
        "scopes": ["dispute:read", "dispute:respond"],
        "data_classes": ["transaction_id"],
        "requested_ttl_seconds": 3600,
        "max_calls": 100,
        "price_ack": {"unit": "UAP", "amount": 12, "mode": "per_call"},
        "approval": "human",
        "idempotency_key": f"memo-{time.time_ns()}-{idx}",
    }
    r = client.post("/v1/memos", json=body, headers=auth(ctx["token_a"]))
    r.raise_for_status()
    return r.json()


def accept_memo(client: httpx.Client, ctx: dict[str, Any], memo_id: str) -> dict:
    r = client.post(
        f"/v1/memos/{memo_id}/respond",
        json={"action": "accept", "approved_ttl_seconds": 3600},
        headers=auth(ctx["token_b"]),
    )
    r.raise_for_status()
    return r.json()


def issue_grant(client: httpx.Client, ctx: dict[str, Any], memo_id: str) -> dict:
    r = client.post(
        "/v1/grants",
        json={"memo_id": memo_id, "cnf": {"jkt": "experiment-thumbprint"}, "requested_ttl_seconds": 3600},
        headers=auth(ctx["token_a"]),
    )
    r.raise_for_status()
    return r.json()


async def _mcp_probe(base_url: str, token: str, counter: CountingMiddleware) -> dict[str, Any]:
    import httpx
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
        transport = streamable_http_client(f"{base_url}/mcp/", http_client=http)
        counter.reset()
        async with Client(transport) as client:
            handshake_requests = counter.count
            counter.reset()
            tools = await client.list_tools()
            list_requests = counter.count
            counter.reset()
            first = await client.call_tool("search_agents", {"capability": "dispute.resolve"})
            first_requests = counter.count
            counter.reset()
            second = await client.call_tool("search_agents", {"capability": "kyc.verify"})
            second_requests = counter.count
            return {
                "tools": len(tools.tools),
                "is_error": bool(first.is_error or second.is_error),
                "handshake_requests": handshake_requests,
                "list_requests": list_requests,
                "first_call_requests": first_requests,
                "second_call_requests": second_requests,
                "total_requests": handshake_requests + list_requests + first_requests + second_requests,
            }


def run(iterations: int, concurrency: int) -> dict[str, Any]:
    tmp = tempfile.mkdtemp(prefix="afdns-exp-")
    db_path = os.path.join(tmp, "afdns.db")
    reg, ctx = seed(db_path)

    from afdns.http_api import create_combined_app

    app = create_combined_app(reg)
    counter = CountingMiddleware(app)
    results: dict[str, Any] = {
        "meta": {"iterations": iterations, "concurrency": concurrency, "db": db_path}
    }

    with LiveServer(counter) as url:
        client = httpx.Client(base_url=url, timeout=30)
        try:
            # Warm up
            client.get(
                f"/v1/agents/{ctx['seller_org']}/{ctx['agent_id']}",
                headers=auth(ctx["token_a"]),
            )
            client.get("/v1/agents", params={"query": "dispute"}, headers=auth(ctx["token_a"]))

            # 1. Resolve
            counter.reset()
            s = Samples("resolve")
            for _ in range(iterations):
                start = time.perf_counter()
                r = client.get(
                    f"/v1/agents/{ctx['seller_org']}/{ctx['agent_id']}",
                    headers=auth(ctx["token_a"]),
                )
                s.add(time.perf_counter() - start)
                if r.status_code != 200:
                    s.errors += 1
            results["resolve"] = s.summary()
            results["resolve"]["http_requests"] = counter.count

            # 2. Search + resolve
            counter.reset()
            s = Samples("search_resolve")
            for _ in range(iterations):
                start = time.perf_counter()
                r1 = client.get(
                    "/v1/agents", params={"query": "dispute"}, headers=auth(ctx["token_a"])
                )
                r2 = client.get(
                    f"/v1/agents/{ctx['seller_org']}/{ctx['agent_id']}",
                    headers=auth(ctx["token_a"]),
                )
                s.add(time.perf_counter() - start)
                if r1.status_code != 200 or r2.status_code != 200:
                    s.errors += 1
            results["search_resolve"] = s.summary()
            results["search_resolve"]["http_requests"] = counter.count

            # 3. Full consent flow, one fresh memo per iteration
            counter.reset()
            s = Samples("consent_flow")
            for _ in range(iterations):
                start = time.perf_counter()
                try:
                    memo = create_memo(client, ctx)
                    client.get(
                        f"/v1/memos/{memo['memo_id']}",
                        headers=auth(ctx["token_b"]),
                    ).raise_for_status()
                    accept_memo(client, ctx, memo["memo_id"])
                    grant = issue_grant(client, ctx, memo["memo_id"])
                    client.post(
                        "/v1/grants/introspect",
                        json={"grant": grant["grant"]},
                        headers=auth(ctx["token_b"]),
                    ).raise_for_status()
                    client.post(
                        f"/v1/grants/{grant['grant_id']}/revoke",
                        json={"reason_code": "buyer_revoked"},
                        headers=auth(ctx["token_a"]),
                    ).raise_for_status()
                    client.get("/v1/revocations", headers=auth(ctx["token_b"])).raise_for_status()
                except Exception:
                    s.errors += 1
                s.add(time.perf_counter() - start)
            results["consent_flow"] = s.summary()
            results["consent_flow"]["http_requests"] = counter.count
            results["consent_flow"]["requests_per_flow"] = round(
                counter.count / max(iterations, 1), 2
            )

            # 4. Concurrent search
            counter.reset()

            def timed_search(_: int) -> tuple[bool, float]:
                start = time.perf_counter()
                r = client.get(
                    "/v1/agents", params={"query": "agent"}, headers=auth(ctx["token_a"])
                )
                return r.status_code == 200, time.perf_counter() - start

            s = Samples("concurrent_search")
            with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
                for ok, elapsed in pool.map(timed_search, range(iterations * 4)):
                    s.add(elapsed)
                    if not ok:
                        s.errors += 1
            results["concurrent_search"] = s.summary()
            results["concurrent_search"]["http_requests"] = counter.count

            # 5. Concurrent grant verify (read-only)
            memo = create_memo(client, ctx)
            accept_memo(client, ctx, memo["memo_id"])
            grant = issue_grant(client, ctx, memo["memo_id"])
            counter.reset()

            def timed_verify(_: int) -> tuple[bool, float]:
                start = time.perf_counter()
                r = client.post(
                    "/v1/grants/introspect",
                    json={"grant": grant["grant"]},
                    headers=auth(ctx["token_b"]),
                )
                return r.status_code == 200, time.perf_counter() - start

            s = Samples("concurrent_verify")
            with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
                for ok, elapsed in pool.map(timed_verify, range(iterations * 4)):
                    s.add(elapsed)
                    if not ok:
                        s.errors += 1
            results["concurrent_verify"] = s.summary()
            results["concurrent_verify"]["http_requests"] = counter.count

            # 6. Concurrent grant issue: one accepted memo per worker.
            issue_count = min(iterations, 50)
            memo_ids: list[str] = []
            for _ in range(issue_count):
                memo = create_memo(client, ctx)
                accept_memo(client, ctx, memo["memo_id"])
                memo_ids.append(memo["memo_id"])
            counter.reset()

            def timed_issue(idx: int) -> tuple[bool, float]:
                start = time.perf_counter()
                r = client.post(
                    "/v1/grants",
                    json={
                        "memo_id": memo_ids[idx],
                        "cnf": {"jkt": f"issue-thumbprint-{idx}"},
                        "requested_ttl_seconds": 3600,
                        "idempotency_key": f"issue-{idx}-{time.time_ns()}",
                    },
                    headers=auth(ctx["token_a"]),
                )
                return r.status_code == 201, time.perf_counter() - start

            s = Samples("concurrent_issue")
            with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
                for ok, elapsed in pool.map(timed_issue, range(issue_count)):
                    s.add(elapsed)
                    if not ok:
                        s.errors += 1
            results["concurrent_issue"] = s.summary()
            results["concurrent_issue"]["http_requests"] = counter.count

            # 7. Revocation propagation: revoke is idempotent; list is a read.
            memo = create_memo(client, ctx)
            accept_memo(client, ctx, memo["memo_id"])
            grant = issue_grant(client, ctx, memo["memo_id"])
            counter.reset()
            s = Samples("revocation_propagation")
            for _ in range(iterations):
                start = time.perf_counter()
                r1 = client.post(
                    f"/v1/grants/{grant['grant_id']}/revoke",
                    json={"reason_code": "buyer_revoked"},
                    headers=auth(ctx["token_a"]),
                )
                r2 = client.get("/v1/revocations", headers=auth(ctx["token_b"]))
                s.add(time.perf_counter() - start)
                if r1.status_code != 200 or r2.status_code != 200:
                    s.errors += 1
            results["revocation_propagation"] = s.summary()
            results["revocation_propagation"]["http_requests"] = counter.count

            # 8. Large index: publish more manifests, then search.
            n_extra = min(iterations * 10, 1000)
            t0 = time.perf_counter()
            for i in range(n_extra):
                reg.publish_manifest(
                    ctx["b"]["org_id"],
                    manifest_for(
                        ctx["b"]["org_id"],
                        f"agt_BULK{i:08d}",
                        f"Bulk Agent {i}",
                        "bulk.search",
                    ),
                )
            results["large_index"] = {
                "published": n_extra,
                "publish_total_ms": round((time.perf_counter() - t0) * 1000, 2),
                "publish_mean_ms": round(
                    (time.perf_counter() - t0) * 1000 / max(n_extra, 1), 3
                ),
            }
            counter.reset()
            s = Samples("large_index_search")
            for _ in range(iterations):
                start = time.perf_counter()
                r = client.get(
                    "/v1/agents",
                    params={"query": "Bulk Agent 500"},
                    headers=auth(ctx["token_a"]),
                )
                s.add(time.perf_counter() - start)
                if r.status_code != 200:
                    s.errors += 1
            results["large_index_search"] = s.summary()
            results["large_index_search"]["http_requests"] = counter.count

            # 9. MCP lifecycle: handshake, list, first call, second call
            try:
                results["mcp_probe"] = asyncio.run(
                    _mcp_probe(url, ctx["token_a"], counter)
                )
            except Exception as exc:  # noqa: BLE001 - experiment reports failure
                results["mcp_probe"] = {
                    "error": type(exc).__name__,
                    "detail": str(exc)[:200],
                }

            results["db_size_bytes"] = os.path.getsize(db_path)
        finally:
            client.close()
            reg.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--out", default=str(HERE / "results.json"))
    args = parser.parse_args()
    results = run(args.iterations, args.concurrency)
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
