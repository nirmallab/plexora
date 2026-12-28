"""Automatic gating's tools: the analytical primitives and the gating session.

Two levels, each usable on its own:

- **Analytical operations** answer one question with compact evidence --
  a marker's profile (how hard is it, and why), a display calibration, a
  stratified cell sample, a pixel-budgeted collage, a two-marker check, a
  panel-wide QC. An agent diagnosing one marker by hand uses these.
- **The workflow** (`gating_session_*`, `gating_next`, `gating_answer`) runs
  a whole image or dataset: the server does every deterministic step and
  hands the agent one small decision packet at a time.

Loaded with the rest of gating's capabilities (`capabilities.capabilities()`).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from plexora.agent.errors import AgentError
from plexora.agent.limits import MAX_LIST
from plexora.agent.receipts import make_receipt
from plexora.agent.evidence import collage
from plexora.agent.registry import Capability, tool_name_of
from plexora.agent.schemas import AgentModel, ProjectInput, QcInput
from plexora.plugins.gating import PLUGIN
from plexora.plugins.gating.server import model
from plexora.ai import vocabulary
from plexora.plugins.gating.server.autogate import (bivariate, context, sampler, schemas,
                                                    tableops)

OWNER = "gating"
TAGS = ("gate", "gating", "threshold", "positive", "negative", "marker", "cutoff", "auto",
        "automatic")


class MarkerInput(ProjectInput, QcInput):
    marker: str = Field(description="A marker column, as `list_markers` names it.")


def _marker(call, marker):
    if marker not in call.data.table.markers:
        raise AgentError("invalid_input",
                         f"{marker!r} is not a marker of {call.project_name!r}",
                         detail={"markers": call.data.table.markers[:MAX_LIST]})
    return marker


def resolve_gate(call, marker, low=None, high=None):
    """(low, high, source): the given bounds, else the stored gate, else the
    GMM proposal for a marker that was never thresholded."""
    ds = call.data
    stored = model.get_gate(ds, marker)
    source = "explicit"
    if low is None:
        if stored["thresholded"]:
            low, source = stored["low"], "stored_gate"
        else:
            from plexora.plugins.gating.server.autogate import profile as profmod

            fit = profmod.fit_for(ds, marker)
            if fit is None:
                raise AgentError("invalid_input", f"{marker!r} has no gate and no mixture to "
                                 "fit one from; give `low`")
            low, source = fit["gate"], "gmm_proposal"
    if high is None:
        high = stored["high"]
    return float(low), float(high), source


def _images(*rendered):
    from plexora.plugins.gating.server.autogate.views import image_payload

    return [image_payload(r) for r in rendered if r is not None]


# -- profile ------------------------------------------------------------------


class ProfileInput(MarkerInput):
    seed: int = Field(0, description="Seed for every subsample; the same seed gives the "
                                     "same profile.")
    with_image_qc: bool = Field(True, description="Also read the marker's overview for "
                                "saturation, empty-channel and illumination checks.")


def profile_marker(call, inp):
    from plexora.plugins.gating.server.autogate import context, views

    _marker(call, inp.marker)
    ds = call.data
    panel = context.for_project(ds)
    compartment = ((panel.get("entries") or {}).get(inp.marker) or {}).get("compartment")
    if ds.table.is_local:
        profile = views.full_profile(call.session, ds, inp.marker, seed=inp.seed,
                                     with_image=inp.with_image_qc, compartment=compartment)
    else:
        profile = tableops.local_or_node(ds, "gating.autogate.profile",
                                         {"marker": inp.marker, "seed": inp.seed,
                                          "compartment": compartment})
        if inp.with_image_qc:
            from plexora.plugins.gating.server.autogate import profile as profmod

            profile["image_qc"] = views.image_qc_for(call.session, ds, inp.marker)
            profile = profmod.score(profile)
    gate = model.get_gate(ds, inp.marker)
    return tableops.jsonable({
        "profile": profile,
        "current_gate": gate,
        "gmm_proposal": (profile.get("fit") or {}).get("gate_raw"),
        "context": panel["entries"].get(inp.marker),
        "next": (f"accept the GMM gate ({tool_name_of('gating.set')}) when t1.accept is "
                 f"true; otherwise look: {tool_name_of('gating.render_collage')} layout=t2, "
                 f"or start a gating session ({tool_name_of('gating.session_start')})"),
    })


# -- the marker hierarchy -------------------------------------------------------


def _stored_grades(ds) -> dict:
    """{marker: (gate, grade)} for every stored gate of the image, graded
    from its provenance (`hierarchy.grade_from_provenance`): a review write
    or a failed gate is never trusted as evidence."""
    from plexora.plugins.gating.server.autogate import hierarchy, provenance

    rows = provenance.read(ds.name)
    out = {}
    for marker in ds.table.markers:
        gate = model.get_gate(ds, marker)
        if gate["thresholded"]:
            out[marker] = (float(gate["low"]),
                           hierarchy.grade_from_provenance(rows.get(marker)))
    return out


class HierarchyInput(ProjectInput):
    marker: str | None = Field(None, description="Also say which gated markers this one's "
                               "evidence would lean on now, and which it would avoid.")
    session_id: str | None = Field(None, description="Grade gates by a gating session's "
                                   "own decisions (failures it recorded included) and use its "
                                   "biology; default: the stored gates and their provenance.")
    tissue: str | None = Field(None, max_length=120, description="Preview the tree for a "
                               "tissue, in the user's words ('skin').")
    disease: str | None = Field(None, max_length=120, description="Preview the tree for a "
                                "disease, in the user's words ('melanoma').")


def marker_hierarchy(call, inp):
    """The panel as a tree, each gate's reliability, and -- for one marker --
    the references it would use and avoid (`autogate/hierarchy.py`)."""
    from plexora.plugins.gating.server.autogate import engine as engines
    from plexora.plugins.gating.server.autogate import hierarchy

    from plexora.plugins.gating.server.autogate import biology

    ds = call.data
    panel = context.for_project(ds)
    bio = biology.resolve(inp.tissue, inp.disease) if (inp.tissue or inp.disease) else None
    if inp.session_id:
        with engines.engine_for(call, inp.session_id, save=False) as engine:
            if ds.name not in engine.record["images"]:
                raise AgentError("invalid_input",
                                 f"{ds.name!r} is not an image of session {inp.session_id}")
            book = engine.ledger(ds.name)
            bio = bio or engine.record.get("biology")
        source = "session"
    else:
        book = {m: {"grade": g, "gate": gate} for m, (gate, g) in _stored_grades(ds).items()}
        source = "stored gates"
    if bio is None:
        bio = biology.infer(panel, biology.project_metadata(call, ds.name))
    panel = biology.overlay(panel, bio)
    tree = hierarchy.build(panel)
    grades = {m: e["grade"] for m, e in book.items()}
    out = {"project": ds.name, "version": hierarchy.VERSION, "order": panel["order"],
           "biology": {**{k: bio.get(k) for k in ("source", "said", "contexts", "unmatched")
                          if bio and bio.get(k)},
                       "relations": (panel.get("biology") or {}).get("relations") or []}
           if bio else None,
           "stages": {k: v for k, v in tree["stages"].items() if v},
           "nodes": {m: {k: v for k, v in n.items() if v not in (None, [])}
                     for m, n in tree["nodes"].items()},
           "reliability": {"source": source, "grades": book,
                           "failed": sorted(m for m, g in grades.items() if g == "failed")},
           "unresolved": panel.get("unresolved") or []}
    if inp.marker:
        _marker(call, inp.marker)
        out["evidence"] = hierarchy.plan(panel, tree, inp.marker,
                                         {m: g for m, g in grades.items()
                                          if m != inp.marker})
        out["biology_for_marker"] = biology.brief(bio, panel, inp.marker)
        out["references"] = context.references_for(panel, inp.marker,
                                                   {m: g for m, g in grades.items()
                                                    if m != inp.marker})
    out["next"] = (f"unplaced markers have no role or relation yet: describe them with "
                   f"{tool_name_of('gating.set_panel_context')} so they join the tree"
                   if tree["stages"].get("unplaced") else
                   f"{tool_name_of('gating.score_candidates')} scores a marker against the "
                   "references chosen here")
    return tableops.jsonable(out)


# -- scored candidates ---------------------------------------------------------


class ScoreInput(MarkerInput):
    continuous: bool | None = Field(
        None, description="Score as a continuously expressed marker (the background's "
                          "noise ceiling leads). Default: what the panel context says "
                          "(`binary` false).")


def score_candidates(call, inp):
    """The candidate thresholds a gating session would start a look from
    (`autogate/scoring.py`), against the partners gated now."""
    from plexora.plugins.gating.server.autogate import profile as profmod
    from plexora.plugins.gating.server.autogate import scoring
    from plexora.plugins.gating.server.autogate.engine import compact_scoring

    _marker(call, inp.marker)
    ds = call.data
    panel = context.for_project(ds)
    entry = (panel.get("entries") or {}).get(inp.marker) or {}
    gates = {m: g for m, g in _stored_grades(ds).items() if m != inp.marker}
    partners = scoring.evidence_partners(panel, inp.marker, gates)
    gmm = d = None
    fit = profmod.fit_for(ds, inp.marker)
    if fit is not None:
        pools = profmod.pools(fit)
        gmm = float(profmod.column(ds, inp.marker).from_fit(pools["gate"]))
        d = profmod._pair_d(pools["mu_bg"], pools["sd_bg"], pools["mu_pos"], pools["sd_pos"])
    continuous = entry.get("binary") is False if inp.continuous is None else inp.continuous
    result = scoring.score(ds, inp.marker, gmm=gmm, separation_d=d, partners=partners,
                           continuous=continuous)
    return tableops.jsonable({
        "marker": inp.marker, "continuous": bool(continuous),
        "current_gate": model.get_gate(ds, inp.marker),
        "scored": compact_scoring(result, partners),
        "unused_partners": sorted(
            {p["marker"] for p in entry.get("partners") or []}
            - {(panel["entries"].get(m) or {}).get("canonical") or m for m in gates}),
        "next": (f"look at the cells either side of the proposal "
                 f"({tool_name_of('gating.render_collage')} layout=t2 with low = the "
                 f"proposal), or let a gating session start from it "
                 f"({tool_name_of('gating.session_start')})"),
    })


# -- display calibration ------------------------------------------------------


class CalibrateInput(ProjectInput):
    channels: list[str] | None = Field(None, description="Channels to calibrate (default "
                                       "every image channel).")
    force: bool = Field(False, description="Recompute even when a calibration is stored.")


def calibrate_display(call, inp):
    from plexora.agent.evidence import calibration

    before = calibration.revision(inp.project)
    record, changed = calibration.calibrate(call.session, inp.project, inp.channels,
                                            force=inp.force)
    after = calibration.revision(inp.project)
    receipt = make_receipt(
        call, changed=changed, before={"revision": before}, after={"revision": after},
        revision_before=before, revision_after=after,
        persistent_state="plugin_store:display", reversible=False,
        extra={"note": "display calibration is derived and recomputable; it never "
                       "changes the user's channel list"})
    return {"receipt": receipt.model_dump(mode="json"),
            "calibration": {name: {k: v for k, v in entry.items() if k != "stats"}
                            for name, entry in record["channels"].items()},
            "level": record.get("level"),
            "needs_vision_check": calibration.needs_vision_check(record)}


# -- cells --------------------------------------------------------------------


class SampleCellsInput(MarkerInput):
    low: float | None = Field(None, description="Gate to sample around (default: stored "
                                                "gate, else the GMM proposal).")
    high: float | None = None
    mode: Literal["strata", "delta"] = Field(
        "strata", description="strata: cells in bands around the gate, spread over the "
                              "slide; delta: the cells that flip between `candidates`.")
    candidates: list[float] | None = Field(None, description="For delta: thresholds, the "
                                           "current one included.")
    n_per_stratum: int = Field(sampler.N_PER_STRATUM, ge=1, le=12)
    seed: int = 0


def sample_cells(call, inp):
    _marker(call, inp.marker)
    low, high, source = resolve_gate(call, inp.marker, inp.low, inp.high)
    if inp.mode == "delta":
        if not inp.candidates or len(inp.candidates) < 2:
            raise AgentError("invalid_input", "delta needs at least two candidate thresholds")
        result = tableops.local_or_node(call.data, "gating.autogate.delta", {
            "marker": inp.marker, "candidates": inp.candidates, "high": high,
            "seed": inp.seed})
    else:
        result = tableops.local_or_node(call.data, "gating.autogate.sample", {
            "marker": inp.marker, "low": low, "high": high,
            "n_per_stratum": inp.n_per_stratum, "seed": inp.seed})
    result["gate_source"] = source
    return result


# -- collages -----------------------------------------------------------------

class CollageInput(MarkerInput):
    layout: Literal[collage.LAYOUT_NAMES] = Field(
        "t2", description="t2: cells below/at/above the gate, 4 panels each; t3: the same "
                          "with a reference channel; strata: every "
                          "band plus spatially inconsistent cells; flips: the cells between "
                          "candidate thresholds; overview: the whole image with positives "
                          "marked; quadrants: cells from each quadrant of marker vs partner. "
                          "(Whole fields of tissue: render_gate_validation.)")
    low: float | None = Field(None, description="The gate (default: stored, else GMM).")
    high: float | None = None
    candidates: list[float] | None = Field(None, description="flips: thresholds, the "
                                           "current one included.")
    references: list[str] | None = Field(None, description="t3: reference channels "
                                         "(default: the panel context's partners).")
    partner: str | None = Field(None, description="quadrants: the second marker.")
    partner_low: float | None = None
    tile_px: int = Field(collage.TILE_PX, ge=32, le=128)
    format: Literal["webp", "png"] = "webp"
    seed: int = 0


def render_collage(call, inp):
    from plexora.agent.evidence import collage
    from plexora.plugins.gating.server.autogate import context, views

    _marker(call, inp.marker)
    ds = call.data
    low, high, source = resolve_gate(call, inp.marker, inp.low, inp.high)
    channel = views.image_channel(ds, inp.marker)
    if channel is None:
        raise AgentError("precondition_missing",
                         f"{inp.marker!r} is a table column with no image channel, so there "
                         "is nothing to look at", detail={"channels": views.channel_names(ds)})
    title = f"{inp.marker} · {inp.layout} · gate {collage.compact_number(low)} ({source})"
    if inp.layout == collage.OVERVIEW:
        rendered = collage.render_overview(call.session, ds, marker=channel,
                                           points=views.positive_points(ds, inp.marker, low,
                                                                        high),
                                           low=low, high=high, fmt=inp.format, title=title)
    elif inp.layout in ("t2", "t3", "strata"):
        sample = tableops.local_or_node(ds, "gating.autogate.sample", {
            "marker": inp.marker, "low": low, "high": high, "seed": inp.seed})
        rows = (views.strata_rows(sample, low, high) if inp.layout == "strata"
                else views.t2_rows(sample, low, high))
        references = inp.references
        if inp.layout == "t3" and not references:
            panel = context.for_project(ds)
            references = [p["marker"] for p in
                          (panel["entries"].get(inp.marker) or {}).get("partners", [])
                          ][:context.MAX_REFERENCES]
        col_fit = sample.get("fit_space") == "log1p"
        rendered = collage.render_collage(
            call.session, ds, layout=inp.layout, rows=rows, marker=channel, gate=low,
            high=high, references=[views.image_channel(ds, r) or r for r in references or []],
            tile_px=inp.tile_px, fmt=inp.format, title=title, to_log=col_fit)
    elif inp.layout == "flips":
        if not inp.candidates or len(inp.candidates) < 2:
            raise AgentError("invalid_input", "flips needs at least two thresholds")
        delta = tableops.local_or_node(ds, "gating.autogate.delta", {
            "marker": inp.marker, "candidates": inp.candidates, "high": high,
            "seed": inp.seed})
        rendered = collage.render_collage(
            call.session, ds, layout="flips", rows=views.flip_rows(delta), marker=channel,
            gate=low, high=high, tile_px=inp.tile_px, fmt=inp.format, title=title)
    else:  # quadrants
        if not inp.partner:
            raise AgentError("invalid_input", "quadrants needs a partner marker")
        _marker(call, inp.partner)
        p_low, _p_high, _src = resolve_gate(call, inp.partner, inp.partner_low, None)
        quads = tableops.local_or_node(ds, "gating.autogate.quadrants", {
            "a": inp.marker, "gate_a": low, "b": inp.partner, "gate_b": p_low,
            "seed": inp.seed})
        partner_channel = views.image_channel(ds, inp.partner)
        if partner_channel is None:
            raise AgentError("precondition_missing", f"{inp.partner!r} has no image channel")
        rows = [{"key": name, "label": name.replace("_", " "),
                 "cells": [dict(c, value=c[inp.marker]) for c in cells]}
                for name, cells in quads.items()]
        rendered = collage.render_collage(
            call.session, ds, layout="quadrants", rows=rows, marker=channel, a=channel,
            b=partner_channel, gate=low, tile_px=inp.tile_px, fmt=inp.format,
            title=f"{inp.marker} (left) vs {inp.partner} (right)")
    manifest = rendered["manifest"]
    return {"artifact": rendered["artifact"], "gate": {"low": low, "high": high,
                                                        "source": source},
            "manifest": manifest, "format": rendered["format"],
            "estimated_vision_tokens": manifest.get("estimated_vision_tokens"),
            "_images": _images(rendered)}


# -- two markers --------------------------------------------------------------


class BivariateInput(MarkerInput):
    partner: str = Field(description="The second marker.")
    low: float | None = None
    partner_low: float | None = None
    relation: Literal[("auto", *bivariate.RELATIONS)] = Field(
        "auto", description="How the two should relate; auto takes the panel context's.")
    include_image: Literal["never", "if_anomalous", "always"] = "if_anomalous"


def _relation(ds, marker, partner):
    from plexora.plugins.gating.server.autogate import context

    panel = context.for_project(ds)
    # A `subset_any` group says nothing about one pair: either member may
    # carry none of the marker's positives.
    for entry in (panel["entries"].get(marker) or {}).get("partners", []):
        if entry["marker"] == partner and entry["relation"] in bivariate.RELATIONS:
            return entry["relation"]
    for entry in (panel["entries"].get(partner) or {}).get("partners", []):
        if entry["marker"] == marker and entry["relation"] in bivariate.RELATIONS:
            return {"subset": "coexpressed"}.get(entry["relation"], entry["relation"])
    return "independent"


def bivariate_evidence(call, inp):
    from plexora.agent import artifacts
    from plexora.agent.evidence import collage, density_plot
    from plexora.server.utils import fast_png

    _marker(call, inp.marker)
    _marker(call, inp.partner)
    ds = call.data
    low, _high, source = resolve_gate(call, inp.marker, inp.low)
    p_low, _p_high, p_source = resolve_gate(call, inp.partner, inp.partner_low)
    relation = _relation(ds, inp.marker, inp.partner) if inp.relation == "auto" \
        else inp.relation
    result = tableops.local_or_node(ds, "gating.autogate.bivariate", {
        "a": inp.marker, "gate_a": low, "b": inp.partner, "gate_b": p_low,
        "relation": relation})
    result["gate_sources"] = {"a": source, "b": p_source}
    draw = inp.include_image == "always" or (inp.include_image == "if_anomalous"
                                             and result["plot_recommended"])
    out = {k: v for k, v in result.items() if k != "density"}
    if draw:
        import numpy as np

        image = density_plot.draw_density(result)
        png = fast_png.encode_rgb8_png(np.asarray(image))
        webp, fmt = collage.encode(image, "webp")
        manifest = {"kind": "plexora.gating_bivariate", "project": ds.name,
                    "a": inp.marker, "b": inp.partner, "gates": result["gates"],
                    "relation": relation, "quadrants": result["quadrants"],
                    "estimated_vision_tokens": collage.estimated_tokens(*image.size),
                    "egress": "rendered_pixels"}
        out["artifact"] = artifacts.put(ds.name, png, manifest, kind="gating_bivariate")
        out["_images"] = [{"data": webp, "format": fmt}]
    return out


# -- panel QC -----------------------------------------------------------------


def stale_dependencies(ds, rows) -> list:
    """Gates whose partner gate changed after they were decided: each gate's
    provenance records the partner gates it stood on (`detail.depends_on`),
    and a partner now gated elsewhere makes its controls, its within-partner
    fit and its lattice out of date. [{marker, partner, was, now}]."""
    out = []
    for marker, row in sorted(rows.items()):
        if row.get("status") not in ("accepted", "approved", "locked"):
            continue
        for partner, was in sorted(((row.get("detail") or {}).get("depends_on")
                                    or {}).items()):
            gate = model.get_gate(ds, partner)
            if gate is None:
                continue
            now = gate["low"] if gate.get("thresholded") else None
            if now is None or abs(float(now) - float(was)) > 1e-9 * max(1.0, abs(float(was))):
                out.append({"marker": marker, "partner": partner, "was": float(was),
                            "now": now})
    return out


def stale_qc(ds, rows) -> list:
    """Gates estimated on QC calls that have changed since: QC re-run, a
    region drawn, moved or deleted, strictness changed -- or QC run for the
    first time after the gate was decided. Each gate's provenance records the
    calls it stood on (`detail.qc_exclusion`). [{marker, was, now, why}]."""
    from plexora.agent import cell_exclusions

    out = []
    for marker, row in sorted(rows.items()):
        if row.get("status") not in ("accepted", "approved", "locked"):
            continue
        was = (row.get("detail") or {}).get("qc_exclusion")
        if not isinstance(was, dict):
            continue
        with cell_exclusions.mode(was.get("mode") if was.get("mode") in
                                  cell_exclusions.MODES else None):
            now = cell_exclusions.describe(ds, marker=marker)
        before = was.get("fingerprint") if was.get("applied") else None
        after = now.get("fingerprint") if now.get("applied") else None
        if before == after:
            continue
        why = ("QC was run after this gate was estimated" if before is None else
               "QC no longer applies to this image" if after is None else
               "QC changed since this gate was estimated")
        out.append({"marker": marker, "was": before, "now": after, "why": why,
                    "n_left_out_now": now.get("n_left_out")})
    return out


def stale_classifier(ds) -> list:
    """Classifier runs whose calls no longer describe the marker (the gate
    they were made at moved, the table, mask or QC changed): a run that
    decides the marker needs review; a session layer beside a threshold is
    listed so it can be made again or discarded."""
    from plexora.plugins.gating.server.classifier import calls, runs, store

    out = []
    for marker, entry in calls.markers_with_runs(ds).items():
        for which, record in (("run", store.run_record(ds.name, marker)),
                              ("session_run", store.session_run_record(ds.name, marker))):
            reason = runs.stale_reason(ds, record) if record else None
            if reason:
                out.append({"marker": marker, "which": which, "reason": reason,
                            "decides": which == "run" and entry["active"] == "classifier"})
    return out


def stain_flags(call, ds, gated) -> list:
    """QC's stain check on the gated markers (`stain_link`): every stain read
    weak or failed, or called failed by one reader, with its gate's
    confidence -- a flag for a person, never a removal. Failed and contested
    ones are in `needs_review`."""
    from plexora.plugins.gating.server.autogate import stain_link

    found = stain_link.fetch(call, ds.name, {"stain_check": "auto"}) or {}
    out = []
    for marker, entry in sorted((found.get("channels") or {}).items()):
        unit = {"stain": entry}
        category = stain_link.category(unit)
        if category not in stain_link.CAPS:
            continue
        row = gated.get(marker) or {}
        out.append({"marker": marker, "category": category, "said": stain_link.said(unit),
                    "readings": [r.get("verdict") for r in entry.get("readings") or ()],
                    "source": entry.get("source"), "gated": marker in gated,
                    "confidence": row.get("confidence"), "no_positives": row.get("no_positives")})
    out.sort(key=lambda s: (s["category"] == "weak", s["marker"]))
    return out


def gating_qc(call, inp):
    from plexora.plugins.gating.server.autogate import context, provenance

    ds = call.data
    panel = context.for_project(ds)
    active = model.active_gates(ds)
    rows = provenance.read(ds.name)
    fractions = {}
    from plexora.plugins.gating.server.classifier import calls as classifier_calls

    for marker, (low, high) in active.items():
        # A marker the classifier decides is counted by its calls.
        summary = classifier_calls.summary(ds, marker) or model.gated_summary(ds, marker, low,
                                                                              high)
        fractions[marker] = {"low": low, "fraction": summary["fraction"],
                             "source": summary.get("source", "threshold"),
                             "n_positive": summary["n_positive"],
                             "method": (rows.get(marker) or {}).get("method"),
                             "status": (rows.get(marker) or {}).get("status"),
                             "confidence": (rows.get(marker) or {}).get("confidence"),
                             "no_positives": summary["n_positive"] == 0}
    pairs = []
    zero_positive_pairs = []
    seen = set()
    for marker in active:
        for partner in (panel["entries"].get(marker) or {}).get("partners", []):
            other = partner["marker"]
            # A `subset_any` group says nothing about one pair (as `_relation`).
            if other not in active or (other, marker) in seen \
                    or partner["relation"] not in bivariate.RELATIONS:
                continue
            seen.add((marker, other))
            if fractions[marker]["no_positives"] or fractions[other]["no_positives"]:
                # An empty gate on either side: the relation has nothing to test.
                zero_positive_pairs.append({"a": marker, "b": other,
                                            "relation": partner["relation"]})
                continue
            result = tableops.local_or_node(ds, "gating.autogate.bivariate", {
                "a": marker, "gate_a": active[marker][0], "b": other,
                "gate_b": active[other][0], "relation": partner["relation"],
                "with_grid": False})
            pairs.append({"a": marker, "b": other, "relation": partner["relation"],
                          "contradiction": result["contradiction"],
                          "quadrants": result["quadrants"],
                          "adjacent_orphan_share": result["adjacent_orphan_share"]})
    pairs.sort(key=lambda p: -p["contradiction"])
    cut = schemas.ENGINE["needs_review_contradiction"]
    needs_review = sorted({m for p in pairs if p["contradiction"] >= cut
                           for m in (p["a"], p["b"])}
                          | {m for m, r in rows.items()
                             if r.get("state") in schemas.REVIEW_STATES})
    stale = stale_dependencies(ds, rows)
    qc_stale = stale_qc(ds, rows)
    classifier_stale = stale_classifier(ds)
    stain = stain_flags(call, ds, fractions)
    needs_review = sorted(set(needs_review) | {s["marker"] for s in stale}
                          | {s["marker"] for s in qc_stale}
                          | {s["marker"] for s in classifier_stale if s["decides"]}
                          | {s["marker"] for s in stain if s["category"] != "weak"})
    from plexora.agent import cell_exclusions

    return {"project": ds.name, "gated": fractions, "pairs": pairs[:MAX_LIST],
            "zero_positive_pairs": zero_positive_pairs[:MAX_LIST],
            "stale_dependencies": stale[:MAX_LIST],
            "stale_qc": qc_stale[:MAX_LIST],
            "stale_classifier": classifier_stale[:MAX_LIST],
            "stain_flags": stain[:MAX_LIST],
            "qc_exclusion": cell_exclusions.describe(ds),
            "needs_review": needs_review, "experimental_unit": "cell (one image)",
            "not_gated": [m for m in ds.table.markers if m not in active][:MAX_LIST]}


# -- panel context ------------------------------------------------------------


class ContextInput(AgentModel):
    project: str = Field(description="A project whose panel to describe.")


def get_panel_context(call, inp):
    from plexora.plugins.gating.server.autogate import context

    call.project_name = inp.project
    panel = context.for_project(call.session.data(inp.project))
    return {**panel, "revision": context.revision(panel),
            "rules": "vocabulary entries outrank agent-filled ones; context chooses "
                     "references and order but never moves a gate"}


class MarkerContext(AgentModel):
    marker: str
    role: Literal[vocabulary.ROLES] | None = None
    compartment: Literal[vocabulary.COMPARTMENTS] | None = None
    lineage: str | None = Field(None, max_length=120)
    binary: bool | None = None
    partners: list[dict] | None = Field(
        None, max_length=context.MAX_PARTNERS,
        description=f"[{{marker, relation: {'|'.join(vocabulary.RELATIONS)}, confidence: "
                    f"{'|'.join(vocabulary.CONFIDENCE)}}}] -- markers of THIS panel only.")
    caveats: list[str] | None = None
    expected_fraction: list[float] | None = Field(None, min_length=2, max_length=2)
    morphology: Literal[vocabulary.MORPHOLOGIES] | None = Field(
        None, description="fibrous: fibres, processes or vessel walls run between cells (a "
                          "classifier check then moves its gate only on rows read as the "
                          "cells' own stain); cell: the stain belongs to one cell.")


class SetContextInput(AgentModel):
    project: str
    entries: list[MarkerContext] = Field(max_length=100)
    source: Literal[context.TOOL_SOURCES] = Field("ai", description="user: the scientist said so "
                                          "(outranks the vocabulary); ai: your own "
                                          "knowledge, used only for markers the vocabulary "
                                          "does not know.")
    expected_revision: str | None = None


def set_panel_context(call, inp):
    from plexora.plugins.gating.server.autogate import context

    call.project_name = inp.project
    ds = call.session.data(inp.project)
    panel = context.for_project(ds)
    before = context.revision(panel)
    if inp.expected_revision and inp.expected_revision != before:
        raise AgentError("conflict", "the panel context changed since it was read",
                         detail={"current_revision": before}, retryable=True)
    applied, suggestions = [], []
    for entry in inp.entries:
        fields = entry.model_dump(exclude_none=True)
        marker = fields.pop("marker")
        try:
            result = context.apply_entry(panel, marker, fields, source=inp.source)
        except (KeyError, ValueError) as exc:
            raise AgentError("invalid_input", str(exc)) from None
        (applied if result.get("source") == inp.source else suggestions).append(marker)
    after = context.save(panel)
    # What the vocabulary did not know is learned for every later panel.
    learned = context.learn_from(panel, applied, source=inp.source,
                                 about={"project": inp.project, "via": "set_panel_context"})
    receipt = make_receipt(call, changed=before != after, before={"revision": before},
                           after={"revision": after, "applied": applied, "learned": learned},
                           revision_before=before, revision_after=after,
                           persistent_state="config", reversible=False)
    return {"receipt": receipt.model_dump(mode="json"), "applied": applied,
            "learned": learned, "kept_as_suggestions": suggestions,
            "unresolved": panel["unresolved"], "order": panel["order"]}


# -- the marker graph -----------------------------------------------------------
#
# The BioCognia marker graph (`biocognia_markers`) is where the vocabulary
# comes from, and SCIMAP Pro reads the same one: a marker the panel context
# lists as unresolved is filled there first, with evidence, so every later
# panel and the other product know it (skill biocognia-marker-graph).


class MarkerGraphInput(AgentModel):
    names: list[str] = Field(min_length=1, max_length=100,
                             description="Marker names as the panel spells them.")
    context: str | None = Field(None, max_length=80,
                                description="A tissue or disease: the relations scoped to it "
                                            "come back too.")


def marker_graph(call, inp):
    from biocognia_markers import agent
    from biocognia_markers import graph as graphmod

    found = agent.lookup(inp.names, context=inp.context,
                         graph=graphmod.load(paths=vocabulary.overlay_paths()))
    return {**found, "plexora": {name: vocabulary.canonical(name) for name in inp.names},
            "next": ("Fill each gap before gating with it: research it (the Cell Ontology, "
                     "UniProt, Europe PMC; skill biocognia-marker-graph), propose_marker_edges "
                     "with verbatim quotes, then verify_marker_evidence. A marker Plexora "
                     "can gate needs a class and a compartment.")}


class ProposeMarkerEdgesInput(AgentModel):
    additions: dict = Field(description="Graph sections to add -- markers, families, edges, "
                                        "contexts, evidence -- each item as the skill "
                                        "biocognia-marker-graph describes, every part with a "
                                        "verbatim quote.")
    by: str | None = Field(None, max_length=120, description="Who proposes it (an agent or "
                                                             "session name).")


def propose_marker_edges(call, inp):
    from biocognia_markers import agent

    report = agent.propose(inp.additions, by=inp.by, about={"product": vocabulary.PRODUCT},
                           path=vocabulary.learned_path())
    vocabulary.clear_cache()
    return {**report, "next": ("verify_marker_evidence checks the quotes: an item counts "
                               "only once every part of it checks (source citation:<ref>), "
                               "or a person states it.")}


class VerifyMarkerEvidenceInput(AgentModel):
    ids: list[str] | None = Field(None, max_length=200,
                                  description="Evidence ids to check (all the overlay's when "
                                              "absent).")


def verify_marker_evidence(call, inp):
    from biocognia_markers import agent

    report = agent.verify(inp.ids, path=vocabulary.learned_path())
    vocabulary.clear_cache()
    return report


# -- statuses -----------------------------------------------------------------


class StatusInput(MarkerInput):
    status: Literal["approved", "locked", "unlocked", "excluded", "included",
                    "unapproved"] = Field(
        description="approved: signed off (agents will not overwrite it); locked: nobody "
                    "but the user changes it, and the sidebar's own edits are reverted; "
                    "excluded: automatic runs skip it.")
    note: str | None = Field(None, max_length=300)


def set_gate_status(call, inp):
    from plexora.plugins.gating.server.autogate import provenance

    _marker(call, inp.marker)
    ds = call.data
    gate = model.get_gate(ds, inp.marker)
    revision_before = provenance.revision(ds.name)
    before, after = provenance.set_status(
        ds.name, inp.marker, inp.status, note=inp.note,
        principal=getattr(call.policy, "principal", None) or "agent",
        current=(gate["low"], gate["high"]))
    revision_after = provenance.revision(ds.name)
    from plexora.plugins.gating.server import experience, kept

    if before != after and getattr(call.policy, "principal", None) == "viewer":
        kept.status_set(ds.name, inp.marker, inp.status, (gate["low"], gate["high"]))
    session_id = experience.session_of(ds.name, inp.marker)
    if session_id and before != after:
        experience.correction(ds.name, inp.marker, "status_set", session_id=session_id,
                              by=getattr(call.policy, "principal", None) or "agent",
                              before=before, after=after, low=gate["low"])
    undo = {"approved": "unapproved", "locked": "unlocked", "excluded": "included"}.get(after)
    if before in ("approved", "locked", "excluded") and after not in (before,):
        undo = before
    receipt = make_receipt(
        call, changed=before != after, before={"status": before}, after={"status": after},
        revision_before=revision_before, revision_after=revision_after,
        persistent_state="plugin_store:gating_provenance",
        undo_hint=({"tool": "set_gate_status", "arguments": {
            "project": ds.name, "marker": inp.marker, "status": undo}} if undo else None))
    return {"receipt": receipt.model_dump(mode="json"), "marker": inp.marker,
            "status": after, "previous": before}


def get_provenance(call, inp):
    from plexora.plugins.gating.server.autogate import provenance

    return {"provenance": provenance.read(call.data.name),
            "revision": provenance.revision(call.data.name)}


def capabilities():
    requires = PLUGIN.requires

    def cap(**kwargs):
        kwargs.setdefault("reads", ("table", "gates"))
        kwargs.setdefault("tags", TAGS)
        return Capability(owner=OWNER, requires=requires, version="1", **kwargs)

    from plexora.plugins.gating import capabilities_session

    return [
        cap(name="gating.profile_marker", entitlement="ai:gating:analytics", tool_name="profile_marker",
            purpose="How hard a marker is to gate, deterministically: five threshold "
                    "estimators and how far apart they land, population separation, "
                    "stability under resampling, distribution class, technical QC (cell "
                    "table and image overview) and a first-tier score that says whether "
                    "the GMM gate can be accepted without looking. Nothing is written.",
            permission="read", input_model=ProfileInput, handler=profile_marker,
            egress="aggregates", reads=("table", "gates", "image"),
            tags=TAGS + ("profile", "qc", "quality", "distribution", "bimodal")),
        cap(name="gating.score_candidates", entitlement="ai:gating:analytics",
            tool_name="score_gate_candidates",
            purpose="Candidate thresholds for a marker, scored before any look: the Auto "
                    "gate, where background stops explaining the cells (onset) and its "
                    "noise ceiling, each gated partner's curve (where the share of "
                    "partner-positive cells has done its rise), exclusive partners and "
                    "sensitivity bounds -- each with distribution, co-expression, "
                    "anti-expression, retention, regional-consistency and morphology "
                    "scores, and the proposal a gating session starts from. For hard "
                    "markers whose mixture splits off noise or spill. Nothing is written.",
            permission="read", input_model=ScoreInput, handler=score_candidates,
            egress="aggregates",
            tags=TAGS + ("candidates", "score", "coexpression", "continuous", "onset")),
        cap(name="gating.hierarchy", entitlement="ai:gating:analytics",
            tool_name="get_marker_hierarchy",
            purpose="The panel as a lineage tree built from the marker vocabulary and the "
                    "panel context (broad, lineage, subtype, state and unplaced stages; "
                    "parents and children), the order gating follows, how reliable each "
                    "gate is as evidence (high, moderate, low, failed -- a gate under "
                    "review never counts), and for one marker which gated references its "
                    "evidence leans on (relevance x reliability, implied relations "
                    "included) and which it avoids, with why. Nothing is written.",
            permission="read", input_model=HierarchyInput, handler=marker_hierarchy,
            egress="aggregates",
            tags=TAGS + ("hierarchy", "lineage", "tree", "reference", "reliability",
                         "dependency")),
        cap(name="gating.calibrate_display", entitlement="ai:gating:analytics", tool_name="calibrate_display",
            purpose="Compute and store the project's display calibration (per-channel "
                    "windows and colours, deterministic from the image overview) that "
                    "headless renders and a mirrored viewer both draw with; lists the "
                    "channels whose calibration raised a flag worth one look. Never "
                    "changes the user's channel list.",
            permission="reversible_write", input_model=CalibrateInput,
            handler=calibrate_display, writes=("display",), reads=("image",),
            egress="aggregates", tags=TAGS + ("display", "contrast", "window", "calibrate")),
        cap(name="gating.sample_cells", entitlement="ai:gating:analytics", tool_name="sample_gating_cells",
            purpose="Which cells to look at for a gate: cells in bands around it "
                    "(oversampled at the boundary, spread over the slide and across dense "
                    "and sparse areas, plus spatially inconsistent ones), or the cells that "
                    "flip between candidate thresholds. Ids, positions and values only.",
            permission="read", input_model=SampleCellsInput, handler=sample_cells,
            egress="aggregates", tags=TAGS + ("sample", "cells", "borderline")),
        cap(name="gating.render_collage", entitlement="ai:gating:analytics", tool_name="render_gating_collage",
            purpose="A pixel-budgeted picture of the cells that decide a gate -- below, at "
                    "and above it (t2), with a reference channel (t3), every band (strata), "
                    "between candidate thresholds (flips), per quadrant against a partner "
                    "(quadrants), or the whole image with positives marked (overview). "
                    "WebP by default; the manifest says which cell is where.",
            permission="read", input_model=CollageInput, handler=render_collage,
            visual_output=True, egress="rendered_pixels",
            reads=("table", "gates", "image", "mask"),
            tags=TAGS + ("render", "visual", "look", "collage", "cells", "check")),
        cap(name="gating.bivariate", entitlement="ai:gating:analytics", tool_name="bivariate_evidence",
            purpose="Two markers' gates against each other: quadrant counts, association, "
                    "the orphan / double-positive fraction for the relation the panel "
                    "expects, a contradiction score, and a density plot only when that "
                    "score is anomalous.",
            permission="read", input_model=BivariateInput, handler=bivariate_evidence,
            egress="rendered_pixels",
            tags=TAGS + ("bivariate", "scatter", "quadrant", "coexpression", "facs")),
        cap(name="gating.qc", entitlement="ai:gating:analytics", tool_name="gating_qc",
            purpose="Panel-wide gate QC: every gated marker's positive fraction and "
                    "provenance, the contradiction score of every partner pair the panel "
                    "context names, and which markers need review.",
            permission="read", input_model=ProjectInput, handler=gating_qc,
            egress="aggregates", tags=TAGS + ("qc", "review", "consistency")),
        cap(name="gating.get_panel_context", entitlement="ai:gating:session", tool_name="get_panel_context",
            purpose="The panel's biology as Plexora resolved it: each marker's role, "
                    "compartment, lineage, whether it is binary, its partners and caveats "
                    "(shipped vocabulary first), which markers are unresolved, and the "
                    "gating order that follows.",
            permission="read", input_model=ContextInput, handler=get_panel_context,
            egress="metadata", reads=("table",), tags=TAGS + ("context", "biology", "panel")),
        cap(name="gating.set_panel_context", entitlement="ai:gating:session", tool_name="set_panel_context",
            purpose="Fill in or correct the panel context: the user's word outranks the "
                    "vocabulary; an agent's fills only markers the vocabulary does not "
                    "know. Context orders markers and picks references; it never moves a "
                    "gate.",
            permission="reversible_write", input_model=SetContextInput,
            handler=set_panel_context, writes=("config",), reads=("table",),
            egress="metadata", tags=TAGS + ("context", "biology", "panel")),
        cap(name="gating.marker_graph", entitlement="ai:gating:session", tool_name="marker_graph",
            purpose="What the BioCognia marker graph (shared with SCIMAP Pro) holds about "
                    "each marker: its node, relations and their evidence, and the gaps to "
                    "fill before gating with it.",
            permission="read", input_model=MarkerGraphInput, handler=marker_graph,
            egress="metadata", tags=TAGS + ("context", "biology", "markers", "graph")),
        cap(name="gating.propose_marker_edges", entitlement="ai:gating:session",
            tool_name="propose_marker_edges",
            purpose="Add what you found about a marker -- with verbatim quotes -- to the "
                    "user's overlay of the marker graph, as an agent's proposal: used once "
                    "verify_marker_evidence finds every quote, or a person states it.",
            permission="reversible_write", input_model=ProposeMarkerEdgesInput,
            handler=propose_marker_edges, writes=("config",), egress="metadata",
            tags=TAGS + ("context", "biology", "markers", "graph")),
        cap(name="gating.verify_marker_evidence", entitlement="ai:gating:session",
            tool_name="verify_marker_evidence",
            purpose="Check the overlay's quotes against their sources (Europe PMC, the Cell "
                    "Ontology) and mark what checks as verified.",
            permission="reversible_write", input_model=VerifyMarkerEvidenceInput,
            handler=verify_marker_evidence, writes=("config",), egress="metadata",
            tags=TAGS + ("context", "biology", "markers", "graph", "evidence")),
        cap(name="gating.set_status", tool_name="set_gate_status",
            purpose="Approve, lock, exclude (or undo any of those for) one marker's gate. "
                    "Locked and approved gates are never overwritten by an agent; excluded "
                    "markers are skipped by automatic runs.",
            permission="reversible_write", input_model=StatusInput, handler=set_gate_status,
            writes=("gates",), persistent=True, egress="metadata",
            tags=TAGS + ("approve", "lock", "exclude", "status")),
        cap(name="gating.provenance", tool_name="get_gate_provenance",
            purpose="Where every gate came from: method (GMM, AI-refined, transferred, "
                    "manual), status, confidence, the run and decisions behind it.",
            permission="read", input_model=ProjectInput, handler=get_provenance,
            egress="metadata", tags=TAGS + ("provenance", "history", "methods")),
        *capabilities_session.capabilities(),
    ]
