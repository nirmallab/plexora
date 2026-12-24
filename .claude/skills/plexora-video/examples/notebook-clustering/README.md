# Cell types by clustering (narrated tutorial)

Video 5 of the notebook series (4 is `../notebook-gating`, cell types by gating, on other data; this one has video 3's five
skin samples). This
folder rebuilds it from nothing with the skill's kit (`../../kit`). Re-run it after a UI change. When a control
moves, fix its selector in `ui.js` or in the take's storyboard.

```bash
PLEXORA_DEMO_TABLES=<folder with the five samples' cell tables> \
PLEXORA_DEMO_IMAGE=<Sample 5's image> PLEXORA_DEMO_MASK=<Sample 5's mask> \
PLEXORA_PYTHON=<plexora env python> [PV_SCIMAPPRO=<a newer SCIMAP Pro>] [PV_GATED_H5AD=<video 4's last data>] \
  bash build.sh <work dir>                       # draft (DSF 1)
  bash build.sh <work dir> --final               # DSF 3
  bash build.sh <work dir> --scenes-only --no-join   # side by side with --apps-only --no-join, then --join-only
  bash build.sh <work dir> --only 60-name        # re-record a take, then join
```

The output goes in the work dir: `Plexora-Notebook-Clustering-1080p.mp4`, a `-720p.mp4` send copy, and a `.vtt` of
the narration. It has its own port (8795), demo folder and data root, so it can be built beside video 4.

Length 6:42. Chapters start at 0:24, 1:22, 1:50, 2:17, 3:22, 4:53 and 6:02.

## Story

Correct the samples, make more clusters than there are cell types, look at their markers, join them by hand, name
them, check them. The knowledge base names each cluster, says how sure it is, and says why; the person decides.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | The cells leave the tissue for a UMAP and are grouped. What is cluster 33? | a01-a03 | |
| 10-add | 1 Correct the samples | Clustering added; it warns of a slide effect. | b01-b02 | A |
| 15-why | 1 | Uncorrected: a cluster of 7,768 cells, all from Sample 3. | b03 | U |
| 20-batch | 1 | Batch correction added by its button; all 35 markers kept, run. | b04-b07 | A1 |
| 25-mixed | 1 | Before and after, by sample. | b08 | B1 |
| 30-cluster | 2 Cluster the cells | Resolution 1.3, run: 50 clusters, on purpose. | c01-c03 | B1 |
| 35-markers | 3 Look at the markers | The heatmap, cluster 33's FOXP3, then its violins. | m01-m03 | C13 |
| 40-tree | 4 Group the clusters | Related clusters: the cut, and the groups corrected by hand. | t01-t06 | V |
| 45-kb | 5 The knowledge base (scene) | How cluster 33 gets its name, and why CD8 counts for less. | d01-d05 | |
| 50-check | 5 | The card, the wording, Images and Stable. | e01-e04 | C13 |
| 55-merge | 6 Name the groups | Merge fills Name groups. | f01 | M |
| 60-name | 6 | Accept suggestions, then cluster 26 by hand: CD20 makes it a B cell. | f02-f04 | M2 |
| 65-saved | 6 | Every cluster named, saved: eleven groups. | f05-f06 | D |
| 70-tissue | 6 | The names on the tissue. | g01 | N |
| 75-umap | 6 | The UMAP. | g02 | N |
| 80-compare | 7 Clustering or gating (scene) | The two sets of names side by side; when to use which. | h01-h03 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`state.sh` makes state A (the notebook as video 3 left it), `states.sh` the rest, each through the app's own
steps; `snap.sh` saves and loads them.

## Facts on screen

- 358,971 cells pass video 3's quality step. All 35 markers are used; background, autofluorescence and the nuclear
  stains were left out when the tables were read.
- `tree.json` holds the corrections to the tree's groups, `names.json` the names of the 50 clusters.
- Cluster 26 is named by hand: the knowledge base does not know this panel's spelling CD20L (nor HLADRL, HLAABCL,
  PCNAL). Cluster 44 (57 cells, CD138) is kept apart as plasma cells.
- The 73% is the share of the cells named by both gating and clustering that got the same name (`scenes/agree.json`,
  computed by `scenes/make_assets.py` when `PV_GATED_H5AD` points at the gated data of the first cut of video 4,
  which was on these samples).
- Cluster 33's shares (CD3 99%, CD4 100%, FOXP3 99%, CD8 61%) and its confidence are read from the notebook's data.
- A dot plot needs gates, so an ungated clustering offers violins instead.

## Traps found while filming

- The recorder hides a ring whose target is covered. A helper element drawn for a ring (`UI.part`, `UI.sugCol`)
  must take pointer events, and be removed before the cursor needs what is under it.
- After a run the step is a different height. Scroll with `null` until the `wait` cue is over, then to a number.
- Put the `wait` cue right after the press: anything filmed before it shows the step while it is still empty.
