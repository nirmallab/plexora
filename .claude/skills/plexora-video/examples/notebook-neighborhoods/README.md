# Neighborhood detection (narrated tutorial)

A tool in depth, from the notebook series: what a neighborhood is, running it, every view and how to read each, which
neighborhoods come back in every patient and which come from one, naming and joining them, and how to compare them between two
groups and three. This folder rebuilds it with the skill's kit (`../../kit`). Re-run it after a UI change. When a control
moves, fix its selector in `ui.js` or in the take.

```bash
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 30-overlay     # re-record a take, then join
```

It starts from the Compare groups video: its demo folder and its state A (cells named, no spatial step). Build
`../notebook-compare` in the same work dir first, or link its `snaps`, `home` and `lic`. Needs a SCIMAP Pro after 0.1.47
(`sp.domainEnrichment(replicateBy=)`, By image): on 0.1.47 the step runs, but counts images, and has no Count each or By image. Port 8799.

Length 8:20. Chapters: 1:10 run it, 2:01 what each one holds, 3:02 on the tissue, 3:48 does it hold, 5:15 name them,
5:57 between groups, 7:40 what you can say.

## Story

Some cells sit deep in the tumor, some at its edge. The tool finds the edge by itself; is it real? Look at the tissue. Count
the patients. Then compare the groups.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | A circle round a cell, who is inside, a similar mix is a neighborhood; when to use it. | a01-a07 | |
| 10-run | 1 Run it | Cell labels, Neighbors, Radius 92 px, 12 of them, Count each patient. | b01-b05 | A |
| 20-matrix | 2 What each one holds | Against the tissue: a row, a column, red, blue. | c01-c02 | N1 |
| 22-composition, 24-markers | 2 | More than usual is not most; ten and six; Marker heatmap. | c03-c06 | N1 |
| 30-overlay, 32-another | 3 On the tissue | Image overlay in CRC_01, then CRC_04: six is the tumor's border. | d01-d03 | N1 |
| 34-voronoi | 3 | A tile for each cell. | d04 | N1 |
| 40-table, 42-byimage | 4 Does it hold? | In patients, Most from, Overall; By image. | e01-e03 | N1 |
| 44-stable | 4 | Check stability: the edge sits between two others. | e04 | N1 |
| 46-steady | 4 (scene) | The same tissue at 20, 30 and 40 µm. | e05 | |
| 50-related, 52-names, 54-merge | 5 Name them | A suggested join broken up; Use these names; one name on four. | f01-f04 | N2, N2, N3 |
| 60-add, 62-shares | 6 Between groups | Shares by repair status: none passes. | g01-g02 | N3, N4 |
| 64-three, 66-samples, 68-loo | 6 | Three groups: By group, Samples, Leave one out. | g03-g07 | N5 |
| 75-claim | 7 (scene) | What may be said, and what may not. | h01-h02 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`states.sh` makes N1 to N5 from A through the app's own steps; `snap.sh` saves and loads them.

## Facts on screen and in the voice

- 204,829 cells, 43 images, 33 patients with colorectal cancer. 92 px is 30 µm; the form says it reaches about 38 cells.
- The two cells of the opening: 46 neighbors at the edge (23 tumor, 10 macrophages, 10 T cells, 3 others), 51 deep inside, all tumor.
- 12 neighborhoods. With 10 the tumor is one. Epithelial share: domain_10 93%, domain_6 59%. domain_3 is 26% B cells.
- In patients: domain_10 and domain_6 33 of 33, domain_3 6 of 33, domain_0 20 of 33 with 56% of its cells from P27.
- domain_0 fills over 20% of 3 images (CRC_21, 27, 27b), domain_10 of 30 of 43.
- domain_6 cells sit closer to the neighborhoods that are not tumor than domain_10 cells do in 43 of 43 images (medians 15 and
  42 µm; measured outside the app, from the cells' own positions).
- Another radius, still 12: at 40 µm 83% of the cells keep the same kind of neighborhood and the edge is there; at 20 µm 70%,
  and the edge is part of the tumor (`scenes/make_assets.py` runs both). At 20 µm it comes back with 14, not with 13 or 15.
- Check stability calls domain_6 "Sits between", so its Overall is Doubtful.
- dMMR (5) against pMMR (28): none of 9 passes; T cell area median 26% against 12%, adjusted p 0.13.
- dMMR 5, pMMR no recurrence 5, pMMR recurred 23: B cell area 0.033, T cell area 0.045, Tumor center 0.045; no pair of
  groups passes for the B cell area (0.054, 0.076, 0.78). Leave one out: all three keep their direction.

## Traps found while filming

- The colors of the neighborhoods are the app's: 10 is teal and 6 is purple; green is the vessels.
- Samples draws medians: say medians.
- A click right after a scroll key misses: the target is still moving. Leave 0.3 s after the scroll ends.
- The table is long: its takes scroll to the header (`UI.nhead`), and its columns are found by name, for Stable joins them
  only after the check.
- A step added again after it was dropped is named `_2`: make the states from A, never by dropping.
- Views over two lines need `\\s*` in the name ("Image\\s*overlay", "Marker\\s*heatmap", "Leave one\\s*out").
- The Samples axis is a fraction (0.26), not percent: rings placed at 26 miss the plot.
- A cursor parked over a table header opens its tooltip: park it in the margin.
