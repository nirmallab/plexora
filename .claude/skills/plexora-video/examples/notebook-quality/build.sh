#!/bin/bash
# Rebuild "Check quality" (video 3 of the Single-cell analysis notebook) from scratch.
#
#   build.sh <work dir> [--final] [--scenes-only | --apps-only | --from <take>] [--only <take> ...] [--no-join]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh + tts.py, af_heart at 0.95)
# into <work>/vo, again whenever the script is newer than the voice.
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# Every app take is set up on its own (before(): prep.mjs writes exactly the decisions the takes before it made),
# so --only and --from re-record any take on a server that has run Check quality. A full build starts a fresh
# server and data root. --no-join: record only; --join-only: QA and join what is recorded. The scenes and the app
# takes can render at the same time: --scenes-only --no-join beside --apps-only --no-join, then --join-only.
#
# Needs (README.md): PLEXORA_DEMO_TABLES, PLEXORA_DEMO_IMAGE, PLEXORA_DEMO_MASK (build_demo_data.sh),
# PLEXORA_PYTHON (the plexora environment's python); optionally PV_SCIMAPPRO (a SCIMAP Pro newer than the
# installed one), PLEXORA_SRC, PV_PORT (8791), PLEXORA_DEMO_DIR, PV_DATA_ROOT.
# Output: <work>/Plexora-Notebook-Quality-1080p.mp4 (+ -720p.mp4, .vtt).
set -euo pipefail
W=$(mkdir -p "$1" && cd "$1" && pwd); shift
X=$(cd "$(dirname "$0")" && pwd); KIT=$X/../../kit
DSF=1; PREV=15; APPS=1; SCENES=1; FROM=""; ONLY=(); JOIN=1
while [ $# -gt 0 ]; do case $1 in
  --final) DSF=3; PREV=30 ;;
  --scenes-only) APPS=0 ;;
  --apps-only) SCENES=0 ;;
  --from) FROM=$2; SCENES=0; shift ;;
  --no-join) JOIN=0 ;;
  --join-only) SCENES=0; APPS=0 ;;
  --only) shift; while [ $# -gt 0 ] && [[ $1 != --* ]]; do ONLY+=("$1"); shift; done; continue ;;
esac; shift; done
PY=${PLEXORA_PYTHON:-python}; export PV_PORT=${PV_PORT:-8791}; APP=http://127.0.0.1:$PV_PORT
export PLEXORA_DEMO_DIR=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraQuality}
D=$PLEXORA_DEMO_DIR

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/        # run from the work dir, where playwright is
mkdir -p "$W/scenes" "$W/takes"; ln -sf "$X/scenes/scenes.html" "$W/scenes/scenes.html"

if [ ! -s "$W/vo/vo/durations.json" ] || [ "$X/vo_script.json" -nt "$W/vo/vo/durations.json" ]; then
  mkdir -p "$W/vo"; cp "$KIT/audio_setup.sh" "$KIT/tts.py" "$W/vo/"; cp "$X/vo_script.json" "$W/vo/"
  [ -x "$W/vo/tts-venv/bin/python" ] || (cd "$W/vo" && PY="$PY" bash audio_setup.sh >/dev/null)
  (cd "$W/vo" && tts-venv/bin/python tts.py af_heart 0.95 | tail -1)
fi

rec() {   # one recording of a take; its full output goes to takes/<take>.log
  bash "$X/stage_take.sh" "$W" "$1"
  (cd "$W" && node record.mjs --config "takes/$1/video.json" --dsf $DSF --preview $PREV) > "$W/takes/$1.log" 2>&1 || true
  grep -E "held|done|Error|PAGEERR|not settled" "$W/takes/$1.log" | head -20 || true
  [ -f "$W/takes/$1/out/$1-1080p.mp4" ] || { echo "take $1 failed (takes/$1.log)"; exit 1; }
}
prep() { (cd "$W" && node prep.mjs "$@"); }

SCENET=(00-intro 12-radius 30-cycles-idea 50-panel 55-pair 64-edge-idea 90-end)
APPT=(10-settings 14-run 32-cycles 40-size 52-fold 54-bright 56-keep 60-isolated 66-edge 70-summary)
ORDER=(00-intro 10-settings 12-radius 14-run 30-cycles-idea 32-cycles 40-size 50-panel 52-fold 54-bright 55-pair 56-keep
       60-isolated 64-edge-idea 66-edge 70-summary 90-end)
# the decisions the review holds when a take starts
CYC='"cycles":{"choice":"exclude","through":2,"out":[],"lost":true}'
OUT() { for f in "$@"; do printf ',"%s":{"choice":"exclude"}' "$f"; done; }
KEEP() { for f in "$@"; do printf ',"%s":{"choice":"keep"}' "$f"; done; }
before() {
  case $1 in
    10-settings) prep drop skin quality ;;
    14-run) prep drop skin quality; prep add skin quality ;;
    32-cycles) prep review skin '{}' ;;
    40-size) prep review skin "{$CYC$(OUT small)}" ;;
    52-fold) prep review skin "{$CYC$(OUT small large)}" ;;
    54-bright|56-keep) prep review skin "{$CYC$(OUT small large fold)}" ;;
    60-isolated) prep review skin "{$CYC$(OUT small large fold)$(KEEP bright)}" ;;
    66-edge) prep review skin "{$CYC$(OUT small large fold)$(KEEP bright isolated crowded)}" ;;
    70-summary) prep review skin "{$CYC$(OUT small large fold edge fragments)$(KEEP bright isolated crowded)}" ;;
  esac
}
is_app() { [[ " ${APPT[*]} " == *" $1 "* ]]; }

if [ ${#ONLY[@]} -gt 0 ]; then
  for t in "${ONLY[@]}"; do is_app "$t" && before "$t"; rec "$t"; done
else
  if [ -z "$FROM" ]; then
    [ -d "$D/Skin" ] || bash "$X/build_demo_data.sh"
    if [ $APPS = 1 ]; then
      rm -rf "$D/Skin/scimap_analysis"; rm -f "$W/ids.json"; bash "$X/serve.sh" "$W"
      prep tables skin Skin "$D"/Skin/Sample_{1,2,3,4,5}.csv
      prep image skin Sample_5 "$D/Images/Sample_5.ome.tif" "$D/Images/Sample_5_mask.ome.tif"
      prep run skin prepare; prep mode skin custom; prep warm "$APP/"
    fi
  fi
  if [ $SCENES = 1 ]; then
    "$PY" "$X/scenes/make_assets.py" "$D" "$W/scenes-assets" "${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}/plexora/client/src/img/logo.svg"
    for t in "${SCENET[@]}"; do rec "$t"; done
  fi
  if [ $APPS = 1 ]; then
    on=0; [ -z "$FROM" ] && on=1
    for t in "${APPT[@]}"; do
      [ "$t" = "$FROM" ] && on=1
      [ $on = 1 ] && { before "$t"; rec "$t"; }
    done
    [ $on = 1 ] || { echo "no take $FROM"; exit 1; }
  fi
fi
[ $JOIN = 1 ] || exit 0

# --- QA and join
for t in "${ORDER[@]}"; do "$PY" "$W/check_frames.py" "$W/takes/$t/out/$t.frames.jsonl" | tail -1; done
(cd "$W" && "$PY" "$X/join.py" "$W" "$W/Plexora-Notebook-Quality-1080p.mp4" \
  --takes "$(IFS=,; echo "${ORDER[*]}")" --preview "$W/Plexora-Notebook-Quality-720p.mp4" --vo "$W/vo")
