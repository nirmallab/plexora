#!/bin/bash
# build_demo_data.sh -- the files the video uses, in /Users/Shared/PlexoraSpatial (PLEXORA_DEMO_DIR), all copies (the
# notebook writes its results folder beside a table): twelve Orion colorectal crops, one per patient, each a cell table, an image
# and its cell mask, and patients.csv, the sheet that says which patient and which group each image is.
#   PLEXORA_DEMO_ORION  the Orion tutorial bundle (staging/cells/C04.csv, publish/orion-crc_C04.ome.tif ...)
set -euo pipefail
D=${PLEXORA_DEMO_DIR:-/Users/Shared/PlexoraSpatial}; O=${PLEXORA_DEMO_ORION:?set PLEXORA_DEMO_ORION}
rm -rf "$D"; mkdir -p "$D/CRC" "$D/Images"
for c in 04 06 08 16 21 23 27 30 34 35 37 40; do
  # without Argo550, a channel with no antibody on it
  "${PLEXORA_PYTHON:-python3}" -c 'import sys,csv
r=list(csv.reader(open(sys.argv[1]))); k=[i for i,h in enumerate(r[0]) if h!="Argo550"]
csv.writer(open(sys.argv[2],"w",newline=""),lineterminator="\n").writerows([[x[i] for i in k] for x in r])' "$O/staging/cells/C$c.csv" "$D/CRC/CRC_$c.csv"
  cp "$O/publish/orion-crc_C$c.ome.tif" "$D/Images/CRC_$c.ome.tif"
  cp "$O/publish/orion-crc_C${c}_cellMask.ome.tif" "$D/Images/CRC_${c}_mask.ome.tif"
done
# the patient sheet: one row an image. MMR is the tumor's mismatch repair (IHC), from the paper's Supplementary Table 3
"${PLEXORA_PYTHON:-python3}" -c 'import sys,csv
rows={r["patient"]:r for r in csv.DictReader(open(sys.argv[1]))}
w=csv.writer(open(sys.argv[2],"w",newline=""),lineterminator="\n"); w.writerow(["image","patient","MMR","site"])
for c in sys.argv[3:]:
    r=rows["C"+c]; w.writerow(["CRC_"+c,"P"+c,"dMMR" if "absent" in r["mmr_ihc"].lower() else "pMMR",r["location"]])' \
  "$O/staging/metadata.csv" "$D/patients.csv" 04 06 08 16 21 23 27 30 34 35 37 40
echo "demo data in $D"
