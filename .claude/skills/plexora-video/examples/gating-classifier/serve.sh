#!/bin/bash
# serve.sh <work dir> <root name> -- (re)start the scratch Plexora on :$PORT with an
# empty data root <work>/data-<root> and HOME <work>/home-<root> (settings such as a
# default save folder live under HOME), the real licence dir, no library, no token.
# PLEXORA_SRC = the plexora checkout to run (default: the repo holding this script);
# its sibling packages (spatialagents, spatialbridge, biocognia-*) go on PYTHONPATH.
# PLEXORA_PYTHON = the plexora environment's python (default: python on PATH).
set -euo pipefail
W=$1; R=$2; X=$(cd "$(dirname "$0")" && pwd)
SRC=${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}; B=$(dirname "$SRC")
PY=${PLEXORA_PYTHON:-python}; PORT=${PV_PORT:-8792}
LIC=$("$PY" -c "from platformdirs import user_config_dir; print(user_config_dir('biocognia', 'nirmallab', roaming=False))")
[ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")" 2>/dev/null && sleep 1 || true
rm -rf "$W/data-$R" "$W/home-$R"; mkdir -p "$W/data-$R" "$W/home-$R"
cd "$SRC"
HOME="$W/home-$R" BIOCOGNIA_DIR="$LIC" PLEXORA_LIBRARY_PATH="" PLEXORA_DATA_PATH="$W/data-$R" \
PYTHONPATH="$SRC:$B/spatialagents/src:$B/spatialbridge/src:$B/biocognia-markers/src:$B/biocognia-intelligence/src" \
  nohup "$PY" -m plexora --port "$PORT" --no-browser --no-token > "$W/server-$R.log" 2>&1 &
echo $! > "$W/server.pid"
for i in $(seq 300); do curl -sf -o /dev/null http://127.0.0.1:$PORT/ && { echo "server up ($R)"; exit 0; }; sleep 1; done
echo "server failed"; tail -30 "$W/server-$R.log"; exit 1
