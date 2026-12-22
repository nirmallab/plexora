#!/bin/bash
# Rebuild the Plexora Segment & Quantify video from scratch.
#
#   build.sh <work dir> [--final] [--scenes-only | --apps-only | --from <take>] [--no-data]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh +
# tts.py, af_heart at 0.95) into <work>/vo, again whenever the script is newer than
# the voice. Storyboards place the lines.
#
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# The app takes run in order on a fresh server and a freshly opened image (no mask, no
# table): each starts from what the one before left, carried in <work>/storage.json (the
# tool keeps its step, choices and run in localStorage; kit record.mjs "storage"). Take
# 40 starts the real run and ends while it is going; prep.mjs job waits for it to finish
# and be added to the project (the page reloads then) before take 50 films the result.
# A take that fails stops the build rather than being recorded again over what it did.
# --scenes-only re-renders the opening and closing scenes and re-joins; --apps-only keeps
# them. --no-data keeps <work>/src as it is. --from <take> resumes a stopped build: the
# data root and storage.json are kept as the takes before it left them.
# The scenes draw the run's own mask and table (scenes/make_assets.py), so they are
# rendered after the app takes.
#
# Needs (README.md): PLEXORA_DEMO_ORION (the Orion bundle), PLEXORA_PYTHON (the plexora
# environment's python; nothing of its own Segment & Quantify setup is used: take
# 15-setup films the first-time install and InstanSeg download for real, into the
# scratch data root and HOME, serve.sh); optionally PLEXORA_SRC (checkout to film; default this
# repo), PLEXORA_DEMO_DIR (default /Users/Shared/PlexoraSegmentation/images), PV_PORT
# (default 8796), PV_DATA_ROOT (default /Users/Shared/PlexoraSegmentation/projects --
# emptied on every build).
# Output: <work>/Plexora-Segment-and-Quantify-1080p.mp4 (+ -720p.mp4, .vtt).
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
PY=${PLEXORA_PYTHON:-python}; export PV_PORT=${PV_PORT:-8796}; APP=http://127.0.0.1:$PV_PORT
export PV_DATA_ROOT=${PV_DATA_ROOT:-/Users/Shared/PlexoraSegmentation/projects}
export PLEXORA_DEMO_DIR=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraSegmentation/images}

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/        # run from the work dir, where playwright is
trap '[ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")" 2>/dev/null || true' EXIT

[ $DATA = 1 ] && bash "$X/build_demo_data.sh" "$W"
mkdir -p "$W/scenes"; ln -sf "$X/scenes/scenes.html" "$W/scenes/scenes.html"

rec1() {   # one recording of a take; its full output goes to takes/<take>.log
  bash "$X/stage_take.sh" "$W" "$1"
  rm -f "$W/takes/$1/out/$1-1080p.mp4"   # an earlier run's video must not pass for this one
  (cd "$W" && node record.mjs --config "takes/$1/video.json" --dsf $DSF --preview $PREV) > "$W/takes/$1.log" 2>&1 || true
  grep -E "held|done|Error|PAGEERR|not settled" "$W/takes/$1.log" || true
  [ -f "$W/takes/$1/out/$1-1080p.mp4" ]
}
rec() {   # rec <take>: once; a state-changing take is never recorded twice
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

# --- the app: a fresh data root and the image opened the way a user opens it
APPT=(10-open 15-setup 20-model 30-preview 40-run 50-review 60-use)
prep() { (cd "$W" && node prep.mjs "$@"); }
play() {   # play <take>: the run take's real run is waited for after it
  rec "$1"
  if [ "$1" = 40-run ]; then prep job; fi
}
if [ $APPS = 1 ] && [ -z "$FROM" ]; then
  bash "$X/reset_demo.sh" "$W"; bash "$X/serve.sh" "$W" seg
  rm -f "$W/storage.json"
  prep open Sample_01; prep warm "$APP/sample_01"
  for t in "${APPT[@]}"; do play "$t"; done
elif [ -n "$FROM" ]; then
  PV_KEEP_DATA=1 bash "$X/serve.sh" "$W" seg
  on=0
  for t in "${APPT[@]}"; do
    [ "$t" = "$FROM" ] && on=1
    [ $on = 1 ] && play "$t"
  done
  [ $on = 1 ] || { echo "no take $FROM"; exit 1; }
fi

# --- the motion-graphics scenes (no server): the run's own mask and table
if [ $SCENES = 1 ]; then
  "$PY" "$X/scenes/make_assets.py" "$PLEXORA_DEMO_DIR/Sample_01" "$W/scenes-assets" \
    "${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}/plexora/client/src/img/logo.svg"
  recs 00-intro; recs 190-end
fi

# --- QA and join
for t in "$W"/takes/*/out/*.frames.jsonl; do "$PY" "$W/check_frames.py" "$t" | tail -1; done
J() { (cd "$W" && "$PY" "$X/join.py" "$W" "$W/$1-1080p.mp4" --takes "$2" --preview "$W/$1-720p.mp4" --vo "$W/vo"); }
J Plexora-Segment-and-Quantify "00-intro,$(IFS=,; echo "${APPT[*]}"),190-end"
