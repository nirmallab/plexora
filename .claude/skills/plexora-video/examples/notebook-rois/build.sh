#!/bin/bash
# Rebuild "ROIs" (a tab video of the Single-cell analysis notebook) from scratch.
#
#   build.sh <work dir> [--final] [--scenes-only | --apps-only | --from <take>] [--only <take> ...] [--no-join]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh + tts.py, af_heart at 0.95)
# into <work>/vo, again whenever the script is newer than the voice.
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# The app takes start from saved states of the notebook (snap.sh): V, state A of the Compare groups video plus the two
# ROIs drawn in the viewer (seed.py); R, after take 60's save; U, after take 70's subset. Build ../notebook-compare in the
# same work dir first, or link its snaps, home and lic here. What a take before left unsaved is drawn again off film (ui.js).
# --no-join: record only; --join-only: QA and join what is recorded. The scenes and the app takes can render at the
# same time: --scenes-only --no-join beside --apps-only --no-join, then --join-only.
#
# Needs (README.md): the Compare groups video's demo folder, PLEXORA_PYTHON (the plexora environment's python); optionally
# PV_SCIMAPPRO, PLEXORA_SRC, PV_PORT (8807), PLEXORA_DEMO_DIR, PV_DATA_ROOT.
# Output: <work>/Plexora-Notebook-ROIs-1080p.mp4 (+ -720p.mp4, .vtt).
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
PY=${PLEXORA_PYTHON:-python}; export PV_PORT=${PV_PORT:-8807}; APP=http://127.0.0.1:$PV_PORT
export PLEXORA_DEMO_DIR=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraDrawing}

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
cp "$X/prep.mjs" "$X/stubs.mjs" "$X/colors.json" "$X/polys.json" "$X/CRC_27b.geojson" "$W"/        # run from the work dir, where playwright is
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

SCENET=(00-intro 90-end)
APPT=(10-open 20-draw 30-magic 40-import 50-choose 60-save 64-viewer 70-use 80-result)
ORDER=(00-intro "${APPT[@]}" 90-end)
LOADED=""
before() {   # the state a take starts from; only 60 and 70 change it
  local need=V; case $1 in 64-*|70-*) need=R ;; 80-*) need=U ;; esac
  [ "$LOADED" = "$need" ] && return
  if [ $need = V ] && [ ! -d "$W/snaps/V" ]; then
    bash "$X/snap.sh" load "$W" A | tail -1; prep fold crc none
    (cd "$W" && W="$W" "$PY" "$X/seed.py"); bash "$X/snap.sh" save "$W" V | tail -1
  else bash "$X/snap.sh" load "$W" $need | tail -1; fi
  LOADED=$need
}
after() { case $1 in 60-save) bash "$X/snap.sh" save "$W" R | tail -1; LOADED=R ;; 70-use) bash "$X/snap.sh" save "$W" U | tail -1; LOADED=U ;; 80-result) LOADED="" ;; esac; }
is_app() { [[ " ${APPT[*]} " == *" $1 "* ]]; }

if [ ${#ONLY[@]} -gt 0 ]; then
  for t in "${ONLY[@]}"; do if is_app "$t"; then before "$t"; rec "$t"; after "$t"; else rec "$t"; fi; done
else
  if [ -z "$FROM" ]; then
    [ -d "$W/snaps/A" ] || { echo "no state A: build ../notebook-compare first"; exit 1; }
  fi
  if [ $SCENES = 1 ]; then
    N=$(ls "$W"/snaps/A/root/.scimap/cache/*/data/*.h5ad | awk '{ print length, $0 }' | sort -n | tail -1 | cut -d' ' -f2-)
    bash "$X/scenes/build.sh"
    "$PY" "$X/scenes/make_assets.py" "$N" "$PLEXORA_DEMO_DIR/Images" "$W/scenes-assets" \
      "${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}/plexora/client/src/img/logo.svg"
    for t in "${SCENET[@]}"; do rec "$t"; done
  fi
  if [ $APPS = 1 ]; then
    on=0; [ -z "$FROM" ] && on=1
    for t in "${APPT[@]}"; do
      [ "$t" = "$FROM" ] && on=1
      [ $on = 1 ] && { before "$t"; rec "$t"; after "$t"; }
    done
    [ $on = 1 ] || { echo "no take $FROM"; exit 1; }
  fi
fi
[ $JOIN = 1 ] || exit 0

# --- QA and join
for t in "${ORDER[@]}"; do "$PY" "$W/check_frames.py" "$W/takes/$t/out/$t.frames.jsonl" | tail -1; done
(cd "$W" && "$PY" "$X/join.py" "$W" "$W/Plexora-Notebook-ROIs-1080p.mp4" \
  --takes "$(IFS=,; echo "${ORDER[*]}")" --preview "$W/Plexora-Notebook-ROIs-720p.mp4" --vo "$W/vo")
