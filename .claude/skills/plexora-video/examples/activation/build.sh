#!/bin/bash
# Rebuild the "How to activate Plexora and SCIMAP Pro" video from scratch.
#
#   build.sh <work dir> [--final] [--scenes-only | --apps-only] [--only <take> ...]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh +
# tts.py, af_heart at 0.95) into <work>/vo, again whenever the script is newer than the
# voice. Storyboards place the lines.
#
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# What it runs, all on this machine (README.md):
#   capture.py     the real licence code against a stand-in platform: what the CLIs print,
#                  the payloads stubs.mjs serves, the device reports and .bioc files
#   mail_render.ts the two seat emails, by the platform's own email code
#   portal.sh      the BioCognia portal under `wrangler dev` (local D1), seeded with the demo
#                  account; restarted fresh before 52-licenses (no device on the seats)
#   serve.sh       a scratch, unlicensed Plexora on :8791 (scratch HOME, no BIOCOGNIA_DIR)
# --only re-records the named takes (the servers are started as needed), then re-joins.
#
# Needs: PLEXORA_PYTHON (the plexora environment's python, with scimappro installed);
# optionally PLEXORA_SRC (checkout to film; default this repo), BIOCOGNIA_PLATFORM (default
# beside it), PV_PORT (default 8791).
# Output: <work>/Plexora-Activation-1080p.mp4 (+ -720p.mp4, .vtt).
set -euo pipefail
W=$(mkdir -p "$1" && cd "$1" && pwd); shift
X=$(cd "$(dirname "$0")" && pwd); KIT=$X/../../kit
DSF=1; PREV=15; APPS=1; SCENES=1; ONLY=()
while [ $# -gt 0 ]; do case $1 in
  --final) DSF=3; PREV=30 ;;
  --scenes-only) APPS=0 ;;
  --apps-only) SCENES=0 ;;
  --only) shift; while [ $# -gt 0 ] && [[ $1 != --* ]]; do ONLY+=("$1"); shift; done; continue ;;
esac; shift; done
want() { [ ${#ONLY[@]} -eq 0 ] && return 0; for t in "${ONLY[@]}"; do [ "$t" = "$1" ] && return 0; done; return 1; }
PY=${PLEXORA_PYTHON:-python}; export PV_PORT=${PV_PORT:-8791}
SRC=${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}; B=$(dirname "$SRC")
PLAT=${BIOCOGNIA_PLATFORM:-$B/biocognia-platform}

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
# both servers stop however the build ends (a kill of one already stopped must not fail it)
trap '{ [ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")"; } 2>/dev/null || true; bash "$X/portal.sh" "$W" stop >/dev/null 2>&1 || true' EXIT

# --- what the real code says (CLI output, stub payloads, reports, .bioc files)
rm -rf "$W/capture"
PYTHONPATH="$SRC:$B/spatialagents/src:$B/spatialbridge/src:$B/biocognia-markers/src:$B/biocognia-intelligence/src" \
  "$PY" "$X/capture.py" "$W/capture" > "$W/capture.log" 2>&1 || { tail -20 "$W/capture.log"; exit 1; }
mkdir -p "$W/scenes-assets" "$W/scenes"
"$PY" - "$W" <<'PYEOF'
import json, pathlib, sys
w = pathlib.Path(sys.argv[1])
out = {p.stem: p.read_text() for p in sorted((w / "capture" / "cli").glob("*.txt"))}
(w / "scenes-assets" / "term-data.js").write_text("window.TERM = " + json.dumps(out) + ";\n")
PYEOF
# --- the seat emails, by the platform's own email code; the logos
"$PLAT/node_modules/.bin/esbuild" "$X/scenes/mail_render.ts" --bundle --platform=node --format=esm \
  --outfile="$W/mail_render.mjs" --log-level=warning
node "$W/mail_render.mjs" "$W/scenes-assets"
cp "$PLAT"/workers/core/public/biocognia-email-lockup-*.png "$SRC/plexora/client/src/img/logo.svg" "$W/scenes-assets/"
for f in scenes.html mail.html term.html; do ln -sf "$X/scenes/$f" "$W/scenes/$f"; done

rec1() {   # one recording of a take; its full output goes to takes/<take>.log
  bash "$X/stage_take.sh" "$W" "$1"
  rm -f "$W/takes/$1/out/$1-1080p.mp4"   # an earlier run's video must not pass for this one
  (cd "$W" && node record.mjs --config "takes/$1/video.json" --dsf $DSF --preview $PREV) > "$W/takes/$1.log" 2>&1 || true
  grep -E "held|done|Error|PAGEERR|not settled" "$W/takes/$1.log" || true
  [ -f "$W/takes/$1/out/$1-1080p.mp4" ]
}
rec() { want "$1" || return 0; rec1 "$1" || { echo "take $1: once more"; rec1 "$1"; } || { echo "take $1 failed (takes/$1.log)"; exit 1; }; }

# --- the narration
if [ ! -s "$W/vo/vo/durations.json" ] || [ "$X/vo_script.json" -nt "$W/vo/vo/durations.json" ]; then
  mkdir -p "$W/vo"; cp "$KIT/audio_setup.sh" "$KIT/tts.py" "$W/vo/"; cp "$X/vo_script.json" "$W/vo/"
  [ -x "$W/vo/tts-venv/bin/python" ] || (cd "$W/vo" && PY="$PY" bash audio_setup.sh >/dev/null)
  (cd "$W/vo" && tts-venv/bin/python tts.py af_heart 0.95 | tail -1)
fi

# --- the scenes (no server)
if [ $SCENES = 1 ]; then
  for t in 00-intro 10-email 22-email-scimap 40-cli 51-fingerprint 90-end; do rec "$t"; done
fi

# --- the app and the portal. Each app take starts from the licence state its video.json
# names (stubs.mjs); the portal takes act on the local portal for real.
if [ $APPS = 1 ]; then
  export PLEXORA_PYTHON="$PY"
  bash "$X/serve.sh" "$W"
  bash "$X/portal.sh" "$W"                    # the code Connect shows is portal.json's
  for t in 20-home 21-settings-key 23-settings-scimap; do rec "$t"; done
  # 30-33 show one device code and 32 approves it: they are recorded together, and again
  # all four on a fresh portal if one fails
  C=(30-connect 31-signin 32-approve 33-connected)
  if want 30-connect || want 31-signin || want 32-approve || want 33-connected; then
    chain() { for t in "${C[@]}"; do rec1 "$t" || return 1; done; }
    chain || { echo "30-33: once more, on a fresh portal"; bash "$X/portal.sh" "$W"; chain; } || { echo "30-33 failed"; exit 1; }
  fi
  rec 50-offline
  if want 52-licenses; then bash "$X/portal.sh" "$W"; fi   # fresh: no device on the seats yet
  for t in 52-licenses 53-install; do rec "$t"; done
  kill "$(cat "$W/server.pid")" 2>/dev/null || true; bash "$X/portal.sh" "$W" stop
fi

# --- QA and join
for t in "$W"/takes/*/out/*.frames.jsonl; do "$PY" "$W/check_frames.py" "$t" | tail -1; done
TAKES=00-intro,10-email,20-home,21-settings-key,22-email-scimap,23-settings-scimap,30-connect,31-signin,32-approve,33-connected,40-cli,50-offline,51-fingerprint,52-licenses,53-install,90-end
(cd "$W" && "$PY" "$X/join.py" "$W" "$W/Plexora-Activation-1080p.mp4" --takes "$TAKES" --preview "$W/Plexora-Activation-720p.mp4" --vo "$W/vo")
