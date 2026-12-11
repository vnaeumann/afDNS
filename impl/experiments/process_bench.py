"""Run the experiment matrix against a separate uvicorn process.

The in-process harness shares one GIL between the client, the event loop, and
the registry. This script starts `afdns serve` in a child process so the
concurrency numbers reflect the server's own behavior, not the benchmark
process scheduling both sides.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

from experiments.metrics import Samples
from experiments.run_experiments import (
    accept_memo,
    auth,
    create_memo,
    issue_grant,
    manifest_for,
    seed,
)

HERE = Path(__file__).resolve().parent


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class Server:
    def __init__(self, db_path: str, host: str = "127.0.0.1") -> None:
        self.db_path = db_path
        self.host = host
        self.port = free_port()
        self.proc: subprocess.Popen | None = None

    def __enter__(self) -> str:
        env = dict(os.environ)
        env.setdefault("AFDNS_ISSUER", "https://afdns.local")
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "afdns.cli",
                "serve",
                "--db",
                self.db_path,
                "--host",
                self.host,
                "--port",
                str(self.port),
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        url = f"http://{self.host}:{self.port}"
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                if httpx.get(url + "/healthz", timeout=0.5).status_code == 200:
                    return url
            except httpx.HTTPError:
                time.sleep(0.05)
        self.__exit__(None, None, None)
        raise RuntimeError("server did not become healthy")

    def __exit__(self, *exc: object) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)


def run(iterations: int, concurrency: int) -> dict:
    tmp = tempfile.mkdtemp(prefix="afdns-proc-exp-")
    db_path = os.path.join(tmp, "afdns.db")
    reg, ctx = seed(db_path)
    reg.close()

    results: dict = {"meta": {"iterations": iterations, "concurrency": concurrency}}
    with Server(db_path) as url:
        client = httpx.Client(base_url=url, timeout=30)
        try:
            client.get("/healthz")
            client.get(
                f"/v1/agents/{ctx['seller_org']}/{ctx['agent_id']}",
                headers=auth(ctx["token_a"]),
            )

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

            s = Samples("search_resolve")
            for _ in range(iterations):
                start = time.perf_counter()
                r1 = client.get("/v1/agents", params={"query": "dispute"}, headers=auth(ctx["token_a"]))
                r2 = client.get(
                    f"/v1/agents/{ctx['seller_org']}/{ctx['agent_id']}",
                    headers=auth(ctx["token_a"]),
                )
                s.add(time.perf_counter() - start)
                if r1.status_code != 200 or r2.status_code != 200:
                    s.errors += 1
            results["search_resolve"] = s.summary()

            s = Samples("consent_flow")
            for _ in range(iterations):
                start = time.perf_counter()
                try:
                    memo = create_memo(client, ctx)
                    client.get(
                        f"/v1/memos/{memo['memo_id']}", headers=auth(ctx["token_b"])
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

            def timed_search(_: int) -> tuple[bool, float]:
                start = time.perf_counter()
                r = client.get("/v1/agents", params={"query": "agent"}, headers=auth(ctx["token_a"]))
                return r.status_code == 200, time.perf_counter() - start

            s = Samples("concurrent_search")
            with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
                for ok, elapsed in pool.map(timed_search, range(iterations * 4)):
                    s.add(elapsed)
                    if not ok:
                        s.errors += 1
            results["concurrent_search"] = s.summary()

            memo = create_memo(client, ctx)
            accept_memo(client, ctx, memo["memo_id"])
            grant = issue_grant(client, ctx, memo["memo_id"])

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

            issue_count = min(iterations, 50)
            memo_ids = []
            for _ in range(issue_count):
                memo = create_memo(client, ctx)
                accept_memo(client, ctx, memo["memo_id"])
                memo_ids.append(memo["memo_id"])

            def timed_issue(idx: int) -> tuple[bool, float]:
                start = time.perf_counter()
                r = client.post(
                    "/v1/grants",
                    json={
                        "memo_id": memo_ids[idx],
                        "cnf": {"jkt": f"process-thumbprint-{idx}"},
                        "requested_ttl_seconds": 3600,
                        "idempotency_key": f"proc-issue-{idx}-{time.time_ns()}",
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

            n_extra = min(iterations * 10, 1000)
            t0 = time.perf_counter()
            from afdns.registry import Registry

            writer = Registry(db_path)
            try:
                for i in range(n_extra):
                    writer.publish_manifest(
                        ctx["b"]["org_id"],
                        manifest_for(
                            ctx["b"]["org_id"],
                            f"agt_PBULK{i:08d}",
                            f"Process Bulk Agent {i}",
                            "bulk.search",
                        ),
                    )
            finally:
                writer.close()
            results["large_index"] = {
                "published": n_extra,
                "publish_mean_ms": round(
                    (time.perf_counter() - t0) * 1000 / max(n_extra, 1), 3
                ),
            }
            s = Samples("large_index_search")
            for _ in range(iterations):
                start = time.perf_counter()
                r = client.get(
                    "/v1/agents",
                    params={"query": "Process Bulk Agent 500"},
                    headers=auth(ctx["token_a"]),
                )
                s.add(time.perf_counter() - start)
                if r.status_code != 200:
                    s.errors += 1
            results["large_index_search"] = s.summary()
        finally:
            client.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=16)
    parser.add_argument("--out", default=str(HERE / "process_results.json"))
    args = parser.parse_args()
    results = run(args.iterations, args.concurrency)
    Path(args.out).write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
