#!/bin/bash
# Rebuild the Plexora ROI video from scratch.
#
#   build.sh <work dir> [--final] [--scenes-only | --apps-only | --from <take>] [--no-data]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh +
# tts.py, af_heart at 0.95) into <work>/vo, again whenever the script is newer than
# the voice. Storyboards place the lines.
#
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# The app takes always run in order on a fresh server and a freshly made project: each
# one starts from what the one before it drew. --scenes-only re-renders the three
# motion-graphics scenes and re-joins; --apps-only keeps the scenes already rendered.
# --no-data keeps <work>/src as it is. A take that fails is recorded once more.
# --from <take> resumes a stopped build: the data root is kept as the takes before it
# left it, and only that take and the ones after it are recorded (then the join).
#
# Needs (README.md): PLEXORA_DEMO_ORION (the Orion bundle), QUPATH (the QuPath
# executable, for the demo file), PLEXORA_PYTHON (the plexora environment's python),
# PLEXORA_SEGMENT_MODEL_DIR (magic select's model folder); optionally PLEXORA_SRC
# (checkout to film; default this repo), PLEXORA_DEMO_DIR, PV_PORT (default 8794),
# PV_DATA_ROOT (the data root the app writes, which Map to cells names on screen;
# default /Users/Shared/PlexoraProjects -- emptied on every build).
# Output: <work>/Plexora-ROIs-1080p.mp4 (+ -720p.mp4, .vtt), and each part on its own:
# Plexora-ROIs-Part1-*, Plexora-ROIs-Part2-*.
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
rec() {   # rec <take>: a first open of a fresh server can outlast the recorder's wait, so twice
  rec1 "$1" || { echo "take $1: once more"; rec1 "$1"; } || { echo "take $1 failed (takes/$1.log)"; exit 1; }
}

# --- the narration
if [ ! -s "$W/vo/vo/durations.json" ] || [ "$X/vo_script.json" -nt "$W/vo/vo/durations.json" ]; then
  mkdir -p "$W/vo"; cp "$KIT/audio_setup.sh" "$KIT/tts.py" "$W/vo/"; cp "$X/vo_script.json" "$W/vo/"
  [ -x "$W/vo/tts-venv/bin/python" ] || (cd "$W/vo" && PY="$PY" bash audio_setup.sh >/dev/null)
  (cd "$W/vo" && tts-venv/bin/python tts.py af_heart 0.95 | tail -1)
fi

# --- the motion-graphics scenes (no server)
[ $SCENES = 1 ] && { rec 00-part1; rec 100-part2; rec 190-end; }

# --- the app: a fresh data root and the project, made the way a user makes it
# (Browse -> image -> Open; then the mask and cell table on the edit page)
PART1=(10-open 20-categories 30-shapes 40-edit)
PART2=(110-magic 120-extend 130-export 140-qupath 150-cells)
prep() { (cd "$W" && node prep.mjs "$@"); }
if [ $APPS = 1 ] && [ -z "$FROM" ]; then
  bash "$X/reset_demo.sh" "$W"; bash "$X/serve.sh" "$W" roi
  prep open Sample_01; prep attach Sample_01; prep warm "$APP/sample_01"
  for t in "${PART1[@]}"; do rec "$t"; done
  prep magic Sample_01                       # after take 10: it films the ROI tool's first open
  for t in "${PART2[@]}"; do rec "$t"; done
elif [ -n "$FROM" ]; then
  PV_KEEP_DATA=1 bash "$X/serve.sh" "$W" roi
  on=0
  for t in "${PART1[@]}" "${PART2[@]}"; do
    [ "$t" = "$FROM" ] && { on=1; [[ " ${PART2[*]} " == *" $t "* ]] && prep magic Sample_01; }
    [ $on = 1 ] && rec "$t"
  done
  [ $on = 1 ] || { echo "no take $FROM"; exit 1; }
fi

# --- QA and join: Part 1, Part 2, and the whole
for t in "$W"/takes/*/out/*.frames.jsonl; do "$PY" "$W/check_frames.py" "$t" | tail -1; done
J() { (cd "$W" && "$PY" "$X/join.py" "$W" "$W/$1-1080p.mp4" --takes "$2" --preview "$W/$1-720p.mp4" --vo "$W/vo"); }
P1="00-part1,$(IFS=,; echo "${PART1[*]}")"; P2="100-part2,$(IFS=,; echo "${PART2[*]}"),190-end"
J Plexora-ROIs-Part1 "$P1"
J Plexora-ROIs-Part2 "$P2"
J Plexora-ROIs "$P1,$P2"
