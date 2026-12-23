#!/bin/bash
# portal.sh <work dir> [stop]  -- (re)start the BioCognia portal locally: biocognia-platform's
# bioc-core Worker under `wrangler dev` on 127.0.0.1:8799, with a fresh local D1 in
# <work>/portal-state (schema.sql) and the repo's dev secrets (.dev.vars.example's values,
# passed as --var: nothing is written into the platform checkout). Nothing is deployed and
# nothing leaves this machine. Then portal_seed.py seeds the demo account (portal.json).
# BIOCOGNIA_PLATFORM = the biocognia-platform checkout (default: beside plexora).
# PLEXORA_PYTHON = the plexora environment's python (for portal_seed.py).
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
SRC=${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}
P=${BIOCOGNIA_PLATFORM:-$(dirname "$SRC")/biocognia-platform}; CORE=$P/workers/core
stop() {
  [ -f "$W/portal.pid" ] && { pkill -P "$(cat "$W/portal.pid")" 2>/dev/null || true; kill "$(cat "$W/portal.pid")" 2>/dev/null || true; rm -f "$W/portal.pid"; }
  for i in $(seq 20); do lsof -tiTCP:8799 -sTCP:LISTEN >/dev/null 2>&1 || break; sleep 0.5; done
  # wrangler's workerd child can outlive its parent: only ours listens on 8799
  for pid in $(lsof -tiTCP:8799 -sTCP:LISTEN 2>/dev/null); do ps -o command= -p "$pid" | grep -q workerd && kill "$pid"; done
  return 0
}
stop
[ "${2:-}" = stop ] && exit 0
rm -rf "$W/portal-state"; mkdir -p "$W/portal-state"
export WRANGLER_SEND_METRICS=false
(cd "$CORE" && npx wrangler d1 execute biocognia --local --persist-to "$W/portal-state" --file=schema.sql >/dev/null)
V=()
for kv in ACTIVE_KID:bct SIGNING_KEY_BCT:AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8 FP_PEPPER:dev-fp-pepper \
          IP_HASH_KEY:dev-ip-pepper ADMIN_TOKEN:dev-admin SESSION_KEY:dev-session-key \
          KEY_VAULT_KEY:AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8= ENVIRONMENT:development INTERNAL_SECRET:dev-internal \
          API_BASE_URL:http://127.0.0.1:8799 PORTAL_BASE_URL:http://127.0.0.1:8799 LANDING_BASE_URL:http://127.0.0.1:8799 \
          ADMIN_BASE_URL:http://127.0.0.1:8799 AI_BASE_URL:http://127.0.0.1:9; do V+=(--var "$kv"); done
# --local-upstream: wrangler would otherwise hand the Worker the first route's host
# (api.biocognia.com), which it redirects to https
(cd "$CORE" && nohup npx wrangler dev --port 8799 --ip 127.0.0.1 --local-upstream 127.0.0.1:8799 \
   --persist-to "$W/portal-state" "${V[@]}" > "$W/portal.log" 2>&1 & echo $! > "$W/portal.pid")
for i in $(seq 90); do curl -sf -o /dev/null http://127.0.0.1:8799/portal/login && break; sleep 1; done
curl -sf -o /dev/null http://127.0.0.1:8799/portal/login || { tail -20 "$W/portal.log"; exit 1; }
BIOCOGNIA_PLATFORM="$P" PYTHONPATH="$SRC" "${PLEXORA_PYTHON:-python}" "$X/portal_seed.py" "$W"
