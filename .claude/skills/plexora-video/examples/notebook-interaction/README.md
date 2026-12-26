# Cell–cell interaction (narrated tutorial)

Video 9 of the notebook series, a tool in depth: what a neighbor is, what chance is, every view and its options, how to
read each, whether a pair holds from image to image and radius to radius, and how to compare pairs between groups. This
folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a control moves, fix its
selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 30-network     # re-record a take, then join
```

It starts from the Compare groups video: its demo folder (`/Users/Shared/PlexoraCompare`) and its state A (cells named,
no spatial step). Build `../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a
SCIMAP Pro after 0.1.47 (named pairs in Compare groups, By image over many images, Clustered on the half matrix).
Port 8797.

Length 8:31. Chapters: 1:02 run it, 1:52 the matrix, 3:06 the network, 3:32 on the tissue, 4:16 image by image and
across radii, 5:38 compare groups, 7:51 what you can say.

## Story

Compare with chance. Check every patient. Then go and look at the tissue.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | One CD8 T cell and who is within 30 µm; the names shuffled 1,000 times. | a01-a07 | |
| 10-run | 1 Run it | Within a radius or Nearest cells, 92 px, Permutations, Count each patient. | b01-b04 | A |
| 20-matrix, 22-blue | 2 The matrix | Colors, the half, the diagonal, the tumor's blue row, gray squares. | c01-c05 | J1 |
| 24-size | 2 | Many types: From and To, Display's Clustered. | c06 | J1 |
| 30-network | 3 The network | Lines, Edges, and that places mean nothing. | d01-d02 | J1 |
| 40-tissue, 42-apart | 4 On the tissue | See in tissue: CD4 and CD8 T cells; CD8 T cells and tumor in CRC_22. | e01-e03 | J1 |
| 50-byimage, 54-group | 5 Does it hold? | A row that agrees, a row with too few cells; images by MMR. | f01-f04 | J1 |
| 56-radii, 58-curves | 5 | Across radii. | f05-f07 | J1 |
| 60-add, 62-pairs | 6 Between groups | 66 pairs by MMR: none passes. | g01-g03 | J1, J2 |
| 64-choose, 66-five | 6 | Between and And: five pairs named first. | g04-g06 | J2, J3 |
| 68-three | 6 | Three groups: By group, Pairs of groups. | g07 | J4 |
| 70-notes, 72-loo | 7 What you can say | The numbers check; Leave one out. | h01-h02 | J2 |
| 75-claim | 7 (scene) | What may be said, and what may not. | h03-h04 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes J1 to J4 from A through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen

- 33 patients, 43 images, 204,829 cells, 11 types, 66 pairs; 35 neighbors a cell within 92 px (30 µm).
- 52 pairs differ from chance. Endothelial with itself 4.4x. Epithelial with Treg 0.19x, CD4 T cell 0.22x, CD8 T cell
  0.32x, below chance in 33 of 33 patients. CD4 with CD8 T cells about 2x.
- CRC_22: 23 of 153 CD8 T cells have an epithelial neighbor (15%). 841 CD4-CD8 pairs, 255 to 373 when shuffled.
- B cell next to T cell can be judged in 22 of 43 images.
- dMMR (5) against pMMR (28): lowest adjusted p 0.53 over 66 pairs. Five named: Epithelial with Macrophage 1.7x,
  0.08. CD8 with CD8 T cells 0.58x goes with there being more CD8 T cells in dMMR.
- Leave one out: 17 of 66 change direction, none of the 20 shown.

## Traps found while filming

- A click right after a scroll key misses: the target is still moving. Leave 0.3 s after the scroll ends.
- The views' sidebar opens one section at a time: From and To (Data) close when Display opens.
- Across radii is computed on the press and kept only while the server runs: 58-curves computes it again off film.
- A step added again after it was dropped is named `interaction_r92_2`: make the states from A, never by dropping.
- An older SCIMAP Pro leaves the half matrix by name whatever Order says.
