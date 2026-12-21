#!/bin/bash
# Rebuild the Plexora data-loading video from scratch.
#
#   build.sh <work dir> [--final] [--only <take> ...] [--no-data]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's
# audio_setup.sh + tts.py, af_heart at 0.95) into <work>/vo, once; delete
# <work>/vo/vo to re-voice after editing a line. Storyboards place the lines.
#
# Draft (default): DSF 1, a preview PNG every 15 frames, ~5 min.
# --final: DSF 3 (sharp under the 1.6x screen zooms), ~25-30 min.
# --only: re-render just these takes (their phase's server and data are rebuilt
#         too), then re-join. --no-data: keep <work>/src as it is.
#
# Needs (see README.md): PLEXORA_DEMO_EXEMPLAR, PLEXORA_DEMO_ORION (the data),
# PLEXORA_PYTHON (the plexora environment's python), optionally PLEXORA_SRC
# (checkout to film; default this repo) and PLEXORA_DEMO_DIR.
# Output: <work>/Plexora-Data-Loading-1080p.mp4 and -720p.mp4.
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
PY=${PLEXORA_PYTHON:-python}; APP=http://127.0.0.1:8791

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/        # run from the work dir, where playwright is
trap '[ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")" 2>/dev/null || true' EXIT

# --- data and the scene assets made from it
[ $DATA = 1 ] && bash "$X/build_demo_data.sh" "$W"
"$PY" "$X/scenes/make_assets.py" "$W/src/single/Sample_01" "$W/scenes-assets" \
  "${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}/plexora/client/src/img/logo.svg"
mkdir -p "$W/scenes"; ln -sf "$X/scenes/scenes.html" "$W/scenes/scenes.html"

rec() {   # rec <take>
  want "$1" || return 0
  bash "$X/stage_take.sh" "$W" "$1"
  rm -rf "$W/takes/$1/out"
  (cd "$W" && node record.mjs --config "takes/$1/video.json" --dsf $DSF --preview $PREV) 2>&1 \
    | grep -E "held|done|Error|PAGEERR|not settled" || true
  [ -f "$W/takes/$1/out/$1-1080p.mp4" ] || { echo "take $1 failed"; exit 1; }
}

# --- the narration (once per work dir)
if [ ! -s "$W/vo/vo/durations.json" ] || [ "$X/vo_script.json" -nt "$W/vo/vo/durations.json" ]; then
  mkdir -p "$W/vo"; cp "$KIT/audio_setup.sh" "$KIT/tts.py" "$W/vo/"; cp "$X/vo_script.json" "$W/vo/"
  [ -x "$W/vo/tts-venv/bin/python" ] || (cd "$W/vo" && PY="$PY" bash audio_setup.sh >/dev/null)
  (cd "$W/vo" && tts-venv/bin/python tts.py af_heart 0.95 | tail -1)
fi

# --- the hook + Step 1 and the end card (no server)
rec 00-intro
rec 90-end

# --- the app: one fresh data root, built up the way a user does it. Takes
# show a click that opens another page only as a press; prep.mjs then does
# that work for real before the next take films its result.
APPTAKES=(10-open-image 20-image-only 30-add-data 40-viewer-data 50-samples-dataset
          60-dataset-page 70-switch-image 75-switch-arrow 80-explore)
any=0; for t in "${APPTAKES[@]}"; do want "$t" && any=1; done
if [ $any = 1 ]; then
  bash "$X/reset_demo.sh" "$W"; bash "$X/serve.sh" "$W" all
  prep() { (cd "$W" && node prep.mjs "$@"); }
  rec 10-open-image
  prep open-image; prep warm "$APP/sample_01"
  rec 20-image-only
  rec 30-add-data
  prep add-data
  rec 40-viewer-data
  # the dataset is created by take 50 itself (real clicks): later takes need it
  if [ ${#ONLY[@]} -gt 0 ] && { want 60-dataset-page || want 70-switch-image || want 75-switch-arrow || want 80-explore; }; then
    ONLY+=(50-samples-dataset)
  fi
  rec 50-samples-dataset
  export DATASET=$("$PY" -c "import json,sys; print(next(iter(json.load(open(sys.argv[1]))['datasets'])))" "$W/data-all/datasets.json")
  prep warm "$APP/Sample_01" "$APP/Sample_02" "$APP/Sample_03"
  rec 60-dataset-page
  rec 70-switch-image
  rec 75-switch-arrow
  rec 80-explore
fi

# --- QA and join
for t in "$W"/takes/*/out/*.frames.jsonl; do "$PY" "$W/check_frames.py" "$t" | tail -1; done
(cd "$W" && "$PY" "$X/join.py" "$W" "$W/Plexora-Data-Loading-1080p.mp4" --preview "$W/Plexora-Data-Loading-720p.mp4" --vo "$W/vo")
