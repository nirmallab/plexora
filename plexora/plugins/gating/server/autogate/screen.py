"""The panel screen (engine v6): every marker's gate checked against the other
markers' gates at once, from numbers alone.

A look judges one marker's cells near one gate, and its reader is the limit
there: E0.5 found Opus at chance on near-gate cells, a second reader adding
nothing (bench/CANDIDATES_PLAN.md). What a look cannot see, the rest of the
panel can. A panCK gate that calls 40 % of the T cells, B cells and endothelium
positive, or a CD11c gate that calls half the T cells positive, is wrong
whatever the cells near the gate look like (LSP35766A, 2026-12-01: both, and
Ecadherin, CD19, judged so by the person after a v5 run left 26 of 36 markers
"for review").

**The screen never sets or moves a gate.** The background and exclusive-
background checks were rejected as gate rules (GATING_ENGINE_V2.md section 5,
bench/PIXEL_EVIDENCE.md). It says which markers to look at again, which way
their gate is suspected to be wrong, whether the stain itself is suspected,
and the evidence, in words. A person decides: in a session the suspects head
the review list (`start`, `review_order`), and nothing is reopened.

Evidence, per marker, each from the panel's relations (`hierarchy.relations`
on the session's overlaid panel) and the other markers' gates:

- **exclusive**: the marker called positive in an exclusive partner's clear
  positives. Only partner cells with no marker-only neighbour count
  (`PARAMS["isolation_diameters"]`), so spill from a touching cell is not
  read as a wrong gate. Suggests the gate is too low.
- **subset**: the marker's positives mostly outside the population a subset
  edge nests them in (biocognia-markers' gate check, `subset_min`). Too low.
- **reference**: a population expected to carry the marker (a child, or a
  coexpressed partner) mostly called negative. Too high.
- **boundary**: where those positive and negative reference populations place
  the boundary (`biocognia_markers.uncertainty.reference_evidence`: robust
  medians, a spatial-block bootstrap interval), against the gate.
- **separation**: the marker no brighter in the cells expected to carry it
  than in the cells that must lack it (AUC): the stain is suspected.
- **background**: the gate below the marker's background ceiling.
  Corroborating only: its weight alone never makes a suspect.
- **edge**: the positives crowded along the image's edge. Stain suspected.

A partner's clear positives are its positive cells at least
`PARAMS["clear_margin"]` above its gate and above the median of its
positives, so a partner whose own gate is a little off still names its real
cells. A partner the first pass suspects of a failed stain is left out as a
reference in the second (`screen`): such a stain names no population.

Every constant below is `[cal]`: set before any data was scored, changed only
by hand with a VERSION bump and a bench (GATING_ENGINE_V2.md rule 7)."""

from __future__ import annotations

import numpy as np

#: 1: as planned (GATING_ENGINE_V6_PLAN.md); failed Phase 1 (lsp11385: 10 of 33 of the person's gates flagged).
#: 2: two independent pieces of evidence; the boundary and background never count (`_verdict`).
#: 3: a marker positive in most cells reads its exclusive partners' cells unisolated (`everywhere`): a gate deep
#:    in its background was never suspected (the synthetic scene's CD20 at 84 % positive). Set on that scene,
#:    then checked on lsp11385 and LSP35766A.
VERSION = "3"

PARAMS = {
    "clear_margin": 0.2,          # table units (log): a partner's clear positives sit this far above its gate
    "min_reference": 100,         # the fewest reference cells a test reads
    "sample": 20_000,             # the most reference cells one test reads (seeded)
    "excl_share": 0.2,            # share of an exclusive partner's isolated clear positives called positive...
    "excl_ratio": 0.5,            # ...and at least this share of the marker's own positive fraction
    "isolate": True,              # read exclusive partners' cells only away from marker-only cells
    "isolation_diameters": 1.5,   # no marker-only cell within this many cell diameters: isolated
    "everywhere": 0.5,            # (VERSION 3) a marker positive in this share of cells: isolation cannot work
    "inside_min": 0.5,            # a positive reference's clear cells the marker should call
    "subset_min": 0.35,           # biocognia_markers.scoring.GATE_CHECK["subsetMin"]
    "subset_min_cells": 50,       # ...["subsetMinCells"]
    "fail_auc": 0.75,             # own vs other lineage separation below this: stain suspected
    "boundary_margin": 0.1,       # a boundary interval this far past the gate is evidence
    "edge_band": 0.03,            # the outer share of the image's extent read as its edge
    "edge_ratio": 3.0,            # positives this many times as crowded there as all cells
    "edge_min": 30,
    "background_weight": 0.3,
    "suspect": 0.6,               # summed evidence that makes a suspect
    "failed": 0.8,                # summed stain evidence that makes a stain suspect
    "min_item": 0.3,              # (VERSION 2) a piece of evidence weaker than this does not count
    "independent": 2,             # (VERSION 2) independent pieces a suspect needs
}
#: An edge's confidence as evidence weight; a derived relation counts less.
GRADE = {"high": 1.0, "moderate": 0.7, "low": 0.4}
DERIVED = 0.6

DIRECTIONS = ("low", "high", "failed")


# -- the panel's relations ----------------------------------------------------------------------------------------


def references(panel, marker, gated):
    """{negative, positive, parent}: the marker's partners that are gated, each [(partner, weight, relation)].
    `negative`: exclusive partners; `positive`: populations expected to carry the marker (a subset nested in
    it, a coexpressed partner); `parent`: populations a subset edge nests the marker in."""
    from plexora.plugins.gating.server.autogate import hierarchy

    entries = panel.get("entries") or {}

    def lists(a, b):
        return any(p.get("marker") == b and p.get("relation") == "coexpressed"
                   for p in (entries.get(a) or {}).get("partners") or ())

    out = {"negative": [], "positive": [], "parent": []}
    for r in hierarchy.relations(panel, marker):
        other = r["marker"]
        if other not in gated:
            continue
        weight = GRADE.get(r.get("confidence"), GRADE["low"]) * (DERIVED if r.get("derived") else 1.0)
        if r["relation"] == "exclusive":
            out["negative"].append((other, weight, "exclusive"))
        elif r["relation"] == "coexpressed":
            # A coexpressed edge read beneath one side (`under`, vocabulary.py) is listed on that side only:
            # CD4 lists CD3E, so CD4's positives sit inside CD3E's, and CD3E's are no reference for CD4 (most
            # are CD8 T cells). An edge listed on both sides holds both ways.
            mine, theirs = lists(marker, other), lists(other, marker)
            if mine and not theirs:
                out["parent"].append((other, weight, "coexpressed"))
            else:
                out["positive"].append((other, weight, "coexpressed"))
        elif r["relation"] == "subset":
            if r.get("direction") == "reverse":
                out["positive"].append((other, weight, "subset"))
            else:
                out["parent"].append((other, weight, "subset"))
    return out


# -- the measurements ---------------------------------------------------------------------------------------------


class _Panel:
    """Row-aligned positives, clear positives and fractions for every gated marker, computed once -- in each
    marker's fit space (`profile.Column`: log1p of raw intensities, a logged table as it stands), where the
    margins in `PARAMS` are log units. `gates` are in table units (a session's), or already in fit space
    (`gates_in="fit"`: a person's gates kept in log units over a raw table); `self.gates` holds them in fit
    space."""

    def __init__(self, ds, gates, gates_in="table"):
        from plexora.agent import gate_rule
        from plexora.plugins.gating.server.autogate import cells as cellmod
        from plexora.plugins.gating.server.autogate import profile as profmod

        self.ds = ds
        self.c = cellmod.cells(ds)
        self.gates, self.cols = {}, {}
        self.values, self.finite, self.pos, self.clear, self.fraction = {}, {}, {}, {}, {}
        for marker, g in gates.items():
            col = profmod.column(ds, marker)
            self.cols[marker] = col
            v = col.to_fit(cellmod.values(ds, marker))
            finite = np.isfinite(v) & self.c.valid
            low, high = float(g["low"]), g.get("high")
            if gates_in != "fit":
                low = float(col.to_fit(low))
                high = None if high is None else float(col.to_fit(high))
            high = float(np.nanmax(v)) if high is None else float(high)
            self.gates[marker] = {"low": low, "high": high}
            pos = gate_rule.passes(v, low, high) & finite
            self.values[marker], self.finite[marker], self.pos[marker] = v, finite, pos
            n = int(finite.sum())
            self.fraction[marker] = float(pos.sum() / n) if n else 0.0
            if pos.any():
                floor = max(low + PARAMS["clear_margin"], float(np.nanmedian(v[pos])))
                self.clear[marker] = pos & (v >= floor)
            else:
                self.clear[marker] = pos
        self._diameter = None

    def fit(self, marker, value):
        """A table-unit value of `marker` in its fit space."""
        return float(self.cols[marker].to_fit(value))

    def diameter(self):
        if self._diameter is None:
            from plexora.plugins.gating.server.autogate import bivariate

            self._diameter = bivariate._cell_diameter(self.c)
        return self._diameter

    def isolated(self, rows, flags):
        """Of `rows`, those with no `flags` cell within `isolation_diameters` cell diameters."""
        from plexora.plugins.gating.server.autogate import cells as cellmod
        from plexora.plugins.gating.server.autogate import kernels

        if not rows.shape[0]:
            return rows
        radius = PARAMS["isolation_diameters"] * self.diameter()
        grid = cellmod.grid(self.ds, max(radius, self.c.radius_px()))
        _n, flagged = kernels.neighbour_counts(grid, query=rows, flags=flags & self.c.valid, radius=radius)
        return rows[flagged == 0]


def _sample(rows, seed):
    from plexora.plugins.gating.server.autogate import cells as cellmod

    return cellmod.seeded_subset(rows, PARAMS["sample"], seed) if rows.shape[0] > PARAMS["sample"] else rows


def _auc(x, y):
    from scipy.stats import rankdata

    x, y = x[np.isfinite(x)], y[np.isfinite(y)]
    if not x.size or not y.size:
        return None
    r = rankdata(np.concatenate([x, y]))
    return float((r[:x.size].sum() - x.size * (x.size + 1) / 2.0) / (x.size * y.size))


def _blocks(c, rows=None, n=8):
    """Each cell's square of an n x n grid over the image (the bootstrap's spatial blocks)."""
    xs, ys = c.xs, c.ys
    ok = c.valid
    x0, x1 = np.nanmin(xs[ok]), np.nanmax(xs[ok])
    y0, y1 = np.nanmin(ys[ok]), np.nanmax(ys[ok])
    bx = np.clip(((xs - x0) / max(x1 - x0, 1e-9) * n).astype(np.int64, copy=False), 0, n - 1)
    by = np.clip(((ys - y0) / max(y1 - y0, 1e-9) * n).astype(np.int64, copy=False), 0, n - 1)
    return np.where(ok, by * n + bx, -1)


def _evidence(m, kind, direction, strength, partner=None, **detail):
    return {"kind": kind, "direction": direction, "strength": round(float(strength), 3),
            **({"partner": partner} if partner else {}),
            **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in detail.items()}}


def _marker_evidence(P, m, refs, *, background=None, seed=0):
    """Every piece of evidence about marker `m`'s gate, from the references given."""
    out = []
    v, pos, finite = P.values[m], P.pos[m], P.finite[m]
    f_m = P.fraction[m]
    gate = float(P.gates[m]["low"])

    # exclusive: the marker in an exclusive partner's isolated clear positives
    negatives = []
    for p, w, _rel in refs["negative"]:
        rows = _sample(np.flatnonzero(P.clear[p] & finite), seed)
        if PARAMS["isolate"]:
            kept = P.isolated(rows, pos & ~P.pos[p])
            # A marker called positive in most cells -- a gate deep in its background -- leaves no partner cell
            # away from its positives by chance alone: read the partner's cells as they are (VERSION 3). Below
            # that, a partner with too few isolated cells is no reference (dense immune tissue, lsp11385: the
            # fallback there flagged 5 of the person's 33 gates).
            if kept.shape[0] >= PARAMS["min_reference"] or f_m < PARAMS["everywhere"]:
                rows = kept
        if rows.shape[0] < PARAMS["min_reference"]:
            continue
        negatives.append(rows)
        share = float(pos[rows].mean())
        ratio = share / f_m if f_m > 0 else 0.0
        if share >= PARAMS["excl_share"] and ratio >= PARAMS["excl_ratio"]:
            strength = w * min(1.0, share / (2 * PARAMS["excl_share"]))
            out.append(_evidence(m, "exclusive", "low", strength, p, share=share, ratio=ratio,
                                 n=int(rows.shape[0])))

    # subset: the marker's positives inside the population that nests them
    n_pos = int(pos.sum())
    for p, w, _rel in refs["parent"]:
        if n_pos < PARAMS["subset_min_cells"]:
            break
        inside = float((pos & P.pos[p]).sum() / n_pos)
        if inside < PARAMS["subset_min"]:
            strength = w * min(1.0, (PARAMS["subset_min"] - inside) / PARAMS["subset_min"] * 2)
            out.append(_evidence(m, "subset", "low", strength, p, inside=inside, n=n_pos))

    # reference: populations expected to carry the marker, called negative
    positives = []
    for p, w, rel in refs["positive"]:
        rows = _sample(np.flatnonzero(P.clear[p] & finite), seed)
        if rows.shape[0] < PARAMS["min_reference"]:
            continue
        positives.append(rows)
        inside = float(pos[rows].mean())
        if inside < PARAMS["inside_min"]:
            strength = w * min(1.0, (PARAMS["inside_min"] - inside) / PARAMS["inside_min"] * 2)
            out.append(_evidence(m, "reference", "high", strength, p, inside=inside, relation=rel,
                                 n=int(rows.shape[0])))

    # separation and boundary: the marker in cells that carry it against cells that lack it
    if positives and negatives:
        pos_rows = np.unique(np.concatenate(positives))
        neg_rows = np.setdiff1d(np.unique(np.concatenate(negatives)), pos_rows)
        if pos_rows.shape[0] >= PARAMS["min_reference"] and neg_rows.shape[0] >= PARAMS["min_reference"]:
            auc = _auc(v[pos_rows], v[neg_rows])
            weight = max(w for _p, w, _r in refs["positive"])
            if auc is not None and auc < PARAMS["fail_auc"]:
                strength = weight * min(1.0, (PARAMS["fail_auc"] - auc) / (PARAMS["fail_auc"] - 0.5) + 0.5)
                out.append(_evidence(m, "separation", "failed", strength, auc=auc,
                                     n_positive=int(pos_rows.shape[0]), n_negative=int(neg_rows.shape[0])))
            boundary = _boundary(P, m, pos_rows, neg_rows, gate, seed)
            if boundary is not None:
                lo, hi = boundary.get("low"), boundary.get("high")
                if boundary.get("status") == "ok" and lo is not None and hi is not None:
                    if lo > gate + PARAMS["boundary_margin"]:
                        strength = weight * min(1.0, (lo - gate) / 0.3)
                        out.append(_evidence(m, "boundary", "low", strength, boundary=boundary["boundary"],
                                             interval=[round(lo, 3), round(hi, 3)]))
                    elif hi < gate - PARAMS["boundary_margin"]:
                        strength = weight * min(1.0, (gate - hi) / 0.3)
                        out.append(_evidence(m, "boundary", "high", strength, boundary=boundary["boundary"],
                                             interval=[round(lo, 3), round(hi, 3)]))
                elif boundary.get("status") == "references_not_separated":
                    out.append(_evidence(m, "boundary", "failed", weight, status=boundary["status"]))

    # background: corroborating only (`backgrounds` are in table units)
    ceiling = (background or {}).get("ceiling")
    if ceiling is not None and gate < P.fit(m, ceiling):
        out.append(_evidence(m, "background", "low", PARAMS["background_weight"], ceiling=float(ceiling)))

    # edge: positives crowded along the image's edge
    if n_pos >= PARAMS["edge_min"]:
        c = P.c
        ok = c.valid & finite
        x0, x1 = np.nanmin(c.xs[ok]), np.nanmax(c.xs[ok])
        y0, y1 = np.nanmin(c.ys[ok]), np.nanmax(c.ys[ok])
        band = PARAMS["edge_band"]
        dx, dy = (x1 - x0) * band, (y1 - y0) * band
        edge = ok & ((c.xs < x0 + dx) | (c.xs > x1 - dx) | (c.ys < y0 + dy) | (c.ys > y1 - dy))
        base = float(edge[ok].mean()) or 1e-9
        share = float(edge[pos].mean())
        if share / base >= PARAMS["edge_ratio"] and int((edge & pos).sum()) >= PARAMS["edge_min"]:
            out.append(_evidence(m, "edge", "failed", 0.5, share=share, base=base))
    return out


def _boundary(P, m, pos_rows, neg_rows, gate, seed):
    try:
        from biocognia_markers import uncertainty
    except ImportError:          # an older biocognia-markers: the other evidence still stands
        return None
    v = P.values[m]
    positive = np.zeros(v.shape[0], dtype=bool)
    negative = np.zeros(v.shape[0], dtype=bool)
    positive[pos_rows] = True
    negative[neg_rows] = True
    return uncertainty.reference_evidence(v, positive, negative, block=_blocks(P.c),
                                          rng=np.random.default_rng(seed), name=m, gate=gate)


#: Evidence that never counts toward a suspect (VERSION 2): the background check is corroborating only, and
#: the reference boundary sat below the person's gate on every lineage marker it judged (lsp11385 CD3e by
#: 0.85, CD45, CD163, CD68; LSP35766A Ecadherin) -- the person gates stricter than where two lineages' values
#: cross, as the rejected exclusive-background check found (bench/PIXEL_EVIDENCE.md).
NOT_COUNTED = ("background", "boundary")


def _verdict(evidence):
    """(direction, score, sums). A suspect needs two independent pieces of evidence (VERSION 2): one relation
    can be wrong in a tissue (lsp11385: SOX9 and NGFR, each flagged by CD45 alone at the person's gates), two
    rarely are. Independent: different partners, or a test with no partner (separation, edge)."""
    counted = [e for e in evidence if e["kind"] not in NOT_COUNTED and e["strength"] >= PARAMS["min_item"]]
    sums = {d: 0.0 for d in DIRECTIONS}
    for e in counted:
        sums[e["direction"]] += e["strength"]
    sources = {e.get("partner") or e["kind"] for e in counted}
    score = round(sum(sums.values()), 3)
    if len(sources) < PARAMS["independent"]:
        return None, score, sums
    if sums["failed"] > 0 and sums["failed"] + sums["high"] >= PARAMS["failed"]:
        # A stain suspect: its references do not separate (or its positives sit on the edge), and its expected
        # carriers are called negative or another test agrees.
        return "failed", score, sums
    best = max(("low", "high"), key=lambda d: sums[d])
    other = "high" if best == "low" else "low"
    if sums[best] >= PARAMS["suspect"]:
        if sums[other] >= PARAMS["suspect"]:
            return "mixed", score, sums
        return best, score, sums
    return None, score, sums


# -- the screen ---------------------------------------------------------------------------------------------------


def screen(ds, panel, gates, *, backgrounds=None, markers=None, seed=0, exclude=None, prepared=None,
           gates_in="table") -> dict:
    """{version, markers: {marker: {direction, score, sums, evidence, fraction}}, ranked, suspects}.

    `gates`: {marker: {low, high}} for every gated marker (failed stains left out), in table units unless
    `gates_in="fit"` (`_Panel`). `markers`: the markers to judge (default all gated); the others still serve
    as references. `exclude`: markers never used as a reference (default: two passes, the first pass's stain
    suspects left out in the second). `backgrounds`: {marker: {ceiling}} in table units (the scored start's
    `background`)."""
    P = prepared or _Panel(ds, gates, gates_in)
    subjects = [m for m in (markers or gates) if m in gates]
    backgrounds = backgrounds or {}

    def judge(skip):
        usable = {m for m in gates if m not in skip}
        out = {}
        for m in subjects:
            refs = references(panel, m, usable)
            ev = _marker_evidence(P, m, refs, background=backgrounds.get(m), seed=seed)
            direction, score, sums = _verdict(ev)
            out[m] = {"direction": direction, "score": round(score, 3),
                      "sums": {k: round(v, 3) for k, v in sums.items()},
                      "evidence": sorted(ev, key=lambda e: -e["strength"]),
                      "fraction": round(P.fraction[m], 4)}
        return out

    if exclude is None:
        # Only a suspected stain stops a marker being a reference: a gate that is merely off still names its
        # real cells through its clear positives, and leaving every suspect out removes exactly the partners
        # that carry the evidence (LSP35766A: CD3E against panCK and CD11c).
        first = judge(set())
        exclude = {m for m, r in first.items() if r["direction"] == "failed"}
        result = judge(exclude)
        for m, r in result.items():
            r["first_pass"] = first[m]["direction"]
    else:
        result = judge(set(exclude))
    ranked = sorted((m for m in result if result[m]["direction"]), key=lambda m: -result[m]["score"])
    return {"version": VERSION, "markers": result, "ranked": ranked,
            "suspects": {m: result[m]["direction"] for m in ranked}, "excluded_references": sorted(exclude)}


def gates_of(units, which="final") -> dict:
    """{marker: {low, high}} from a session's units: `final` (written), `base` (the scored start, else the
    start, else the Auto gate) or `gmm`. Failed stains and markers with no such gate are left out."""
    out = {}
    for u in units:
        if u.get("state") in ("technically_failed", "no_positive_population"):
            continue
        if which == "final":
            low = u.get("final")
        elif which == "gmm":
            low = u.get("gmm")
        else:
            low = ((u.get("scoring") or {}).get("proposal")
                   or (u.get("start") or {}).get("low") or u.get("gmm"))
        if low is None:
            continue
        high = (u.get("written") or [None, None])[1] or u.get("high")
        out[u["marker"]] = {"low": float(low), "high": None if high is None else float(high)}
    return out


def backgrounds_of(units) -> dict:
    return {u["marker"]: (u.get("scoring") or {}).get("background") or {} for u in units}


# -- in a session (engine v6) -------------------------------------------------------------------------------------

#: The states whose written gate the screen judges: accepted, or written for review at the best gate reached.
SCREENED_STATES = ("accepted", "accepted_low_confidence", "manual_review_recommended",
                   "insufficient_information", "not_binary")
#: What a flag says of a suspect, by the direction the screen suspects.
SUSPECTED = {"low": "the gate is likely too low", "high": "the gate is likely too high",
             "failed": "the stain itself may have failed"}


def start(engine) -> bool:
    """Screen the panel once every marker has closed (engine v6), and flag its suspects for a person: True
    when it ran now, False when it is not yet due or already done.

    Nothing is reopened, and no gate, state or confidence changes. A flagged marker carries `screen` (the
    direction suspected, the evidence, in words), and the record's `screen` keeps per image the suspects
    ranked and the evidence; `review_order` puts them first. A look that reopened suspects failed its bar
    and was deleted (GATING_V6_ATTRIBUTION_PLAN.md 10.3 and 10.15): the person decides."""
    from plexora.plugins.gating.server.autogate import schemas

    record = engine.record
    if (record.get("screen") or {}).get("status") == "done":
        return False
    units = list(record["units"].values())
    if record.get("outstanding") or record.get("state") == "bulk_running" \
            or any(u["state"] not in schemas.TERMINAL_STATES for u in units):
        return False
    rec = {"version": VERSION, "status": "done", "projects": {}}
    for project in record["images"]:
        mine = [u for u in units if u["project"] == project]
        screened = [u for u in mine if u["state"] in SCREENED_STATES and not u.get("user_edited")]
        if len(screened) < 2:
            continue
        ds = engine.call.session.data(project)
        result = screen(ds, engine.panel_for(project), gates_of(screened, "final"),
                        backgrounds=backgrounds_of(screened), seed=int(engine.options["seed"]))
        suspects = {}
        for marker in result["ranked"]:
            unit = next((u for u in screened if u["marker"] == marker), None)
            if unit is None:
                continue
            r = result["markers"][marker]
            flag = {"direction": r["direction"], "suspected": SUSPECTED.get(r["direction"]),
                    "score": r["score"], "why": words(r["evidence"])}
            unit["screen"] = {**flag, "evidence": r["evidence"][:4]}
            suspects[marker] = flag
            _record(engine, ds, unit, flag)
        rec["projects"][project] = {"ranked": list(suspects), "suspects": suspects,
                                    "excluded_references": result["excluded_references"]}
        engine.log(event="screen", project=project, suspects=result["suspects"], flagged=list(suspects))
    record["screen"] = rec
    return True


def _record(engine, ds, unit, flag):
    """Put the flag where the viewer reads a gate's review (its provenance detail: `screen`, and the review
    record rebuilt, whose first uncertainty line is now the flag), on a row this session wrote. A row a person
    locked, approved or excluded, or another session's, is left alone. A record, never a reason to fail."""
    from plexora.plugins.gating.server.autogate import provenance

    try:
        row = provenance.read(ds.name).get(unit["marker"]) or {}
        if row.get("session_id") != engine.id or row.get("status") in ("locked", "approved", "excluded"):
            return
        detail = {"screen": flag}
        review = engine._review(unit, ds, state=row.get("state") or unit["state"], method=row.get("method"),
                                confidence=row.get("confidence"))
        if review is not None:
            detail["review"] = review
        provenance.record(ds.name, unit["marker"], detail=detail)
    except Exception as exc:
        engine.log(event="screen_record_error", unit=f"{unit['project']}::{unit['marker']}",
                   error=f"{type(exc).__name__}: {exc}"[:200])


def words(evidence) -> str:
    """The screen's evidence about one marker, in a sentence a person reads."""
    out = []
    for e in evidence:
        k = e["kind"]
        if k == "exclusive":
            out.append(f"called positive in {100 * e['share']:.0f}% of {e['partner']}'s clear positives")
        elif k == "subset":
            out.append(f"only {100 * e['inside']:.0f}% of its positives inside {e['partner']}'s")
        elif k == "reference":
            out.append(f"only {100 * e['inside']:.0f}% of {e['partner']}'s clear positives called positive")
        elif k == "separation":
            out.append(f"no brighter in the cells expected to carry it than in cells that must lack it "
                       f"(AUC {e['auc']:.2f})")
        elif k == "edge":
            out.append(f"{100 * e['share']:.0f}% of its positives on the image's edge")
    return "; ".join(out)


def note(unit) -> str | None:
    """A flagged marker's line for a person, or None: what the screen suspects and why."""
    s = unit.get("screen") or {}
    if not s.get("direction"):
        return None
    head = f"panel screen: {s.get('suspected') or SUSPECTED.get(s['direction'], s['direction'])}"
    return f"{head} ({s['why']})" if s.get("why") else head


def review_order(record) -> list:
    """[{project, marker, screen, suspected, why}] in the order a person should review them: the screen's
    suspects, highest score first, whatever their state (an accepted gate the screen doubts is listed too),
    then every other marker closed for review."""
    from plexora.plugins.gating.server.autogate import schemas

    rec = record.get("screen") or {}
    out, seen = [], set()
    for project, p in (rec.get("projects") or {}).items():
        for marker in p.get("ranked") or ():
            s = p["suspects"][marker]
            out.append((0, -float(s["score"]),
                        {"project": project, "marker": marker, "screen": s["direction"],
                         "suspected": s.get("suspected"), "why": s["why"]}))
            seen.add((project, marker))
    for unit in record["units"].values():
        if (unit["project"], unit["marker"]) not in seen and unit["state"] in schemas.REVIEW_STATES:
            out.append((1, 0.0, {"project": unit["project"], "marker": unit["marker"], "screen": None,
                                 "suspected": None, "why": unit.get("reason")}))
    return [row for _r, _s, row in sorted(out, key=lambda t: (t[0], t[1]))]


def background_of(ds, marker) -> dict:
    """{ceiling, onset, mode} in table units, as the scored start computes them (`scoring.background`), for a
    marker no session has scored."""
    from plexora.plugins.gating.server.autogate import profile as profmod
    from plexora.plugins.gating.server.autogate import scoring

    col = profmod.column(ds, marker)
    body = col.body if col.body.size else col.fit
    if body.size < 200:
        return {}
    bg = scoring.background(body)
    if bg is None:
        return {}
    return {k: (None if bg.get(k) is None else float(col.from_fit(bg[k]))) for k in ("mode", "onset", "ceiling")}
