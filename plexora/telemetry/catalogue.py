"""The feature catalogue: every thing telemetry may say a person did, once.

One entry per feature, `area.object.verb`. The schema's enums are built from
this file and so is the Worker's allowlist (`scripts/sync_telemetry_vectors.py`),
which also ships each entry's facts, so the staff console names, groups and
thresholds features from here and a new feature never needs a console change.

Two flags carry product meaning:

- `qualifies`: doing it makes the day an *active* day (with a dataset open).
  Launching, licence checks, updates, opening Settings and anything Plexora
  does by itself never qualify.
- `completes`: finishing it (a `run` that ended `ok`, or a `use`) counts as a
  completed core workflow, which makes the week an *engaged* one.

`kind`: `action` is counted once per completed gesture (`feature.use`);
`run` has a start and an end (`feature.run`).

Flows are ordered steps; `feature.flow` counts the transitions between them,
and every flow can end in `completed` or `abandoned`.
"""

from __future__ import annotations

from typing import NamedTuple

VIEWER = "plexora"
NOTEBOOK = "notebook"


class Feature(NamedTuple):
    id: str
    label: str
    product: str
    plugin: str
    kind: str
    qualifies: bool
    completes: bool
    entitlement: str | None


def _group(product, plugin, rows):
    out = []
    for row in rows:
        fid, label, kind, *flags = row
        ent = next((f[4:] for f in flags if f.startswith("ent:")), None)
        out.append(Feature(fid, label, product, plugin, kind,
                           "q" in flags or "c" in flags, "c" in flags, ent))
    return out


_ALL = [
    *_group(VIEWER, "core", [
        ("app.update.applied", "Update applied", "action"),
        ("app.licence.activate", "Licence activated", "run"),
        ("app.settings.change", "Setting changed", "action"),
        ("app.tutorial.start", "Tutorial started", "action"),
        ("app.tutorial.finish", "Tutorial finished", "action"),
        ("app.tutorial.skip", "Tutorial skipped", "action"),
        ("app.help.open", "Help opened", "action"),
        ("app.locked.open", "Locked feature opened", "action"),
        ("app.checkout.open", "Checkout opened", "action"),
        ("app.feedback.send", "Feedback sent", "action"),
        ("data.import.inspect", "Import: file inspected", "run"),
        ("data.import.preview", "Import: preview", "run"),
        ("data.import.register", "Import completed", "run", "q"),
        ("data.import.unsupported", "Unsupported file tried", "action"),
        ("data.dataset.create", "Dataset created", "action", "q"),
        ("data.project.edit", "Project edited", "action", "q"),
        ("data.remote.connect", "Remote connected", "run"),
        ("view.channel.toggle", "Channel shown or hidden", "action", "q"),
        ("view.contrast.set", "Contrast set", "action", "q"),
        ("view.contrast.auto", "Auto-contrast", "run", "q"),
        ("view.layer.add", "Layer added", "action", "q"),
        ("view.rotate.set", "Rotated", "action", "q"),
        ("view.flip.set", "Flipped", "action", "q"),
        ("view.hd.toggle", "HD view", "action"),
        ("view.volume.open", "3-D view opened", "action", "q"),
        ("view.volume.mode", "3-D mode changed", "action", "q"),
        ("view.screenshot.save", "Screenshot saved", "action", "q"),
        ("surface.model.create", "Surface created", "run", "q"),
        ("surface.model.refine", "Surface refined", "run", "q"),
        ("surface.model.measure", "Surface measured", "run", "q"),
        ("surface.model.export", "Surface exported", "run", "c"),
        ("ai.chat.turn", "AI chat turn", "run", "q"),
        ("ai.action.approve", "AI action approved", "action", "q"),
        ("ai.action.deny", "AI action denied", "action", "q"),
        ("ai.action.undo", "AI action undone", "action", "q"),
        ("ai.session.run", "AI session", "run", "q"),
    ]),
    *_group(VIEWER, "roi", [
        ("roi.region.create", "Region drawn", "action", "q"),
        ("roi.region.edit", "Region edited", "action", "q"),
        ("roi.region.delete", "Region deleted", "action", "q"),
        ("roi.set.import", "Regions imported", "run", "q"),
        ("roi.set.export", "Regions exported", "run", "c"),
        ("roi.set.save", "Regions saved to table", "run", "c"),
        ("roi.magic.run", "Magic select", "run", "q"),
        ("roi.magic.install", "Magic select model installed", "run"),
    ]),
    *_group(VIEWER, "gating", [
        ("gating.gate.adjust", "Gate dragged", "action", "q"),
        ("gating.gate.commit", "Gate set", "action", "q"),
        ("gating.gate.status", "Gate reviewed", "action", "q"),
        ("gating.auto.run", "Auto gate", "run", "q"),
        ("gating.gates.export", "Gates exported", "run", "c"),
        ("gating.dataset.apply", "Gates applied to dataset", "run", "c"),
        ("gating.session.run", "AI gating session", "run", "c"),
        ("gating.classifier.annotate", "Classifier: cells marked", "action", "q"),
        ("gating.classifier.train", "Classifier trained", "run", "q"),
        ("gating.classifier.adopt", "Classifier adopted", "action", "q"),
        ("gating.classifier.revert", "Classifier reverted", "action", "q"),
        ("gating.classifier.discard", "Classifier discarded", "action", "q"),
        ("gating.classifier.review", "Classifier review", "action", "q"),
        ("gating.classifier.export", "Classifier exported", "action", "q"),
    ]),
    *_group(VIEWER, "qc", [
        ("qc.focus.run", "QC: focus", "run", "q"),
        ("qc.registration.run", "QC: registration", "run", "q"),
        ("qc.segmentation.run", "QC: segmentation", "run", "q"),
        ("qc.artifact.run", "QC: artifacts", "run", "q"),
        ("qc.retention.run", "QC: cells lost across cycles", "run", "q"),
        ("qc.stain.run", "QC: stain", "run", "q"),
        ("qc.volume.run", "QC: 3-D", "run", "q"),
        ("qc.basic.run", "QC: basic", "run", "q"),
        ("qc.finding.review", "QC finding reviewed", "action", "c"),
        ("qc.strictness.set", "QC strictness set", "action", "q"),
        ("qc.result.export", "QC exported", "run", "c"),
        ("qc.session.run", "AI QC session", "run", "c"),
    ]),
    *_group(VIEWER, "segquant", [
        ("segquant.mask.run", "Segmentation", "run", "c"),
        ("segquant.mask.edit", "Mask corrected", "run", "q"),
        ("segquant.model.train", "Segmentation model fine-tuned", "run", "q"),
        ("segquant.table.run", "Quantification", "run", "c"),
    ]),
    *_group(VIEWER, "figure_builder", [
        ("figure.capture.keep", "Capture kept", "action", "q"),
        ("figure.panel.edit", "Figure edited", "action", "q"),
        ("figure.page.export", "Figure exported", "run", "c"),
    ]),
    *_group(VIEWER, "video_studio", [
        ("video.project.create", "Video created", "action", "q"),
        ("video.keyframe.add", "Keyframe added", "action", "q"),
        ("video.file.export", "Video exported", "run", "c"),
    ]),
    *_group(VIEWER, "cell_explorer", [
        ("explorer.column.select", "Explorer column chosen", "action", "q"),
        ("explorer.plot.open", "Explorer plot opened", "action", "q"),
        ("explorer.cells.select", "Cells selected", "action", "q"),
    ]),
    *_group(VIEWER, "transcripts", [
        ("transcripts.gene.add", "Transcript gene added", "action", "q"),
        ("transcripts.group.add", "Transcript group added", "action", "q"),
    ]),
    *_group(VIEWER, "visium_hd", [
        ("visium_hd.gene.add", "Visium HD gene added", "action", "q"),
    ]),
    *_group(NOTEBOOK, "scimap", [
        ("notebook.book.create", "Notebook created", "action", "q"),
        ("notebook.step.add", "Step added", "action", "q"),
        ("notebook.step.delete", "Step deleted", "action", "q"),
        ("notebook.step.run", "Step run", "run", "c"),
        ("notebook.result.view", "Result viewed", "action", "q"),
        ("notebook.result.export", "Result exported", "run", "c"),
        ("notebook.tissue.open", "Seen in tissue", "action", "q"),
        ("notebook.workflow.edit", "Phenotyping workflow edited", "action", "q"),
        ("notebook.workflow.run", "Phenotyping workflow run", "run", "c"),
        ("notebook.names.accept", "Suggested cluster name used", "action", "q"),
        ("notebook.names.set", "Clusters renamed", "action", "q"),
        ("notebook.subset.create", "Subset created", "action", "q"),
        ("notebook.gate.set", "Notebook gate set", "action", "q"),
        ("notebook.qc.review", "Notebook QC reviewed", "action", "c"),
        ("notebook.guide.start", "Guided analysis started", "action"),
        ("notebook.guide.finish", "Guided analysis finished", "action"),
        ("notebook.guide.leave", "Guided analysis left", "action"),
        ("notebook.help.open", "Notebook help opened", "action"),
    ]),
]

FEATURES = {f.id: f for f in _ALL}
if len(FEATURES) != len(_ALL):  # pragma: no cover - a typo in this file
    raise ValueError("duplicate feature id")

#: What clients before the catalogue called things, for the Worker's fold.
LEGACY_FEATURES = {
    "gate.commit": "gating.gate.commit", "gate.brush": "gating.gate.adjust",
    "autogate.run": "gating.auto.run", "gates.export": "gating.gates.export",
    "roi.create": "roi.region.create", "roi.edit": "roi.region.edit",
    "roi.delete": "roi.region.delete", "roi.export": "roi.set.export",
    "roi.import": "roi.set.import", "roi.save": "roi.set.save",
    "figure.keep": "figure.capture.keep", "figure.export": "figure.page.export",
    "column.select": "explorer.column.select", "gene.add": "transcripts.gene.add",
    "gene_group.add": "transcripts.group.add", "hd.gene.add": "visium_hd.gene.add",
    "channel.toggle": "view.channel.toggle", "layer.add": "view.layer.add",
    "rotate": "view.rotate.set", "flip": "view.flip.set",
}

#: Flow id -> its steps, in order. `completed` and `abandoned` end any of them.
FLOWS = {
    "import": ("pick", "inspect", "preview", "configure", "register"),
    "gating_session": ("start", "naming", "packets", "review", "write"),
    "qc_session": ("start", "checks", "packets", "review", "write"),
    "phenotype": ("open", "define", "check", "run", "review", "name"),
    "subset_tree": ("open", "subset", "analyse", "merge"),
    "qc_review": ("open", "findings", "decide", "apply"),
    "analysis": ("open", "quality", "gate", "cluster", "name", "spatial", "compare", "export"),
    "activation": ("open", "start", "approve"),
}
FLOW_ENDS = ("completed", "abandoned")
FLOW_STEPS = tuple(dict.fromkeys([s for steps in FLOWS.values() for s in steps] + list(FLOW_ENDS)))

FRICTION = ("undo", "redo", "repeat", "error_shown", "help", "lock_shown", "lock_clicked")

#: First time per install. The rest of the journey (account, trial, seat,
#: conversion) is the platform's; returning is derived.
MILESTONES = ("first_run", "first_licensed_launch", "first_sample_dataset", "first_own_dataset",
              "first_action", "first_workflow", "first_lock", "first_checkout")

#: Algorithms whose suggestions users keep, change or reject (stream B).
ALGORITHMS = ("gating.gmm", "gating.auto", "gating.session", "gating.classifier",
              "contrast.auto", "qc.focus", "qc.registration", "qc.segmentation", "qc.artifact",
              "qc.retention", "qc.stain", "qc.volume", "roi.magic", "segquant.mask",
              "surface.threshold", "notebook.names", "notebook.phenotype", "ai.action")


def describe() -> dict:
    """The catalogue as the vectors file carries it."""
    return {
        "features": {f.id: {"label": f.label, "product": f.product, "plugin": f.plugin,
                            "kind": f.kind, "qualifies": f.qualifies,
                            "completes": f.completes, "entitlement": f.entitlement}
                     for f in _ALL},
        "legacy": dict(LEGACY_FEATURES),
        "flows": {k: list(v) for k, v in FLOWS.items()},
        "milestones": list(MILESTONES),
        "algorithms": list(ALGORITHMS),
    }
