#!/bin/bash
# serve.sh <work dir> -- (re)start the scratch Plexora on :$PV_PORT (default 8797).
#   - data root PV_DATA_ROOT (default /Users/Shared/PlexoraCompareProjects; paths
#     under it can be filmed, so no user name), emptied unless PV_KEEP_DATA=1
#   - HOME <work>/home (settings, the notebook chooser's memory), emptied with it
#   - licences: a COPY of the real biocognia config dir in <work>/lic, so SCIMAP Pro
#     is licensed and nothing the server does can write to the real licence files;
#     BIOCOGNIA_SERVER points at a dead port, so it never refreshes against the
#     platform (a refresh from a copy could rotate the real seat's token)
#   - no library, no token, no telemetry endpoint, no feature-switch fetch
# PV_SCIMAPPRO = a SCIMAP Pro to use instead of the installed one (a folder holding scimappro/), when the
# video films something the installed release does not have yet.
# PLEXORA_SRC = the checkout to run (default: the repo holding this script);
# PLEXORA_PYTHON = the plexora environment's python.
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
SRC=${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}; B=$(dirname "$SRC")
PY=${PLEXORA_PYTHON:-python}; PORT=${PV_PORT:-8797}
DR=${PV_DATA_ROOT:-/Users/Shared/PlexoraCompareProjects}
REAL=$("$PY" -c "from platformdirs import user_config_dir; print(user_config_dir('biocognia', 'nirmallab', roaming=False))")
gone() { local p; p=$(cat "$W/server.pid" 2>/dev/null) || return 0; kill "$p" 2>/dev/null || return 0; for _ in $(seq 60); do kill -0 "$p" 2>/dev/null || return 0; sleep 1; done; kill -9 "$p" 2>/dev/null || true; }   # the old server, until it has let go of the port
gone
if [ "${PV_KEEP_DATA:-0}" != 1 ]; then
  rm -rf "$DR" "$W/home" "$W/lic"; mkdir -p "$DR" "$W/home" "$W/lic"
  for p in plexora scimappro; do
    mkdir -p "$W/lic/$p"; cp "$REAL/$p/license.json" "$W/lic/$p/" 2>/dev/null || true
  done
  [ -f "$REAL/environment.json" ] && cp "$REAL/environment.json" "$W/lic/" || true
fi
cd "$SRC"
HOME="$W/home" BIOCOGNIA_DIR="$W/lic" BIOCOGNIA_SERVER=http://127.0.0.1:9 \
PLEXORA_FEATURES_URL=off PLEXORA_TELEMETRY=off PLEXORA_LIBRARY_PATH="" PLEXORA_DATA_PATH="$DR" \
PYTHONPATH="${PV_SCIMAPPRO:+$PV_SCIMAPPRO:}$SRC:$B/spatialagents/src:$B/spatialbridge/src:$B/biocognia-markers/src:$B/biocognia-intelligence/src" \
  nohup "$PY" -m plexora --port "$PORT" --no-browser --no-token > "$W/server.log" 2>&1 &
echo $! > "$W/server.pid"
for i in $(seq 300); do curl -sf -o /dev/null http://127.0.0.1:$PORT/ && { echo "server up on $PORT (pid $(cat "$W/server.pid"))"; exit 0; }; sleep 1; done
echo "server failed"; tail -30 "$W/server.log"; exit 1
