#!/bin/bash
# Rebuild the Plexora thresholding + single-cell classifier video from scratch.
#
#   build.sh <work dir> [--final] [--only <take> ...] [--no-data]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh +
# tts.py, af_heart at 0.95) into <work>/vo, again whenever the script is newer than
# the voice. Storyboards place the lines.
#
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# --only: re-render just these takes, then re-join. App takes always start from a
#         fresh server and freshly made projects; takes whose earlier takes are not
#         filmed in the same run get their starting state from prep.mjs (the
#         first-open setup, the classifier's run, labels and review).
# --no-data: keep <work>/src as it is.
#
# Needs (README.md): PLEXORA_DEMO_ORION (the Orion bundle), PLEXORA_PYTHON (the plexora
# environment's python); optionally PLEXORA_SRC (checkout to film; default this repo),
# PLEXORA_DEMO_DIR, PV_PORT (default 8792).
# Output: <work>/Plexora-Gating-and-Classifier-1080p.mp4 (+ -720p.mp4, .vtt), and each
# part on its own: Plexora-Gating-Part1-*, Plexora-Gating-Part2-*.
set -euo pipefail
W=$(mkdir -p "$1" && cd "$1" && pwd); shift
X=$(cd "$(dirname "$0")" && pwd); KIT=$X/../../kit
DSF=1; PREV=15; ONLY=(); DATA=1
while [ $# -gt 0 ]; do case $1 in
  --final) DSF=3; PREV=30 ;;
  --no-data) DATA=0 ;;
  --only) shift; while [ $# -gt 0 ] && [[ $1 != --* ]]; do ONLY+=("$1"); shift; done; continue ;;
esac; shift; done
want() { [ ${#ONLY[@]} -eq 0 ] && return 0; for t in "${ONLY[@]}"; do [ "$t" = "$1" ] && return 0; done; return 1; }
PY=${PLEXORA_PYTHON:-python}; APP=http://127.0.0.1:${PV_PORT:-8792}

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/clf_cells.js" "$W"/        # run from the work dir, where playwright is
trap '[ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")" 2>/dev/null || true' EXIT

# --- data and the scene assets made from it
[ $DATA = 1 ] && bash "$X/build_demo_data.sh" "$W"
"$PY" "$X/scenes/make_assets.py" "$W/src" "$W/scenes-assets" \
  "${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}/plexora/client/src/img/logo.svg"
mkdir -p "$W/scenes"; ln -sf "$X/scenes/scenes.html" "$W/scenes/scenes.html"

rec() {   # rec <take>
  want "$1" || return 0
  bash "$X/stage_take.sh" "$W" "$1"
  (cd "$W" && node record.mjs --config "takes/$1/video.json" --dsf $DSF --preview $PREV) 2>&1 \
    | grep -E "held|done|Error|PAGEERR|not settled" || true
  [ -f "$W/takes/$1/out/$1-1080p.mp4" ] || { echo "take $1 failed"; exit 1; }
}

# --- the narration
if [ ! -s "$W/vo/vo/durations.json" ] || [ "$X/vo_script.json" -nt "$W/vo/vo/durations.json" ]; then
  mkdir -p "$W/vo"; cp "$KIT/audio_setup.sh" "$KIT/tts.py" "$W/vo/"; cp "$X/vo_script.json" "$W/vo/"
  [ -x "$W/vo/tts-venv/bin/python" ] || (cd "$W/vo" && PY="$PY" bash audio_setup.sh >/dev/null)
  (cd "$W/vo" && tts-venv/bin/python tts.py af_heart 0.95 | tail -1)
fi

# --- the motion-graphics scenes (no server)
rec 00-part1; rec 100-part2; rec 190-end

# --- the app: a fresh data root and the two projects, made the way a user makes them
# (Browse -> image -> Open; then the mask and cell table on the edit page)
PART1=(10-setup 20-strong 30-contrast 40-weak 50-uneven 60-background 70-markers 80-no-positives 90-keep)
PART2=(110-wand 120-label 130-review 140-retrain)
any=0; for t in "${PART1[@]}" "${PART2[@]}"; do want "$t" && any=1; done
if [ $any = 1 ]; then
  bash "$X/reset_demo.sh" "$W"; bash "$X/serve.sh" "$W" gating
  prep() { (cd "$W" && node prep.mjs "$@"); }
  prep open Sample_01; prep attach Sample_01
  prep open Sample_02; prep attach Sample_02
  prep warm "$APP/sample_01" "$APP/sample_02"
  want 10-setup || prep confirm Sample_01          # take 10 films this answer
  prep confirm Sample_02
  for t in "${PART1[@]}"; do rec "$t"; done
  # Part 2 starts where its unfilmed predecessors would have left it
  first=""; for t in "${PART2[@]}"; do if want "$t"; then first=$t; break; fi; done
  case $first in
    120-label)   prep clf wand ;;
    130-review)  prep clf wand label ;;
    140-retrain) prep clf wand label review ;;
  esac
  for t in "${PART2[@]}"; do rec "$t"; done
fi

# --- QA and join: Part 1, Part 2, and the whole
for t in "$W"/takes/*/out/*.frames.jsonl; do "$PY" "$W/check_frames.py" "$t" | tail -1; done
J() { (cd "$W" && "$PY" "$X/join.py" "$W" "$W/$1-1080p.mp4" --takes "$2" --preview "$W/$1-720p.mp4" --vo "$W/vo"); }
P1="00-part1,$(IFS=,; echo "${PART1[*]}")"; P2="100-part2,$(IFS=,; echo "${PART2[*]}"),190-end"
J Plexora-Gating-Part1 "$P1"
J Plexora-Gating-Part2 "$P2"
J Plexora-Gating-and-Classifier "$P1,$P2"
