# Cell types by clustering (narrated tutorial)

Video 5 of the notebook series (4 is `../notebook-gating`, cell types by gating, on the same five samples). This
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

Length 5:41. Chapters start at 0:23, 1:26, 1:54, 2:30, 3:23, 4:05 and 5:10.

## Story

The samples are corrected first, because clusters of uncorrected values follow the sample. The knowledge base is
the point again: it names each cluster, says how sure it is, and says why. The names are then checked, by hand and
on the tissue.

| Take | Chapter | What happens | Voice | State |
|---|---|---|---|---|
| 00-intro | (scene) | The cells leave the tissue for a UMAP and are grouped. What is cluster 4? | a01-a03 | |
| 10-add | 1 Correct the samples | Clustering added; it warns of a slide effect. | b01-b02 | A |
| 15-why | 1 | Uncorrected: a cluster of 7,727 cells, all from Sample 3. | b03 | U |
| 20-batch | 1 | Batch correction added by its button, 14 markers chosen, run. | b04-b07 | A1 |
| 25-mixed | 1 | Before and after, by sample. | b08 | B1 |
| 30-cluster | 2 Cluster the cells | Resolution 0.6, run: 19 clusters, with names. | c01-c03 | B1 |
| 35-resolution | 3 The resolution | One cluster of T cells; at 1.0, CD4 and CD8 come apart. | c04-c07 | C06 |
| 45-kb | 4 The knowledge base (scene) | How cluster 4 gets its name, and why CD163 counts for less. | d01-d05 | |
| 50-check | 5 Check the names | The card, the wording, Images and Stable. | e01-e04 | C10 |
| 60-name | 6 Name the clusters | Accept suggestions, then cluster 7 by hand: the eye, its markers, its name. | f01-f03 | C10 |
| 65-saved | 6 | Every cluster named, saved: ten groups. | f04-f05, g01 | D |
| 70-tissue | 6 | The names on the tissue. | (g01) | N |
| 75-umap | 6 | The UMAP. | g02 | N |
| 80-compare | 7 Gating or clustering (scene) | The two sets of names side by side; when to use which. | h01-h03 | |
| 90-end | (scene) | The three things to remember, then the logo card. | z01 | |

## State between takes

`state.sh` makes state A (the notebook as video 3 left it), `states.sh` the rest, each through the app's own
steps; `snap.sh` saves and loads them.

## Facts on screen

- 358,971 cells pass video 3's quality step. The 14 markers are those that say what a cell is.
- `names.json` holds the names given to the 29 clusters. They follow the suggestions, except where the markers or
  video 4's gates say otherwise (cluster 7: suggested Epithelial?, 97% melanocytic by gating).
- The 84% is the share of the 243,152 cells named by both videos that got the same name (`scenes/agree.json`,
  computed by `scenes/make_assets.py` when `PV_GATED_H5AD` is given).
- Cluster 4's shares (CD4 99%, CD45 99%, CD3 97%, CD163 59%) and its confidence are read from the notebook's data.

## Traps found while filming

- The recorder hides a ring whose target is covered. A helper element drawn for a ring (`UI.part`, `UI.sugCol`)
  must take pointer events, and be removed before the cursor needs what is under it.
- Clustering reads a correction whole, so markers are chosen in Batch correction, not in Clustering.
- After a run the step is a different height. Scroll with `null` until the `wait` cue is over, then to a number.
