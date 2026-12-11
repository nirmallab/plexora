# Wishlist: ideas from PointillViz for Plexora and SCIMAP Pro

Reviewed 2026-12-08 against PointillViz commit `b2a294e`
(https://github.com/lamanno-epfl/PointillViz; preprint
doi:10.64898/2026.12.02.770895).

**License.** PointillViz may be used only by non-profit academic institutions.
Its code must not be copied into Plexora or SCIMAP Pro. Treat every item below
as a design idea to reimplement from scratch.

References point into the PointillViz repository: `HOWTO.md` is its user
guide, `ARCHITECTURE.md` its design notes.

Priority: **P1** do first, **P2** worth doing, **P3** only if cheap. "Gap" says
what our code search found on 2026-12-08.

---

## Plexora (viewer)

### P1. Lens: a live readout of the view
The visible part of the image becomes the selection. As you pan or zoom it
recounts, every frame:
- the cell types in view: share, log2 enrichment over the share those images
  give them, and a binomial z (grey when too few cells to test);
- for a marker, its histogram in view drawn over its histogram everywhere;
- a loupe under the cursor listing what is inside and the distance to the
  nearest cell of each type;
- callouts naming up to three types clearly enriched in view;
- **Freeze**, which turns the view into a region.

Could also be an MCP tool ("what is in this view").
Gap: nothing similar in Plexora.
Ref: `HOWTO.md` › "Under the lens"; `frontend/js/lens.js`.

### P1. Precomputed sliders over every radius / K
Compute a neighbourhood statistic once at every K or radius the slider can
reach. Dragging the slider then swaps results with no recompute. Hovering a
pair shows its curve across all radii with a playhead; clicking pins it and
flashes both types on the tissue. Shows at a glance whether a conclusion
depends on the radius chosen. Fits the SCIMAP notebook views.
Ref: `HOWTO.md` › "Stats" (Colocalization Matrix) and "Cell Communication"
(Proximity, "Drag the radius"); `frontend/js/colocalization.js`.

### P1. Parameter sweep for a step
Run a step once per value of one numeric parameter, in one go. A slider over
the results flips between them; a step the tool refused reads "no result" with
the reason on hover. A cheap robustness check for any notebook step.
Ref: `HOWTO.md` › "Run one" › "Sweep a parameter".

### P2. Draw the reference for a gradient
Draw a line, a free curve or a polygon on the tissue. Cells within a band are
projected onto it, and any feature is profiled along it (smoothed), or around a
polygon in 10 sectors. The drawn shape would be the reference structure passed
to SCIMAP Pro's `sp.spatialGradients` (for example an invasive margin).
Ref: `frontend/js/gradient.js` (header comment).

### P2. Cell-type hierarchy legend
- Legend as a tree, coarse to fine, with a dendrogram on top.
- Colour by any level; every tool's group-by offers the coarser levels too.
- On import, check that the levels nest; for a label under two parents, offer
  to split it by parent or drop its cells, saying how many cells that affects.

Gap: no hierarchy legend in Plexora; SCIMAP Pro draws dendrograms only on
heatmaps.
Ref: `HOWTO.md` › "Types / Niches with a hierarchy" and wizard "Cell Type
Hierarchy"; `ARCHITECTURE.md` › "Hierarchical cell types and niches";
`backend/hierarchy.py`.

### P2. Score a gate against existing labels
A live verdict while the gate is dragged, for example
`12,416 · 5.3% · B cell 31% · recall 14% · κ 0.13`: the gated cells, the share
of the most over-represented type inside the gate, that type's recall, and
Cohen's κ. Numbers resting on fewer than 30 cells are dimmed. Useful for
checking autogate results where cells already carry a phenotype.
Ref: `HOWTO.md` › "Gating — flow cytometry on the tissue";
`frontend/js/gatingMath.js`.

### P2. Depth from the tissue surface (3D)
Fit a surface around the tissue once (concave alpha-shape), then filter cells
by how far inside it they lie, as an alternative to the X/Y/Z clip box. Extends
Plexora's existing surfaces.
Ref: `frontend/js/surfaceDepth.js`; `backend/surface_depth.py`.

### P2. Say which cells every panel counted
Each panel states what it read: "3 of 9 sections, all cells", "50% sample",
"1 cell excluded". Statistics computed on the server always read every cell,
whatever the display draws.
Ref: `HOWTO.md` › "What the numbers count".

### P3. Section strip and montage
A strip of image thumbnails under the canvas: click to show one image,
Ctrl-click to add, Shift-click for a range, group and colour tiles by a
covariate. The montage re-lays itself live; a uniform subsample (stated in the
header) keeps big cohorts fast.
Check first against `render_sections`.
Ref: `HOWTO.md` › "Browsing an atlas".

### P3. Kept views into one multi-panel figure
Keep views while working; export several as one figure with columns, panel
labels (a b c), a scale bar per panel, and each distinct legend drawn once and
tagged with its panels. Resolution is capped at the pixels the views hold.
Check first against the figure_builder plugin.
Ref: `HOWTO.md` › "Screenshots and figures".

### P3. Region A vs region B, compared with its own images
Draw two regions and compare them. The reference for a region's enrichment is
its own images, weighted by how many of its cells fall in each, never a pool of
images with a different make-up.
Ref: `HOWTO.md` › "Polygon lasso"; `ARCHITECTURE.md` › `/api/region_summary`,
`/api/region_compare`.

---

## SCIMAP Pro (analysis)

The first four came from PointillViz's community tool store. Searching SCIMAP
Pro's functions with the same questions found no direct equivalent.

### P1. Percolation of a cell type
Is a cell type one connected mass or many islands? Report the number and size
of connected components of a type's neighbour graph.
Ref: `HOWTO.md` › "The tools in the store" (Cell-Type Percolation).

### P1. Interface coherence
Do two cell types meet along one continuous front, or in scattered specks?
`sp.boundaryAnalysis` describes an interface but does not score this.
Ref: same table (Interface Coherence).

### P2. Tissue permeability
Which cells does one type seal off from the rest of the tissue?
Ref: same table (Tissue Permeability).

### P2. Conditional contact odds
How much does one extra type-B neighbour change the odds that a cell is type A
(a logistic model on neighbour counts)?
Ref: same table (Conditional Contact Odds).

### P2. Bivariate Moran's R with a per-cell map
For a pair of features (ligand–receptor, or two proteins): does one feature
track the other on neighbouring cells? Give a p-value and a signed map of each
cell's contribution, with near-zero cells drawn faint. Each image is centred on
its own mean, so a difference between images is not counted as co-variation.
Ref: `HOWTO.md` › "Cell Communication" (Co-variation); `backend/lr.py`,
`backend/moran.py`.

### P2. Similar features by hotspot overlap
For a chosen feature, find the other features whose hotspots overlap it, and
the annotations that match it.
Ref: `HOWTO.md` › "Spatial Analysis" (Annotation match, Similar spatial
genes); `backend/similar_genes.py`, `backend/annotation_match.py`.

### P2. Alluvial plot between two annotations
Flows between two labelings, for example cluster → phenotype, or before and
after relabelling. Top N levels plus "Other".
Gap: neither product has one.
Ref: `frontend/js/alluvial.js`.

### P3. Check Ripley's cross-L
At what distance does type B accumulate around type A? `sp.spatialColocalization`
already works across several distances; check whether it is cross-L and add it
if not.
Ref: same table (Ripley's Cross-L Function).

---

## Not adopting

- HDBSCAN groups on the UMAP: PointillViz itself says they are not cell types.
- The 3D "expression landscape" (cells as columns).
- Radar and chord charts.
- Transcript and multi-omics features (depth replay, molecule glow, RNA vs
  chromatin): revisit if Xenium becomes a focus.
- Their AI assistant and tool store: ours are further along. One idea to keep
  in mind: a community tool runs on a synthetic dataset and must pass checks
  before it is installed.
