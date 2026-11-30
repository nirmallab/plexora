# WP18a: the 38 acceptance checks

The checks are in `../review/r1/principles.yaml` (`acceptance_checks`). The n-th check of principle PR-k is `PR-k.n`.

- Python: `tests/test_acceptance.py`, `test_pr_<k>_<n>_…`, with the real SCIMAP Pro. It runs against two notebooks built
  over the page's routes: one image of 3,000 cells, and three images of 1,500 cells with 12 clusters.
- Browser: `acceptance_cdp.mjs`, run on instance `wp18a` (port 8858) at 1440 and 1100 px. Screenshots are in the
  session scratchpad, `review/shots/wp18a/`.

Results (2026-11-30): **35 pass, 3 fail.** The 3 failing checks are pinned as strict xfails, with the reason. "Fixed"
means the check failed first and WP18a fixed it.

| Check | How it is checked | Result | Screenshot |
|---|---|---|---|
| PR-1.1 download = page | Heatmap and Sizes: the group order in `/draw` against the SVG download, plus the bar colours | pass (fixed: heatmap `orderRow`, bars `orderXAxis`/`orderYAxis` in natural order) | |
| PR-1.2 no shared label | A second k-means k=4 step gets its own label; the first step's `/draw` is byte-identical before and after | pass | |
| PR-1.3 no stale figure | A run's write stamp is changed, then the view is drawn again (`figures.draw` is counted) | pass for the stamp path; see note 1 | |
| PR-1.4 "N of M cells" | Violin with `SPREAD_POINTS`=200: the note says "200 of up to … cells" | pass | |
| PR-1.5 call reproduces | Every plot and compute view's `call` is run in a clean subprocess on a copy of the working file | pass | |
| PR-1.6 statistic named | Heatmap colour bar under Marker, Group and None scaling: "z-score", or "mean" with no "z-score" | pass | |
| PR-2.1 inputs stay | A later clustering is run; every finished step's params and choice defaults stay the same | pass | |
| PR-2.2 own output | No choice or default of any step is its own output | pass | |
| PR-2.3 skipped check named | The quality headline names the stain check it skipped, and names DNA1 when Prepare left it out | pass (fixed: `checks.no_stain`) | |
| PR-2.4 no silent rerun | A setting is changed; nothing runs and no run id changes | pass | |
| PR-2.5 new defaults shown | Every `NEW_STEP_PARAMS` key shows in the step's chips | pass | |
| PR-3.1 top items by default | The violin opens on the step's top markers, names them, and does not open on the first markers | pass (fixed) | |
| PR-3.2 pooling said | On 3 images, every plot's note or title says how it treats the images | pass (fixed: `_pooling_note`) | |
| PR-3.3 pickers on the plot | Every single-item control (image, group, target, markers of a spread) is in `quick` | pass (fixed: Top markers' Group) | |
| PR-3.4 sample groups only | Compare's "by" offers no step output or QC flag | pass | |
| PR-3.5 all groups | Top markers opens on "each group" | pass | |
| PR-4.1 natural order | Every category axis and legend of every default plot on 12 clusters | pass (fixed: bar charts) | |
| PR-4.2 colours kept | Name groups (rename + merge) keeps each group's colour | pass | |
| PR-4.3 one reading | Heatmap and violin say the same "Reads …" | pass | |
| PR-4.4 drill draws | "Only" on each category axis and every action of each view, drawn | pass, except SCIMAP Pro's per-image interaction subset (strict xfail) | |
| PR-4.5 honest hints | No view hint or guide says "drag the line" outside the gate | pass | |
| PR-4.6 axis titles | An axis of images is titled "Image" | pass (fixed: `_image_axes`) | |
| PR-5.1 no axis of one image | No default panel of a one-image notebook has an image axis | pass (fixed: "Cells of each kind"; Quality opens on the tissue map) | |
| PR-5.2 units | Distance titles, axes and colour bars carry px or µm; colour bars are named | pass | |
| PR-5.3 3:1 contrast | SCIMAP Pro's `categoryColors` for 6-28 categories against white | **fail** (strict xfail): Okabe-Ito yellow, orange and sky blue, and Vega 20's pastels, fall below 3:1. The colours are SCIMAP Pro's | |
| PR-5.4 higher only, no constant column | Top markers have AUROC > 0.5; no table column is the same on every row | pass (fixed: "% of group" and "% difference" dropped when constant) | |
| PR-5.6 0.0% with counts | `headlines.share_text` and the Clustering headline: "24 cells (<0.1%)" | pass (fixed; the page's `pct()` shows "<0.1%") | |
| PR-6.1 Compare never pre-selects | `by` is unset; the strip asks for confirmation; a patient-named column is never proposed | pass (fixed: `_UNIT_NAME`) | M3-compare-confirm |
| PR-6.2 nuclear only | Only nuclear-looking channels are offered; with none, the field says why | pass (fixed) | |
| PR-6.3 from the file | A label column that came with the CSV is offered and marked "from the file" | pass (fixed: `from_file`) | |
| PR-6.4 radius default + consequence | New radius = 2 × the median spacing; one line under Radius and Nearest | pass (fixed); live: "Cells are 12 px apart here …" | M7-interaction-form |
| PR-6.5 pixel-size question | The data card's positions row on images with no pixel size | **fail** (strict xfail): the approved card (M8) asks only on implausible spacing; this needs the owner's word | M8-data-card |
| PR-7.1 errors stay | CDP: a refused step, read after 6 s; no toast holds the text | pass | M14-error-on-step |
| PR-7.2 no overlay on data | CDP: each visible tissue-map legend's overlap with its canvas is 0 px² | pass | M9-xenium |
| PR-7.3 no modal over results | CDP: no scrim on a notebook with 6 finished steps; plus `test_pr_7_3_…` | pass (fixed: `workflow.view` opens Custom) | M1-steps |
| PR-7.4 focus returns | CDP: focus a step button, open a dialog, Escape; focus is back on the button | pass | |
| PR-7.5 no jump | CDP: fold and unfold Find markers. The step above stays; the one below moves by exactly the fold | pass, fold only; see note 2 | |

Notes:
1. PR-1.3 says "any change to the working file (mtime)". Plexora keys its caches on the content stamps a run wrote
   (PRINCIPLES-04), not on the file's mtime. Every step writes the file, so keying on mtime would redraw every figure
   after every step. A write from outside Plexora (a script editing the .h5ad while the app runs) leaves no stamp. It is
   neither seen nor marked Outdated.
2. PR-7.1 forced a refused step only. A failing export, Run all with a blocked step and a Compute failure were not
   forced. PR-7.5 measured fold and unfold only, not a redraw of a panel.
