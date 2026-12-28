"""QC's side of the decision ledger (`plexora.decisions`): what a person made of
what a check found.

A finding itself is kept in the QC result, with the person's word on it
(`user_state`), so the ledger's row is written when they decide
(`decisions.decided`): a region approved, reshaped, relabelled or deleted, a
reason or a channel's verdict dismissed, and the threshold a check's regions
were written at against the one it suggested. A region reshaped loses the
outline QC drew from its result; the ledger's row has both.
"""

from __future__ import annotations

import functools
import logging
from datetime import datetime

from plexora import decisions
from plexora.plugins.qc.server import schemas

_log = logging.getLogger(__name__)

_DETECTORS = {"blur": "qc.focus", "registration": "qc.registration", "artifacts": "qc.artifact",
              "segmentation": "qc.segmentation", "stack": "qc.volume", "qc3d": "qc.volume",
              "dna_retention": "qc.retention", "consolidated": None}
_CATEGORIES = {"blur_focus": "qc.focus", "registration": "qc.registration",
               "segmentation": "qc.segmentation", "tissue_acquisition": "qc.artifact",
               "staining_signal": "qc.stain"}


def _never_fails(fn):
    @functools.wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:  # noqa: BLE001 -- the review stands
            _log.debug("QC ledger: %s failed", fn.__name__, exc_info=True)
            return None
    return run


def algorithm_of(candidate) -> str | None:
    """The check a region came from; None for one a person drew."""
    detector = str(candidate.get("detector") or "")
    if candidate.get("created_by") == "user" or detector in ("user", "sam", ""):
        return None
    return _DETECTORS.get(detector) or _CATEGORIES.get(schemas.category_of_class(candidate.get("class")),
                                                       "qc.artifact")


def _when(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _region(project, candidate, outcome, *, kept=None, reason=None, settle=False):
    algorithm = algorithm_of(candidate)
    if algorithm is None:
        return
    decisions.decided(project, algorithm, candidate.get("roi_id"), outcome, slot="qc.region",
                      value=decisions.outline(candidate.get("geometry")), kept=kept, reason=reason, settle=settle,
                      at=_when(candidate.get("created_at")),
                      facts={"algo_version": str(candidate.get("detector_version") or "") or None,
                             "confidence": candidate.get("confidence")})


@_never_fails
def approved(project, candidate, *, changed=False):
    if changed:
        _region(project, candidate, decisions.ADJUSTED, reason="relabelled")
    _region(project, candidate, decisions.ACCEPTED, reason="approved", settle=True)


@_never_fails
def redrawn(project, candidate, geometry):
    """Before the candidate takes the new outline."""
    _region(project, candidate, decisions.ADJUSTED, kept=decisions.outline(geometry), reason="redrawn")


@_never_fails
def relabelled(project, candidate):
    _region(project, candidate, decisions.ADJUSTED, reason="relabelled")


@_never_fails
def deleted(project, candidate):
    _region(project, candidate, decisions.REJECTED, reason="dismissed")


@_never_fails
def dismissed(project, key, *, restored=False):
    """A cell reason, one marker's reason or a channel's verdict set aside, or
    put back."""
    finding, marker = key["finding"], key.get("marker") or key.get("channel")
    algorithm = "qc.stain" if finding == "channel" else \
        "qc.retention" if key.get("reason") == "dna_loss" else \
        _CATEGORIES.get(schemas.category_of_reason(key.get("reason")), "qc.artifact")
    subject = ":".join(str(part) for part in (finding, key.get("reason"), marker) if part)
    decisions.decided(project, algorithm, subject, decisions.ACCEPTED if restored else decisions.REJECTED,
                      slot="qc.finding", marker=marker, reason=None if restored else "dismissed")


@_never_fails
def written_at(call, project, algorithm, subject, bar):
    """A person wrote a check's regions: at the threshold it suggested, or at
    the one they moved it to."""
    if getattr(call.policy, "principal", None) != "viewer" or bar.get("auto") is None:
        return
    same = decisions.same(float(bar["auto"]), float(bar["value"]), 1e-6)
    decisions.decided(project, algorithm, subject, decisions.ACCEPTED if same else decisions.ADJUSTED,
                      slot="qc.bar", value=float(bar["auto"]), kept=float(bar["value"]),
                      reason="approved" if same else None, settle=True)
