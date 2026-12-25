#!/bin/bash
# Rebuild "Outcomes and survival" (video 8 of the Single-cell analysis notebook) from scratch.
#
#   build.sh <work dir> [--final] [--scenes-only | --apps-only | --from <take>] [--only <take> ...] [--no-join]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh + tts.py, af_heart at 0.95)
# into <work>/vo, again whenever the script is newer than the voice.
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# Every app take starts from a saved state of the notebook (states.sh; <work>/snaps), so --only and --from re-record any
# take. The states start from state N (and VN) of the last video: build ../notebook-compare in the same work dir first,
# or link its snaps, home and lic here. A full build makes the rest when they are not there (~3 minutes).
# --no-join: record only; --join-only: QA and join what is recorded. The scenes and the app takes can render at the
# same time: --scenes-only --no-join beside --apps-only --no-join, then --join-only.
#
# Needs (README.md): the last video's demo folder, PLEXORA_PYTHON (the plexora environment's python); optionally
# PV_SCIMAPPRO (a SCIMAP Pro newer than the installed one), PLEXORA_SRC, PV_PORT (8797), PLEXORA_DEMO_DIR, PV_DATA_ROOT.
# Output: <work>/Plexora-Notebook-Clinical-1080p.mp4 (+ -720p.mp4, .vtt).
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
PY=${PLEXORA_PYTHON:-python}; export PV_PORT=${PV_PORT:-8797}; APP=http://127.0.0.1:$PV_PORT
export PLEXORA_DEMO_DIR=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraCompare}
D=$PLEXORA_DEMO_DIR

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/colors.json" "$X/niche_colors.json" "$W"/        # run from the work dir, where playwright is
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
  grep -q "^done " "$W/takes/$1.log" || { echo "take $1 failed (takes/$1.log)"; exit 1; }
}
prep() { (cd "$W" && node prep.mjs "$@"); }

SCENET=(00-intro 40-time 62-puzzle 75-claim 90-end)
APPT=(10-sheet 20-assoc 22-sep 24-samples 30-nbh 32-clear 34-back 50-surv 52-curves 54-ratios 60-group 61-mmr 64-adjust 66-adjusted 70-death)
ORDER=(00-intro 10-sheet 20-assoc 22-sep 24-samples 30-nbh 32-clear 34-back 40-time 50-surv 52-curves 54-ratios 60-group 61-mmr 62-puzzle 64-adjust 66-adjusted 70-death 75-claim 90-end)
load() { bash "$X/snap.sh" load "$W" "$1" | tail -1; }
before() {
  case $1 in
    10-sheet) load N; prep fold crc prepare ;;
    20-assoc) load O; prep fold crc none ;;
    22-sep|24-samples) load P1; prep fold crc association ;;
    30-nbh) load P2; prep fold crc association ;;
    32-clear|34-back) load VN ;;                        # View in tissue pressed on the named neighborhoods
    50-surv) load P2; prep fold crc none ;;
    52-curves|54-ratios) load P3; prep fold crc survival ;;
    60-group|64-adjust) load P3; prep fold crc none ;;
    61-mmr) load P4; prep fold crc survival ;;
    66-adjusted) load P5; prep fold crc survival ;;
    70-death) load P6; prep fold crc survival ;;
  esac
}
is_app() { [[ " ${APPT[*]} " == *" $1 "* ]]; }

if [ ${#ONLY[@]} -gt 0 ]; then
  for t in "${ONLY[@]}"; do is_app "$t" && before "$t"; rec "$t"; done
else
  if [ -z "$FROM" ]; then
    [ -d "$W/snaps/N" ] && [ -d "$W/snaps/VN" ] || { echo "no state N or VN: build ../notebook-compare first"; exit 1; }
    [ -f "$D/patients_outcomes.csv" ] || "$PY" "$X/outcomes.py" "${PLEXORA_DEMO_ORION:?the Orion tutorial data}" "$D"
    [ -d "$W/snaps/P6" ] || bash "$X/states.sh" "$W"
  fi
  if [ $SCENES = 1 ]; then
    N=$(ls "$W"/snaps/P6/root/.scimap/cache/*/data/*.h5ad | awk '{ print length, $0 }' | sort -n | tail -1 | cut -d' ' -f2-)
    PYTHONPATH="${PV_SCIMAPPRO:-}" "$PY" "$X/scenes/make_assets.py" "$D" "$W/scenes-assets" "$N" \
      "${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}/plexora/client/src/img/logo.svg"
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
(cd "$W" && "$PY" "$X/join.py" "$W" "$W/Plexora-Notebook-Clinical-1080p.mp4" \
  --takes "$(IFS=,; echo "${ORDER[*]}")" --preview "$W/Plexora-Notebook-Clinical-720p.mp4" --vo "$W/vo")
