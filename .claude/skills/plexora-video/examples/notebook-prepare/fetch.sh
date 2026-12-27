#!/bin/bash
# The small per-sample files of GSE234713 (CosMx flat files and cell outlines): about 0.2 GB in all.
set -euo pipefail
D=$1; mkdir -p "$D"; cd "$D"
B=https://ftp.ncbi.nlm.nih.gov/geo
[ -s GSE234713_CosMx_annotation.csv.gz ] || curl -sfO "$B/series/GSE234nnn/GSE234713/suppl/GSE234713_CosMx_annotation.csv.gz"
i=7473682
for s in HC_a HC_b HC_c UC_a UC_b UC_c CD_a CD_b CD_c; do
  g=GSM$i
  for f in ${g}_${s}_exprMat_file.csv.gz ${g}_${s}_fov_positions_file.csv.gz ${g}_${s}_metadata_file.csv.gz ${g}_${s}.csv.gz; do
    [ -s "$f" ] || curl -sf --retry 3 -O "$B/samples/GSM7473nnn/$g/suppl/$f"
  done
  i=$((i+1))
done
du -sh .
