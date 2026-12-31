"""What was set aside, why, by whom, and on what evidence: never silently.

An exclusion is a record (`exclusion.recorded`), never a deletion: the cells
stay in every table, and every downstream count can say what it left out.

    target_kind   cell, cluster, region, image, sample, patient or dataset
    target        what was set aside (`{ids}`, `{cluster, column}`, `{n}`...)
    reason        technical (a QC failure) or biologically_unusual (kept apart
                  for a look, never dropped from a test)
    criterion     `{metric, op, threshold, value}`: the metric is one of
                  `QC_METRICS`. A result, a label or a hypothesis is never a
                  criterion -- a sample is not excluded because it
                  contradicts what was expected
    evidence_ref  the run whose numbers the criterion read
    approved      whether it is applied: code applies a technical exclusion
                  it can corroborate; a model's flag alone is a proposal

`lift` takes one back (`exclusion.lifted`), with why; the record stays.
`samplesExcluded(reader, dataset)` is what a cohort test passes as
`excludeSamples`.
"""

from __future__ import annotations

from ._text import digest
from .store import actorOf

TARGETS = ("cell", "cluster", "region", "image", "sample", "patient", "dataset")
REASONS = ("technical", "biologically_unusual")
#: The measurements an exclusion may rest on: quality, never a result.
QC_METRICS = ("cell_area", "marker_intensity", "nuclear_intensity", "total_counts", "n_genes", "pct_mito",
              "doublet_score", "cells_after_qc", "section_failed", "background_dominated", "tiny_cluster",
              "doublet_hint", "model_flag", "spatial_outlier", "focus", "tissue_fold",
              # An image's own quality (`pp.imageQcMetrics`), each an outlier from the cohort or past a bar.
              "cell_count", "tissue_fraction", "cell_density", "area_spread", "saturation", "dropout",
              "dynamic_range", "marker_median")
SAMPLE_KINDS = ("image", "sample", "patient")

#: `pp.imageQcMetrics`' metric names as exclusion metrics: a nuclear channel's intensity is its own metric,
#: because every cell has a nucleus and a dim or empty one is never the tissue's biology.
IMAGE_METRICS = {"cells": "cell_count", "tissueFraction": "tissue_fraction", "density": "cell_density",
                 "areaMedian": "cell_area", "areaSpread": "area_spread", "focus": "focus",
                 "saturation": "saturation", "dropout": "dropout", "dynamicRange": "dynamic_range",
                 "medianRatio": "marker_median"}


def imageFlags(flags, *, nuclear=(), saturationBar=0.05, focusBad=None) -> list:
    """Each flagged image as `{image, criterion, corroborated, flags}`: what would set it aside, and whether
    code corroborates that the defect is technical.

    `flags` are `pp.imageQcMetrics`' rows (`uns[label + "_flags"]`). Corroborated -- applied -- only where
    no biology produces the reading: a channel with `saturationBar` of its cells at the detector's ceiling,
    a nuclear channel (`nuclear`, marker names) dim or empty beside the cohort, or a focus column beyond
    the cohort on its bad side (`focusBad`, `"low"` or `"high"`). Every other flag -- a marker's median or
    range, the density, the cells' size, the tissue's coverage, a small image -- could be the tissue
    itself (a tumour with no T cells has a dim CD8 channel), so it is proposed and left to a person."""
    nuclear = {str(m) for m in nuclear}
    byImage: dict = {}
    for row in flags:
        byImage.setdefault(str(row["image"]), []).append(row)
    out = []
    for image, rows in byImage.items():
        seen = []
        for row in rows:
            metric, marker = row["metric"], str(row.get("marker") or "")
            value = float(row["value"])
            if metric == "saturation" and value >= saturationBar:
                seen.append(("saturation", row, f"{marker} at the ceiling in {100 * value:.1f}% of cells "
                                                f"(bar {100 * saturationBar:g}%)"))
            elif marker in nuclear and ((metric == "dropout" and row["direction"] == "high")
                                        or (metric == "medianRatio" and row["direction"] == "low")):
                seen.append(("nuclear_intensity", row,
                             f"nuclear channel {marker} " + (f"near zero in {100 * value:.0f}% of cells"
                                                             if metric == "dropout"
                                                             else f"at {value:.2f}x the cohort's median")))
            elif metric == "focus" and focusBad and row["direction"] == focusBad:
                seen.append(("focus", row, f"focus {value:.3g} against the cohort's {row['cohortMedian']:.3g}"))
        lead = seen[0][1] if seen else max(rows, key=lambda r: abs(r["z"]) if r["z"] == r["z"] else 0.0)
        metric = seen[0][0] if seen else IMAGE_METRICS.get(lead["metric"], "marker_intensity")
        criterion = {"metric": metric, "op": "<" if lead["direction"] == "low" else ">",
                     "threshold": float(lead["threshold"]), "value": round(float(lead["value"]), 4),
                     "measure": lead["metric"], "kind": str(lead.get("kind") or "outlier")}
        if lead.get("marker"):
            criterion["marker"] = str(lead["marker"])
        if lead["z"] == lead["z"]:
            criterion["z"] = round(float(lead["z"]), 2)
        criterion["flags"] = [f"{r['metric']}{':' + str(r['marker']) if r.get('marker') else ''} "
                              f"{float(r['value']):.3g} ({r['direction']})" for r in rows][:8]
        criterion["corroborated"] = [said for _, _, said in seen]
        out.append({"image": image, "criterion": criterion, "corroborated": bool(seen), "n_flags": len(rows)})
    return out


class ExclusionError(ValueError):
    """An exclusion that may not be recorded."""


def _check(target_kind, reason, criterion):
    if target_kind not in TARGETS:
        raise ExclusionError(f"an exclusion's target is one of {TARGETS}, not {target_kind!r}")
    if reason not in REASONS:
        raise ExclusionError(f"an exclusion's reason is one of {REASONS}, not {reason!r}")
    metric = (criterion or {}).get("metric")
    if metric not in QC_METRICS:
        raise ExclusionError(f"an exclusion rests on a quality metric ({', '.join(QC_METRICS)}), not {metric!r}: "
                             "a result or a hypothesis is never a reason to set data aside")


def record(store, *, dataset, target_kind, target, reason, criterion, evidence_ref=None, approved=False, by=None,
           note=None, key=None) -> dict:
    """Record one exclusion; `{exclusion_id, revision}`. Idempotent on its content."""
    _check(target_kind, reason, criterion)
    actor = actorOf(by or {"kind": "scimappro", "name": "investigation"})
    body = {"dataset": dataset, "target_kind": target_kind, "target": target, "reason": reason,
            "criterion": criterion, "evidence_ref": evidence_ref}
    eid = f"ex_{digest(body, 8)}"

    def work(tx):
        if tx.exclusion(eid) is not None:
            return {"exclusion_id": eid, "existing": True}
        tx.emit("exclusion.recorded", {"id": eid, **body, "approved": bool(approved), "by": actor,
                                       "note": str(note or "")[:300]})
        return {"exclusion_id": eid}

    result, revision = store.transact(key or f"exclusion:{eid}", work, actor=actor)
    return {**(result or {"exclusion_id": eid}), "revision": revision}


def lift(store, exclusion_id, *, why, by=None) -> dict:
    actor = actorOf(by or "user")

    def work(tx):
        if tx.exclusion(exclusion_id) is None:
            raise ExclusionError(f"no exclusion {exclusion_id!r}")
        tx.emit("exclusion.lifted", {"id": exclusion_id, "why": str(why)[:300], "by": actor})
        return {"exclusion_id": exclusion_id}

    result, revision = store.transact(f"lift:{exclusion_id}:{digest(why, 4)}", work, actor=actor)
    return {**(result or {}), "revision": revision}


def active(reader, dataset=None) -> list:
    """The exclusions in force (recorded, not lifted)."""
    return [e for e in reader.exclusions(dataset=dataset) if not e.get("lifted_rev")]


def samplesExcludedBy(reader, dataset, *, approvedOnly=True) -> dict:
    """`{column: [ids]}`: what `samplesExcluded` sets aside, by the obs column each id is a value of."""
    out: dict = {}
    for e in active(reader, dataset):
        if e["target_kind"] not in SAMPLE_KINDS or e["reason"] != "technical":
            continue
        if approvedOnly and not e.get("approved"):
            continue
        target = e.get("target") or {}
        out.setdefault(str(target.get("column") or ""), set()).update(str(i) for i in target.get("ids") or ())
    return {column: sorted(ids) for column, ids in out.items()}


def samplesExcluded(reader, dataset, *, approvedOnly=True) -> list:
    """The sample-level ids an applied technical exclusion sets aside: what a cohort test leaves out."""
    out = []
    for e in active(reader, dataset):
        if e["target_kind"] not in SAMPLE_KINDS or e["reason"] != "technical":
            continue
        if approvedOnly and not e.get("approved"):
            continue
        out += [str(i) for i in (e.get("target") or {}).get("ids") or ()]
    return sorted(set(out))


def summary(reader, dataset) -> dict:
    """`{rows, by_kind}` for the report: every exclusion with its criterion and whether it was applied."""
    rows = []
    for e in reader.exclusions(dataset=dataset):
        target = e.get("target") or {}
        rows.append({"id": e["id"], "kind": e["target_kind"], "reason": e["reason"],
                     "criterion": e.get("criterion") or {}, "approved": bool(e.get("approved")),
                     "lifted": bool(e.get("lifted_rev")), "evidence_ref": e.get("evidence_ref"),
                     "n": target.get("n") if target.get("n") is not None else len(target.get("ids") or ()),
                     "target": target, "by": (e.get("by") or {}).get("name") or (e.get("by") or {}).get("kind"),
                     "note": e.get("note")})
    kinds = {}
    for row in rows:
        if row["approved"] and not row["lifted"]:
            kinds[row["kind"]] = kinds.get(row["kind"], 0) + (row["n"] or 0)
    return {"rows": rows, "by_kind": kinds}
