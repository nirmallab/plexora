#!/bin/bash
# Rebuild the Plexora Figure Builder video from scratch.
#
#   build.sh <work dir> [--final] [--scenes-only | --apps-only | --from <take>] [--no-data]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh +
# tts.py, af_heart at 0.95) into <work>/vo, again whenever the script is newer than
# the voice. Storyboards place the lines.
#
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# The app takes always run in order on a fresh server and a freshly made project: each
# one starts from what the one before it made (captures 1-3, then 4 and the figure take
# 30 creates, which takes 50-80 open). They change state, so a take that fails stops the
# build rather than being recorded again over what it already did. --scenes-only
# re-renders the opening and closing scenes and re-joins; --apps-only keeps them.
# --no-data keeps <work>/src as it is. --from <take> resumes a stopped build: the data
# root is kept as the takes before it left it, and only that take and the ones after it
# are recorded (then the join). The result scene (90) shows the page the app's exporter
# writes for the figure (prep.mjs page), so it is recorded after the app takes.
#
# Needs (README.md): PLEXORA_DEMO_ORION (the Orion bundle), PLEXORA_PYTHON (the plexora
# environment's python); optionally PLEXORA_SRC
# (checkout to film; default this repo), PLEXORA_DEMO_DIR, PV_PORT (default 8794),
# PV_DATA_ROOT (the data root the app writes; default /Users/Shared/PlexoraProjects --
# emptied on every build).
# Output: <work>/Plexora-Figure-Builder-1080p.mp4 (+ -720p.mp4, .vtt).
set -euo pipefail
W=$(mkdir -p "$1" && cd "$1" && pwd); shift
X=$(cd "$(dirname "$0")" && pwd); KIT=$X/../../kit
DSF=1; PREV=15; APPS=1; SCENES=1; DATA=1; FROM=""
while [ $# -gt 0 ]; do case $1 in
  --final) DSF=3; PREV=30 ;;
  --scenes-only) APPS=0 ;;
  --apps-only) SCENES=0 ;;
  --from) FROM=$2; SCENES=0; DATA=0; shift ;;
  --no-data) DATA=0 ;;
esac; shift; done
PY=${PLEXORA_PYTHON:-python}; APP=http://127.0.0.1:${PV_PORT:-8794}
export PV_DATA_ROOT=${PV_DATA_ROOT:-/Users/Shared/PlexoraProjects}

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/        # run from the work dir, where playwright is
trap '[ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")" 2>/dev/null || true' EXIT

# --- data and the scene assets made from it
[ $DATA = 1 ] && bash "$X/build_demo_data.sh" "$W"
"$PY" "$X/scenes/make_assets.py" "$W/src" "$W/scenes-assets" \
  "${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}/plexora/client/src/img/logo.svg"
mkdir -p "$W/scenes"; ln -sf "$X/scenes/scenes.html" "$W/scenes/scenes.html"

rec1() {   # one recording of a take; its full output goes to takes/<take>.log
  bash "$X/stage_take.sh" "$W" "$1"
  rm -f "$W/takes/$1/out/$1-1080p.mp4"   # an earlier run's video must not pass for this one
  (cd "$W" && node record.mjs --config "takes/$1/video.json" --dsf $DSF --preview $PREV) > "$W/takes/$1.log" 2>&1 || true
  grep -E "held|done|Error|PAGEERR|not settled" "$W/takes/$1.log" || true
  [ -f "$W/takes/$1/out/$1-1080p.mp4" ]
}
rec() {   # rec <take>: once; a state-changing take is never recorded twice
  # take 75 opens where Open Viewer lands: with the note the canvas leaves for panel C
  if [ "$1" = 75-viewer ]; then export PV_PENDING=$(cd "$W" && node prep.mjs pending "$PV_FIG" C); else unset PV_PENDING; fi
  rec1 "$1" || { echo "take $1 failed (takes/$1.log)"; exit 1; }
}
recs() {  # recs <scene take>: a scene changes nothing, so a failure is recorded once more
  rec1 "$1" || { echo "take $1: once more"; rec1 "$1"; } || { echo "take $1 failed (takes/$1.log)"; exit 1; }
}

# --- the narration
if [ ! -s "$W/vo/vo/durations.json" ] || [ "$X/vo_script.json" -nt "$W/vo/vo/durations.json" ]; then
  mkdir -p "$W/vo"; cp "$KIT/audio_setup.sh" "$KIT/tts.py" "$W/vo/"; cp "$X/vo_script.json" "$W/vo/"
  [ -x "$W/vo/tts-venv/bin/python" ] || (cd "$W/vo" && PY="$PY" bash audio_setup.sh >/dev/null)
  (cd "$W/vo" && tts-venv/bin/python tts.py af_heart 0.95 | tail -1)
fi

# --- the motion-graphics scenes (no server)
[ $SCENES = 1 ] && { recs 00-intro; recs 190-end; }

# --- the app: a fresh data root and the project, made the way a user makes it
# (Browse -> image -> Open; then the mask and cell table on the edit page).
APPV=(10-capture 20-fields 30-again)
APPC=(50-arrange 60-label 70-annotate 72-adjust 74-open 75-viewer 76-back 80-export)
prep() { (cd "$W" && node prep.mjs "$@"); }
canvas() {   # the figure take 30 made, for the canvas takes
  export PV_FIG=$(prep figure | head -1); echo "figure $PV_FIG"
}
result() {   # the exported page, then the scene that shows it
  prep page "$PV_FIG" "$W/scenes-assets"; recs 90-result
}
if [ $APPS = 1 ] && [ -z "$FROM" ]; then
  bash "$X/reset_demo.sh" "$W"; bash "$X/serve.sh" "$W" fig
  prep open Sample_01; prep attach Sample_01; prep cex "$APP/sample_01"; prep warm "$APP/sample_01"
  for t in "${APPV[@]}"; do rec "$t"; done
  canvas
  for t in "${APPC[@]}"; do rec "$t"; done
  result
elif [ -n "$FROM" ]; then
  PV_KEEP_DATA=1 bash "$X/serve.sh" "$W" fig
  on=0
  for t in "${APPV[@]}" "${APPC[@]}" 90-result; do
    [ "$t" = "$FROM" ] && on=1
    [ $on = 1 ] || continue
    case $t in
      50-arrange|60-label|70-annotate|72-adjust|74-open|75-viewer|76-back|80-export) [ -n "${PV_FIG:-}" ] || canvas; rec "$t" ;;
      90-result) [ -n "${PV_FIG:-}" ] || canvas; result ;;
      *) rec "$t" ;;
    esac
  done
  [ $on = 1 ] || { echo "no take $FROM"; exit 1; }
fi

# --- QA and join
for t in "$W"/takes/*/out/*.frames.jsonl; do "$PY" "$W/check_frames.py" "$t" | tail -1; done
J() { (cd "$W" && "$PY" "$X/join.py" "$W" "$W/$1-1080p.mp4" --takes "$2" --preview "$W/$1-720p.mp4" --vo "$W/vo"); }
J Plexora-Figure-Builder "00-intro,$(IFS=,; echo "${APPV[*]}"),$(IFS=,; echo "${APPC[*]}"),90-result,190-end"
