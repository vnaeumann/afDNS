"""Command-line entry point for the afDNS reference implementation.

Administrative operations (org admission, manifest publishing) live here
because they are local bootstrap actions, not HTTP endpoints.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterator

from . import __version__, ids, timeutil
from .errors import AfdnsError
from .http_api import create_combined_app
from .registry import Registry


def _print_json(value: Any) -> None:
    print(json.dumps(value, indent=2, sort_keys=True))


@contextmanager
def _open(db_path: str, **kwargs: Any) -> Iterator[Registry]:
    registry = Registry(db_path, **kwargs)
    try:
        yield registry
    finally:
        registry.close()


def _ensure_root_key(registry: Registry) -> str | None:
    try:
        return registry.create_root_key()
    except AfdnsError as exc:
        if exc.code != "conflict":
            raise
        return None


def _manifest(
    *,
    org_id: str,
    agent_id: str,
    display_name: str,
    description: str,
    service_type: str,
    capabilities: list[str],
    protocols: list[dict[str, Any]],
    price: dict[str, Any] | None = None,
    visibility: str = "public",
) -> dict[str, Any]:
    now = timeutil.now()
    manifest: dict[str, Any] = {
        "schema_version": "0.1.0",
        "org_id": org_id,
        "agent_id": agent_id,
        "display_name": display_name,
        "description": description,
        "service_type": service_type,
        "execution": "seller-hosted",
        "capabilities": [
            {"id": capability, "name": capability.replace(".", " ").title()}
            for capability in capabilities
        ],
        "protocols": protocols,
        "issued_at": timeutil.rfc3339(now),
        "expires_at": timeutil.rfc3339(now + timedelta(days=30)),
        "visibility": visibility,
    }
    if price is not None:
        manifest["price"] = price
    return manifest


def _seed(registry: Registry, *, quiet: bool = False) -> dict[str, Any]:
    """Create the two demo organizations and three agents."""
    bank_a = registry.admit_org("Bank A", dns_name="bank-a.example")
    bank_b = registry.admit_org("Bank B", dns_name="bank-b.example")

    specs = [
        (
            bank_b,
            {
                "display_name": "Dispute Resolution Agent",
                "description": "Reviews card dispute evidence and returns a decision.",
                "service_type": "agent",
                "capabilities": ["dispute.resolve"],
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
            },
        ),
        (
            bank_b,
            {
                "display_name": "KYC Verification Agent",
                "description": "Verifies customer identity documents for onboarding.",
                "service_type": "agent",
                "capabilities": ["kyc.verify"],
                "protocols": [
                    {
                        "type": "mcp",
                        "auth": "oauth2",
                        "endpoint": "https://bank-b.example/mcp/kyc",
                    }
                ],
                "price": {"unit": "UAP", "amount": 5, "mode": "per_call"},
            },
        ),
        (
            bank_a,
            {
                "display_name": "Account Summary Agent",
                "description": "Returns an account summary for the authenticated customer.",
                "service_type": "agent",
                "capabilities": ["account.summary"],
                "protocols": [
                    {
                        "type": "http",
                        "auth": "oauth2",
                        "endpoint": "https://bank-a.example/agents/account-summary",
                    }
                ],
                "price": None,
            },
        ),
    ]

    agents: list[dict[str, Any]] = []
    for org, spec in specs:
        agent_id = ids.new_id("agt")
        manifest = _manifest(org_id=org["org_id"], agent_id=agent_id, **spec)
        published = registry.publish_manifest(org["org_id"], manifest)
        agents.append(
            {
                "org_id": org["org_id"],
                "org_name": org.get("name", ""),
                "agent_id": agent_id,
                "display_name": spec["display_name"],
                "agent_ref": published.get("agent_ref"),
                "digest": published.get("digest"),
            }
        )

    result = {
        "orgs": [bank_a, bank_b],
        "agents": agents,
    }

    if not quiet:
        print(f"Seeded {registry.db_path if hasattr(registry, 'db_path') else 'database'}")
        for org in (bank_a, bank_b):
            print(
                f"  {org.get('name', '?'):<8} {org['org_id']}  token={org.get('token', '(not returned)')}"
            )
        for agent in agents:
            print(
                f"  {agent['org_name']:<8} {agent['display_name']}: "
                f"{agent['agent_ref']}  {agent['digest']}"
            )
    return result


def cmd_init(args: argparse.Namespace) -> int:
    with _open(args.db) as registry:
        kid = _ensure_root_key(registry)
    if args.json:
        _print_json({"db": args.db, "root_key": kid})
    elif kid is None:
        print(f"{args.db}: root key already exists")
    else:
        print(f"initialized {args.db}")
        print(f"root key: {kid}")
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    with _open(args.db) as registry:
        result = _seed(registry, quiet=args.json)
    if args.json:
        _print_json(result)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    issuer = os.environ.get("AFDNS_ISSUER", "https://afdns.local")
    with _open(args.db, issuer=issuer) as registry:
        app = create_combined_app(registry, host=args.host)
        print(f"afDNS {__version__} on http://{args.host}:{args.port} (issuer {issuer}; MCP at /mcp/, JWKS at /.well-known/afdns/jwks.json)")
        uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from .mcp_server import create_mcp

    with _open(args.db) as registry:
        default_org = args.org
        if default_org:
            registry.get_org(default_org)
        else:
            token = os.environ.get("AFDNS_TOKEN")
            if not token:
                print("error: --org or AFDNS_TOKEN is required for stdio MCP", file=sys.stderr)
                return 2
            default_org = registry.resolve_token(token)
        create_mcp(registry, default_org=default_org).run("stdio")
    return 0


def _org_by_name(registry: Registry, name: str) -> dict[str, Any] | None:
    for org in registry.list_orgs():
        if (org.get("name") or org.get("display_name")) == name:
            return org
    return None


def cmd_demo(args: argparse.Namespace) -> int:
    steps: list[dict[str, Any]] = []

    def record(step: str, **fields: Any) -> None:
        steps.append({"step": step, **fields})
        if args.json:
            return
        print(f"{len(steps)}. {step}")
        for key, value in fields.items():
            if key == "grant":
                print(f"   grant: {value}")
            elif isinstance(value, (dict, list)):
                print(f"   {key}: {json.dumps(value, sort_keys=True)}")
            else:
                print(f"   {key}: {value}")

    with _open(args.db) as registry:
        buyer = _org_by_name(registry, "Bank A")
        seller = _org_by_name(registry, "Bank B")
        if buyer is None or seller is None:
            if registry.list_orgs():
                print("error: demo needs Bank A and Bank B; run `afdns seed`", file=sys.stderr)
                return 1
            if not args.json:
                print("No organizations found; seeding first.")
            _seed(registry, quiet=args.json)
            buyer = _org_by_name(registry, "Bank A")
            seller = _org_by_name(registry, "Bank B")
        assert buyer is not None and seller is not None
        buyer_id = buyer["org_id"]
        seller_id = seller["org_id"]

        found = registry.search_agents(
            viewer_org=buyer_id, capability="dispute.resolve", limit=1
        )
        items = found.get("items", [])
        if not items:
            print("error: no dispute agent found; run `afdns seed`", file=sys.stderr)
            return 1
        summary = items[0]
        record(
            "search",
            query="capability=dispute.resolve",
            agent_ref=summary["agent_ref"],
            display_name=summary["display_name"],
        )

        resolved = registry.resolve_agent(summary["agent_ref"], viewer_org=buyer_id)
        envelope = resolved["manifest"]
        manifest = envelope.get("manifest", envelope)
        record(
            "resolve",
            agent_ref=resolved["agent_ref"],
            digest=resolved["digest"],
            revocation_status=resolved.get("revocation_status"),
        )

        scopes = [
            capability["id"]
            for capability in manifest.get("capabilities", [])
            if isinstance(capability, dict) and capability.get("id")
        ] or ["dispute.resolve"]
        price = manifest.get("price") or {"unit": "UAP", "amount": 0, "mode": "per_call"}
        price_ack = {key: price[key] for key in ("unit", "amount", "mode")}
        record("agent terms", scopes=scopes, price=price_ack)

        memo = registry.request_connection(
            buyer_id,
            seller_org_id=seller_id,
            seller_agent_id=summary["agent_id"],
            purpose="resolve a disputed card transaction",
            scopes=scopes,
            data_classes=["transaction_id"],
            requested_ttl_seconds=3600,
            max_calls=100,
            price_ack=price_ack,
            approval="human",
        )
        memo_id = memo["memo_id"]
        record("memo created", memo_id=memo_id, state=memo.get("state"))

        memo = registry.get_memo(buyer_id, memo_id)
        record("buyer reads memo", memo_id=memo_id, state=memo.get("state"))

        memo = registry.respond_to_memo(
            seller_id, memo_id, action="accept", approved_ttl_seconds=3600
        )
        record("seller accepts", memo_id=memo_id, state=memo.get("state"))

        issued = registry.issue_grant(
            buyer_id, memo_id=memo_id, cnf={"jkt": ids.new_id("jkt")}
        )
        record(
            "grant issued",
            grant_id=issued["grant_id"],
            expires_at=issued["expires_at"],
            grant=issued["grant"],
        )

        verified = registry.verify_grant(
            issued["grant"],
            expected_audience=seller_id,
            expected_agent_id=summary["agent_id"],
            viewer_org=seller_id,
        )
        record(
            "seller verifies grant",
            status=verified.get("status"),
            revocation_version=verified.get("revocation_version"),
        )

        revoked = registry.revoke_grant(
            buyer_id, issued["grant_id"], reason_code="buyer_revoked"
        )
        record("buyer revokes grant", **(revoked if isinstance(revoked, dict) else {}))

        try:
            after = registry.verify_grant(
                issued["grant"],
                expected_audience=seller_id,
                expected_agent_id=summary["agent_id"],
                viewer_org=seller_id,
            )
            after_status = after.get("status", "unknown")
        except AfdnsError as exc:
            after_status = exc.code
        record("seller verifies after revocation", status=after_status)

        revocations = registry.revocation_list()
        record(
            "revocation list",
            version=revocations.get("version"),
            entries=len(revocations.get("entries", [])),
        )

    if args.json:
        _print_json({"steps": steps})
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    data = json.loads(Path(args.manifest).read_text())
    manifest = data.get("manifest", data) if isinstance(data, dict) else data
    with _open(args.db) as registry:
        result = registry.publish_manifest(args.org, manifest)
    if args.json:
        _print_json(result)
    else:
        print(f"agent_ref: {result.get('agent_ref')}")
        print(f"digest:    {result.get('digest')}")
    return 0


def _format_price(price: Any) -> str:
    if not isinstance(price, dict):
        return "-"
    return f"{price.get('amount')} {price.get('unit')} {price.get('mode')}"


def cmd_search(args: argparse.Namespace) -> int:
    with _open(args.db) as registry:
        result = registry.search_agents(query=args.query, limit=args.limit)
    if args.json:
        _print_json(result)
        return 0
    items = result.get("items", [])
    if not items:
        print("no agents found")
        return 0
    for item in items:
        print(f"{item['agent_ref']}")
        print(
            f"  {item['display_name']}  protocols={','.join(item.get('protocols', []))}"
            f"  price={_format_price(item.get('price'))}"
        )
        print(f"  digest={item.get('digest')}")
    if result.get("has_more"):
        print(f"next_cursor: {result.get('next_cursor')}")
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    with _open(args.db) as registry:
        result = registry.resolve_agent(args.agent_ref)
    if args.json:
        _print_json(result)
        return 0
    envelope = result.get("manifest", {})
    manifest = envelope.get("manifest", envelope) if isinstance(envelope, dict) else {}
    print(f"agent_ref:         {result.get('agent_ref')}")
    print(f"digest:            {result.get('digest')}")
    print(f"revocation_status: {result.get('revocation_status')}")
    print(f"resolved_at:       {result.get('resolved_at')}")
    print(f"display_name:      {manifest.get('display_name')}")
    print(
        "protocols:         "
        + ",".join(p.get("type", "?") for p in manifest.get("protocols", []))
    )
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="afdns", description="afDNS reference control plane"
    )
    parser.add_argument("--version", action="version", version=f"afdns {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, func: Any, help_text: str) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_text)
        sp.add_argument("--db", required=True, help="SQLite database path")
        sp.set_defaults(func=func)
        return sp

    sp = command("init", cmd_init, "create the database and root key")
    sp.add_argument("--json", action="store_true")

    sp = command("seed", cmd_seed, "create two orgs and three demo agents")
    sp.add_argument("--json", action="store_true")

    sp = command("serve", cmd_serve, "serve HTTP and MCP")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8080)

    sp = command("mcp", cmd_mcp, "run the MCP server over stdio")
    sp.add_argument("--org", help="default organization id")

    sp = command("demo", cmd_demo, "run the full search/memo/grant flow")
    sp.add_argument("--json", action="store_true")

    sp = command("publish", cmd_publish, "publish a manifest from a JSON file")
    sp.add_argument("--org", required=True, help="publishing organization id")
    sp.add_argument("--manifest", required=True, help="path to manifest JSON")
    sp.add_argument("--json", action="store_true")

    sp = command("search", cmd_search, "search indexed agents")
    sp.add_argument("--query", required=True)
    sp.add_argument("--limit", type=int, default=20)
    sp.add_argument("--json", action="store_true")

    sp = command("resolve", cmd_resolve, "resolve an agent reference")
    sp.add_argument("--agent-ref", required=True)
    sp.add_argument("--json", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except AfdnsError as exc:
        print(f"error: {exc.code}: {exc.message}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
