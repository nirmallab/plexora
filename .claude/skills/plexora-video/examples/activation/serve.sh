#!/bin/bash
# serve.sh <work dir>  (activation video) -- (re)start the scratch Plexora on :$PV_PORT
# (default 8791), unlicensed:
#   - HOME is <work>/home, emptied each time, and BIOCOGNIA_DIR is NOT passed, so the
#     BioCognia licence store (platformdirs: $HOME/Library/Application Support/biocognia)
#     is the scratch one. Plexora's licence and SCIMAP Pro's live there side by side
#     (plexora/license.json, scimappro/license.json): both start unlicensed and the
#     real ones on this Mac are never read or written.
#   - BIOCOGNIA_SERVER points at a dead loopback port, so nothing this server does can
#     reach the real licence platform. Every licence change on screen comes from
#     stubs.mjs (browser routes), never from the server.
#   - no PLEXORA_DATA_PATH or PLEXORA_LIBRARY_PATH: the data root is the default one under the
#     scratch HOME, as on a fresh install, so Settings opens on its Data panel without the
#     "set by the environment" notes. stubs.mjs shows the scratch HOME as /Users/alex.
#   - no token.
# PLEXORA_SRC = the plexora checkout to run (default: the repo holding this script).
# PLEXORA_PYTHON = the plexora environment's python.
set -euo pipefail
W=$1; X=$(cd "$(dirname "$0")" && pwd)
SRC=${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}; B=$(dirname "$SRC")
PY=${PLEXORA_PYTHON:-python}; PORT=${PV_PORT:-8791}
[ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")" 2>/dev/null && sleep 1 || true
rm -rf "$W/home"; DR="$W/home/Library/Application Support/plexora"; mkdir -p "$DR"
# What the platform's public GET /v1/features says today (plexora/licensing/switches.py):
# Plexora 3D and Video Studio held back from every licence (capture.py writes the same).
# PLEXORA_FEATURES_URL=off keeps it from asking.
echo '{"at": '"$(date +%s)"', "products": {"plexora": {"off": ["plugin:video_studio", "volume"], "trial": true}}}' > "$DR/licence_switches.json"
cd "$SRC"
env -u BIOCOGNIA_DIR -u BIOCOGNIA_TOKEN -u PLEXORA_LICENSE_FILE -u SCIMAPPRO_LICENSE_FILE \
  -u PLEXORA_DATA_PATH -u PLEXORA_LIBRARY_PATH \
  HOME="$W/home" PLEXORA_FEATURES_URL=off BIOCOGNIA_SERVER="http://127.0.0.1:9" \
  PYTHONPATH="$SRC:$B/spatialagents/src:$B/spatialbridge/src:$B/biocognia-markers/src:$B/biocognia-intelligence/src" \
  nohup "$PY" -m plexora --port "$PORT" --no-browser --no-token > "$W/server.log" 2>&1 &
echo $! > "$W/server.pid"
for i in $(seq 300); do curl -sf -o /dev/null http://127.0.0.1:$PORT/ && { echo "server up"; exit 0; }; sleep 1; done
echo "server failed"; tail -30 "$W/server.log"; exit 1
