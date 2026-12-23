#!/bin/bash
# Rebuild "Load your data into the notebook" (video 2 of the Single-cell analysis notebook) from scratch.
#
#   build.sh <work dir> [--final] [--scenes-only | --apps-only | --from <take>] [--only <take> ...] [--no-data]
#
# Narration: vo_script.json is voiced locally with Kokoro (the kit's audio_setup.sh + tts.py,
# af_heart at 0.95) into <work>/vo, again whenever the script is newer than the voice.
# Draft (default): DSF 1, a preview PNG every 15 frames.  --final: DSF 3.
# The app takes run in order on a fresh server and data root: each starts from what the one
# before it left (take 25's Next confirms Columns, take 40's Prepare data makes CRC's working
# file, which take 70's New analysis and take 80 need). prep.mjs does the unfilmed work: the
# notebooks the start page's presses would make, and a Next or two.
# --from <take>: resume a stopped build at a take (data root kept; earlier prep not redone).
# --only <take> ...: re-record just these on the current server state (no prep), then join.
#
# Needs (README.md): PLEXORA_DEMO_ORION (the Orion tutorial bundle), PLEXORA_DEMO_TONSIL (the
# public CODEX tonsil's folder, cells.csv), PLEXORA_DEMO_H5AD (SCIMAP Pro's example
# adata_scimap.h5ad), PLEXORA_DEMO_XENIUM (the 10x Xenium ovarian outs), PLEXORA_PYTHON (the
# plexora environment's python, with scimappro and spatialdata); optionally PLEXORA_SRC
# (checkout to film; default this repo; use a clean worktree of main), PV_PORT (8791),
# PLEXORA_DEMO_DIR, PV_DATA_ROOT. Output: <work>/Plexora-Notebook-Data-1080p.mp4 (+ -720p.mp4, .vtt).
set -euo pipefail
W=$(mkdir -p "$1" && cd "$1" && pwd); shift
X=$(cd "$(dirname "$0")" && pwd); KIT=$X/../../kit
DSF=1; PREV=15; APPS=1; SCENES=1; DATA=1; FROM=""; ONLY=()
while [ $# -gt 0 ]; do case $1 in
  --final) DSF=3; PREV=30 ;;
  --scenes-only) APPS=0 ;;
  --apps-only) SCENES=0 ;;
  --from) FROM=$2; SCENES=0; DATA=0; shift ;;
  --no-data) DATA=0 ;;
  --only) shift; while [ $# -gt 0 ] && [[ $1 != --* ]]; do ONLY+=("$1"); shift; done; continue ;;
esac; shift; done
PY=${PLEXORA_PYTHON:-python}; export PV_PORT=${PV_PORT:-8791}; APP=http://127.0.0.1:$PV_PORT
export PLEXORA_DEMO_DIR=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraNotebookData}
D=$PLEXORA_DEMO_DIR

# --- tooling: the kit, playwright, an ffmpeg with libx264 (all inside the work dir)
cp -R "$KIT"/. "$W"/
[ -d "$W/node_modules/playwright" ] || (cd "$W" && npm init -y >/dev/null && npm i playwright >/dev/null)
[ -d "$W/pylib/imageio_ffmpeg" ] || "$PY" -m pip install -q imageio-ffmpeg --target "$W/pylib"
export PV_FFMPEG=$(ls "$W"/pylib/imageio_ffmpeg/binaries/ffmpeg-*)
cp "$X/prep.mjs" "$X/stubs.mjs" "$W"/        # run from the work dir, where playwright is
[ ${#ONLY[@]} -gt 0 ] || trap '[ -f "$W/server.pid" ] && kill "$(cat "$W/server.pid")" 2>/dev/null || true' EXIT

# --- the scene assets (from the data) and the narration
mkdir -p "$W/scenes"; ln -sf "$X/scenes/scenes.html" "$W/scenes/scenes.html"
if [ ! -s "$W/vo/vo/durations.json" ] || [ "$X/vo_script.json" -nt "$W/vo/vo/durations.json" ]; then
  mkdir -p "$W/vo"; cp "$KIT/audio_setup.sh" "$KIT/tts.py" "$W/vo/"; cp "$X/vo_script.json" "$W/vo/"
  [ -x "$W/vo/tts-venv/bin/python" ] || (cd "$W/vo" && PY="$PY" bash audio_setup.sh >/dev/null)
  (cd "$W/vo" && tts-venv/bin/python tts.py af_heart 0.95 | tail -1)
fi

rec1() {   # one recording of a take; its full output goes to takes/<take>.log
  bash "$X/stage_take.sh" "$W" "$1"
  rm -f "$W/takes/$1/out/$1-1080p.mp4"   # an earlier run's video must not pass for this one
  (cd "$W" && node record.mjs --config "takes/$1/video.json" --dsf $DSF --preview $PREV) > "$W/takes/$1.log" 2>&1 || true
  grep -E "held|done|Error|PAGEERR|not settled" "$W/takes/$1.log" | head -20 || true
  [ -f "$W/takes/$1/out/$1-1080p.mp4" ]
}
rec() { rec1 "$1" || { echo "take $1 failed (takes/$1.log)"; exit 1; }; }
prep() { (cd "$W" && node prep.mjs "$@"); }

APPT=(10-home 12-start 15-found 20-data 25-columns 30-preprocess 35-pieces 40-review 45-h5ad 50-h5ad-setup
      55-zarr 60-zarr-setup 65-open 70-newanalysis 75-image 80-later)
# the unfilmed work before a take: what the take before it pressed without sending
before() {
  case $1 in
    10-home) prep warm "$APP/" "$APP/plugins/scimap/notebook" ;;
    20-data) prep tables crc CRC "$D/CRC/Sample_01.csv" "$D/CRC/Sample_02.csv" "$D/CRC/Sample_03.csv" ;;
    35-pieces) prep tables ton - "$D/Tonsil/tonsil.csv"; prep visit ton pieces ;;
    40-review) prep visit crc review ;;
    50-h5ad-setup) prep tables h5 - "$D/AnnData/example.h5ad" ;;
    60-zarr-setup) prep tables zarr - "$D/SpatialData/ovarian_xenium.zarr"; prep mode zarr custom ;;
    70-newanalysis) prep newctx nb2 crc ;;
  esac
}

if [ ${#ONLY[@]} -gt 0 ]; then
  for t in "${ONLY[@]}"; do rec "$t"; done
else
  [ $DATA = 1 ] && [ -z "$FROM" ] && bash "$X/build_demo_data.sh" "$W"
  [ $SCENES = 1 ] && { "$PY" "$X/scenes/make_assets.py" "$D" "$W/scenes-assets" \
      "${PLEXORA_SRC:-$(git -C "$X" rev-parse --show-toplevel)}/plexora/client/src/img/logo.svg"; rec 00-intro; rec 90-end; }
  if [ $APPS = 1 ] && [ -z "$FROM" ]; then
    rm -f "$W/ids.json"; bash "$X/serve.sh" "$W"
    for t in "${APPT[@]}"; do before "$t"; rec "$t"; done
  elif [ -n "$FROM" ]; then
    PV_KEEP_DATA=1 bash "$X/serve.sh" "$W"
    on=0
    for t in "${APPT[@]}"; do
      [ "$t" = "$FROM" ] && on=1
      [ $on = 1 ] && { before "$t"; rec "$t"; }
    done
    [ $on = 1 ] || { echo "no take $FROM"; exit 1; }
  fi
fi

# --- QA and join
for t in "$W"/takes/*/out/*.frames.jsonl; do "$PY" "$W/check_frames.py" "$t" | tail -1; done
(cd "$W" && "$PY" "$X/join.py" "$W" "$W/Plexora-Notebook-Data-1080p.mp4" \
  --takes "00-intro,$(IFS=,; echo "${APPT[*]}"),90-end" --preview "$W/Plexora-Notebook-Data-720p.mp4" --vo "$W/vo")
