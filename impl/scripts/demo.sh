#!/usr/bin/env bash
# End-to-end afDNS demo over HTTP.
#
# Creates a throwaway SQLite database, seeds Bank A and Bank B, starts the dev
# registry on 127.0.0.1:8080, then runs:
#   search -> resolve -> request memo -> accept -> issue grant -> introspect -> revoke
#
# Requires: bash, curl, python3.
# The seed output must expose one token per organization; if parsing fails, set
# BANK_A_TOKEN and BANK_B_TOKEN in the environment and rerun.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${PORT:-8080}"
BASE_URL="http://127.0.0.1:${PORT}"
DB_DIR="$(mktemp -d)"
DB="$DB_DIR/afdns.db"
SERVER_LOG="$DB_DIR/server.log"
SERVER_PID=""

if [ -n "${AFDNS_BIN:-}" ]; then
  :
elif [ -x "$ROOT/.venv/bin/afdns" ]; then
  AFDNS_BIN="$ROOT/.venv/bin/afdns"
elif command -v afdns >/dev/null 2>&1; then
  AFDNS_BIN="$(command -v afdns)"
else
  echo "afdns not found. Install it or set AFDNS_BIN." >&2
  echo "  uv venv && uv pip install -e '.[dev]'" >&2
  exit 1
fi

if [ -x "$ROOT/.venv/bin/python" ]; then
  PYTHON="$ROOT/.venv/bin/python"
else
  PYTHON="${PYTHON:-python3}"
fi

command -v curl >/dev/null 2>&1 || { echo "curl is required" >&2; exit 1; }

cleanup() {
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  rm -rf "$DB_DIR"
}
trap cleanup EXIT

step() { printf '\n== %s ==\n' "$*"; }
note() { printf '   %s\n' "$*"; }

json_pretty() {
  if command -v jq >/dev/null 2>&1; then
    jq .
  else
    "$PYTHON" -m json.tool
  fi
}

json_get() {
  local expr="$1"
  if command -v jq >/dev/null 2>&1; then
    jq -r "$expr"
  else
    "$PYTHON" -c '
import json, sys
def get(value, path):
    for part in path.strip(".").split("."):
        while "[" in part:
            key, rest = part.split("[", 1)
            if key:
                value = value[key]
            index, part = rest.split("]", 1)
            value = value[int(index)]
            part = part.lstrip(".")
        if part:
            value = value[part]
    return value
value = get(json.load(sys.stdin), sys.argv[1])
print(value if isinstance(value, str) else json.dumps(value))
' "$expr"
  fi
}

api() {
  local method="$1" path="$2" token="$3" data="${4:-}"
  local body="$DB_DIR/api-response.json"
  local status
  local args=(-sS -o "$body" -w '%{http_code}' -X "$method" "$BASE_URL$path" \
    -H "Authorization: Bearer $token")
  if [ -n "$data" ]; then
    args+=(-H "Content-Type: application/json" -d "$data")
  fi
  status="$(curl "${args[@]}")"
  if [ "$status" -lt 200 ] || [ "$status" -ge 300 ]; then
    printf 'HTTP %s from %s %s\n' "$status" "$method" "$path" >&2
    cat "$body" >&2
    rm -f "$body"
    exit 1
  fi
  cat "$body"
  rm -f "$body"
}

step "init and seed a temporary database"
"$AFDNS_BIN" init --db "$DB"
SEED_LOG="$DB_DIR/seed.log"
"$AFDNS_BIN" seed --db "$DB" 2>&1 | tee "$SEED_LOG"

if [ -z "${BANK_A_TOKEN:-}" ] || [ -z "${BANK_B_TOKEN:-}" ]; then
  eval "$("$PYTHON" - "$SEED_LOG" <<'PY'
import json
import re
import shlex
import sys

text = open(sys.argv[1], encoding="utf-8").read()
found = []

def walk(obj, label=None):
    if isinstance(obj, dict):
        for key in ("name", "display_name", "org_name", "org_id"):
            if isinstance(obj.get(key), str):
                label = obj[key]
        for key, value in obj.items():
            if key in ("token", "access_token", "bearer_token", "bearer") and isinstance(value, str):
                found.append((label or "", value))
            else:
                walk(value, label)
    elif isinstance(obj, list):
        for item in obj:
            walk(item, label)

try:
    parsed = json.loads(text)
except ValueError:
    parsed = None
if parsed is not None:
    walk(parsed)

bank_a = bank_b = None
for label, token in found:
    low = label.lower()
    if "bank a" in low and bank_a is None:
        bank_a = token
    if "bank b" in low and bank_b is None:
        bank_b = token

# Fall back to labeled text lines, then to document order.
if bank_a is None or bank_b is None:
    skip = ("org_", "agt_", "memo_", "grt_", "rev_", "evt_", "ent_", "urn:", "sha256:")
    inline = []
    for line in text.splitlines():
        low = line.lower()
        values = [
            value for value in re.findall(r"[A-Za-z0-9][A-Za-z0-9._~+/-]{15,}={0,2}", line)
            if not value.startswith(skip) and "://" not in value and "/" not in value
        ]
        if not values:
            continue
        if "bank a" in low and bank_a is None:
            bank_a = values[-1]
        elif "bank b" in low and bank_b is None:
            bank_b = values[-1]
        inline.extend(values)
    remaining = [value for value in dict.fromkeys(inline) if value not in (bank_a, bank_b)]
    if bank_a is None and remaining:
        bank_a = remaining.pop(0)
    if bank_b is None and remaining:
        bank_b = remaining.pop(0)

if not bank_a or not bank_b:
    print("could not find both organization tokens in the seed output", file=sys.stderr)
    print("rerun with BANK_A_TOKEN=... BANK_B_TOKEN=... set", file=sys.stderr)
    sys.exit(1)

print("BANK_A_TOKEN=" + shlex.quote(bank_a))
print("BANK_B_TOKEN=" + shlex.quote(bank_b))
PY
)"
fi

step "start afdns serve on $BASE_URL"
"$AFDNS_BIN" serve --db "$DB" --host 127.0.0.1 --port "$PORT" >"$SERVER_LOG" 2>&1 &
SERVER_PID=$!

ready=0
for _ in $(seq 1 300); do
  if curl -fsS "$BASE_URL/healthz" >/dev/null 2>&1; then
    ready=1
    break
  fi
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    echo "server exited during startup:" >&2
    cat "$SERVER_LOG" >&2
    exit 1
  fi
  sleep 0.2
done
if [ "$ready" -ne 1 ]; then
  echo "server did not become ready at $BASE_URL/healthz" >&2
  cat "$SERVER_LOG" >&2
  exit 1
fi
note "healthz ok"

step "search: agents that declare dispute.resolve"
SEARCH="$(api GET "/v1/agents?capability=dispute.resolve&limit=20" "$BANK_A_TOKEN")"
printf '%s\n' "$SEARCH" | json_pretty
SELLER_ORG="$(printf '%s' "$SEARCH" | json_get '.items[0].org_id')"
SELLER_AGENT="$(printf '%s' "$SEARCH" | json_get '.items[0].agent_id')"
if [ -z "$SELLER_ORG" ] || [ "$SELLER_ORG" = "null" ] || [ -z "$SELLER_AGENT" ] || [ "$SELLER_AGENT" = "null" ]; then
  echo "search returned no dispute agent" >&2
  exit 1
fi

step "resolve: $SELLER_ORG / $SELLER_AGENT"
RESOLVE="$(api GET "/v1/agents/$SELLER_ORG/$SELLER_AGENT" "$BANK_A_TOKEN")"
printf '%s\n' "$RESOLVE" | json_pretty
note "digest: $(printf '%s' "$RESOLVE" | json_get '.digest')"

step "request a connection memo as Bank A"
MEMO_BODY=$(cat <<JSON
{
  "seller_org_id": "$SELLER_ORG",
  "seller_agent_id": "$SELLER_AGENT",
  "purpose": "resolve a disputed card transaction",
  "scopes": ["dispute.resolve"],
  "data_classes": ["transaction_id", "customer_reference"],
  "requested_ttl_seconds": 3600,
  "max_calls": 100,
  "price_ack": {"unit": "UAP", "amount": 12, "mode": "per_call"},
  "approval": "human"
}
JSON
)
MEMO="$(api POST "/v1/memos" "$BANK_A_TOKEN" "$MEMO_BODY")"
printf '%s\n' "$MEMO" | json_pretty
MEMO_ID="$(printf '%s' "$MEMO" | json_get '.memo_id')"

step "accept the memo as Bank B"
ACCEPT_BODY='{"action":"accept","approved_ttl_seconds":3600}'
ACCEPTED="$(api POST "/v1/memos/$MEMO_ID/respond" "$BANK_B_TOKEN" "$ACCEPT_BODY")"
printf '%s\n' "$ACCEPTED" | json_pretty

step "issue a grant as Bank A"
JKT="$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(32))')"
note "placeholder cnf.jkt; a real client proves possession of the matching DPoP key"
GRANT_BODY=$(cat <<JSON
{
  "memo_id": "$MEMO_ID",
  "requested_ttl_seconds": 3600,
  "cnf": {"jkt": "$JKT"}
}
JSON
)
GRANT_RESPONSE="$(api POST "/v1/grants" "$BANK_A_TOKEN" "$GRANT_BODY")"
printf '%s' "$GRANT_RESPONSE" | json_get '.claims' | json_pretty
GRANT="$(printf '%s' "$GRANT_RESPONSE" | json_get '.grant')"
GRANT_ID="$(printf '%s' "$GRANT_RESPONSE" | json_get '.claims.grant_id')"

step "introspect the grant as Bank B"
INTROSPECT_BODY="$(printf '{"grant":"%s"}' "$GRANT")"
INTROSPECTED="$(api POST "/v1/grants/introspect" "$BANK_B_TOKEN" "$INTROSPECT_BODY")"
printf '%s\n' "$INTROSPECTED" | json_pretty

step "revoke the grant as Bank A"
REVOKE_BODY='{"reason_code":"buyer_revoked"}'
REVOKED="$(api POST "/v1/grants/$GRANT_ID/revoke" "$BANK_A_TOKEN" "$REVOKE_BODY")"
printf '%s\n' "$REVOKED" | json_pretty

step "introspect again: the grant is revoked"
INTROSPECTED="$(api POST "/v1/grants/introspect" "$BANK_B_TOKEN" "$INTROSPECT_BODY")"
printf '%s\n' "$INTROSPECTED" | json_pretty

step "done"
note "server stopped; temporary database removed"
