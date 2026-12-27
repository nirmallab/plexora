# Cell aggregates (narrated tutorial)

Video 20 of the notebook series, a tool in depth: whether a cell type gathers in patches, whether that is more than
chance, who is in the patches, and how to compare it between groups. This folder rebuilds it with the skill's kit
(`../../kit`). Re-run it after a UI change. When a control moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 32-overlay     # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`/Users/Shared/PlexoraCompare`) and its state A (cells named,
no spatial step). Build `../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a
SCIMAP Pro after 0.1.47 (`fixed`, `minPatch`, `purities` and `radii` of `sp.spatialAggregate`). Port 8797.

## Story

Do lymphocytes gather in patches, and do some patients have more of that? They do gather, more than chance. Tumors with
broken repair look as if they had more of it, but they have more lymphocytes, and against chance no difference is shown.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | The question on one tumor; one cell and its neighbors; a patch; chance; which tool when. | a01-a05 | |
| 10-names | 1 Run it | Name groups: five lymphocyte types under one name. | b01 | A |
| 12-add | 1 | Cell aggregates: labels, the tumor held in place, purity, radius, smallest patch, run. | b02-b04 | P1 |
| 20-samples, 22-chance | 2 Against chance | Samples: a dot a patient; Against chance: a dot an image. | c01-c03 | P2 |
| 30-sizes, 32-overlay | 3 On the tissue | Patch sizes; the patches on the image. | d01-d02 | P2 |
| 34-inside | 4 Who's inside | Cell composition of the five types, split by patch. | e01 | P7 |
| 40-settings | 5 Another rule | The same test at five purities and three radii. | f01 | P2 |
| 60-add, 62-two, 64-size, 66-three | 6 Between groups | Against chance, then the plain share, then three groups. | g01-g04 | P2, P4, P3, P6 |
| 75-claim | 7 What you can say (scene) | What may be said, and what may not. | h01-h02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

366 s. Chapters: 0:00 Do immune cells gather in patches?, 0:31 What makes a patch, 0:43 Why chance matters, 1:00 Which
tool to use when, 1:21 Give the lymphocytes one name, 1:42 Run Cell aggregates, 2:20 Against chance, patient by
patient, 2:51 Image by image, 3:11 How large the patches are, 3:26 See them on the tissue, 3:42 Who is inside, 4:06
Another rule, 4:28 Compare groups of patients, 5:01 Why not the plain share, 5:16 Three groups, 5:26 What you can and
can't say, 5:54 Three things to remember.

## State between takes

`states.sh` makes P1 (one name), P2 (the patches), P3 to P6 (the share and the share against chance, by MMR and by Group)
and P7 (composition split by patch) from A through the app's own steps; `snap.sh` saves and loads them.
`states.sh <work dir> after` makes P3 to P7 only.

## Facts on screen

- 33 patients, 43 images, 204,829 cells; 0.325 µm a pixel, so 60 px is about 20 µm. Purity 50%, at least 10 cells,
  Epithelial held in place; chance is the mean of 50 random layouts in each image.
- Above chance, the middle patient: Macrophage 13.5 points, Smooth muscle cell 9.3, Lymphocyte 9.0, Immune 5.9 (each
  adjusted p < 0.0001); Endothelial and Unknown 0.
- Lymphocytes in CRC_34b: 57% in a patch, 30% by chance. CRC_35: 13% and 14%. CRC_37 (the intro's tumor): 49% and 20%.
- 204 lymphocyte patches in 28 of 33 patients; middle 17 cells, largest 1,618 (CRC_16b).
- In the lymphocyte patches: macrophages 23%, CD4 T cells 20%, CD8 T cells 16%, Tregs 11%, B cells 9%.
- Lymphocytes at other settings (radius 40, 60, 90 px): purity 40% 14, 15 and 14 points, 50% 11, 9 and 5, 70% 0 (the middle patient).
- dMMR (5 patients) against pMMR (28). Against chance: 2.5 points, p 0.63. The plain share: 7.9 points, p 0.10
  (adjusted 0.26). Lymphocytes are 17% of the cells in dMMR and 10% in pMMR (middle patients, p 0.004). Three groups,
  against chance: p 0.47.
- The five types apart: B cells alone form a patch in 4 of 43 images.

## Traps found while filming

- Never rebase or edit Python in the checkout while takes record: each take restarts the server from it.
- With fine labels a mixed crowd has no leader, so nothing is a patch. Name groups first.
- Without the tumor held in place nearly every type "gathers": tumor nests keep all the others in the space between.
- The unnamed "Immune" cells may hold lymphocytes (one image has a patch of 4,112): they are not counted as such.
- A new FIGURE_VERSION draws every figure of a loaded state again: the first take after it waits longer.
- The narration's times come from the pauses in the voice; a new voice moves them.
