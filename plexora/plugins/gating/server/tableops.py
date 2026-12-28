"""Gating work that has to happen where the cell table's file is.

Three things in this plugin cannot be answered with a buffer of values:

- **Writing thresholds into `uns`.** The whole reason the plugin has an AnnData
  path at all -- and it opens the user's file in place, past a consolidated
  zarr index, and rewrites exactly one subtree.
- **Reading them back.** Same file, same codec, same reason.
- **The per-channel mixture fit.** It needs the raw column in its own dtype,
  the whole column for the histogram edges, and a filtered copy for the fit.
  Sending all of that so the primary can do arithmetic on it would be sending
  the table.

There was a fourth -- exporting the whole cell table with each gated marker
rewritten to 1/0 or to a kept-or-zeroed intensity, which streamed because it
was the table by definition. That download is gone, and with it this plugin's
only use of `table_stream`.

Registered on import; `routes.py` imports this module, so they exist wherever
the plugin's server half does.
"""

from __future__ import annotations

from plexora.api import table_operation

#: Refusals these return, in the same shape the ROI plugin's operations use.
INVALID = "invalid"


def _refused(reason, **detail):
    return {"ok": False, "reason": reason, **detail}


def _done(result):
    return {"ok": True, **result}


@table_operation("gating.save_gates")
def save_gates(dataset, payload):
    """Write the active gates into the source file's `uns[<table_name>]`."""
    from plexora.plugins.gating.server import anndata_gates

    try:
        result = anndata_gates.save_gates_to_anndata(
            dataset.table.source,
            payload.get("image_id") or dataset.name,
            payload.get("gates") or {},
            table_name=payload.get("table_name") or "gates",
            imageid_column=payload.get("imageid_column"),
        )
        if payload.get("provenance") is not None:
            result.update(anndata_gates.save_gate_provenance(
                dataset.table.source,
                payload.get("image_id") or dataset.name,
                payload.get("provenance") or [],
                table_name=f"{payload.get('table_name') or 'gates'}_provenance",
                imageid_column=payload.get("imageid_column"),
            ))
        if payload.get("versions"):
            result.update(anndata_gates.save_gate_versions(
                dataset.table.source,
                payload.get("image_id") or dataset.name,
                payload.get("versions") or [],
                table_name=f"{payload.get('table_name') or 'gates'}_versions",
                imageid_column=payload.get("imageid_column"),
            ))
        if payload.get("not_called") is not None:
            result.update(anndata_gates.save_not_called(
                dataset.table.source,
                payload.get("image_id") or dataset.name,
                payload.get("not_called") or {},
                payload.get("n_rows") or 0,
                table_name=payload.get("table_name") or "gates",
                imageid_column=payload.get("imageid_column"),
            ))
        if payload.get("classifier"):
            # The Single Cell Classifier's calls and scores in one request, as
            # a primary from before `gating.save_classifier_marker` sends them
            # (classifier/source_write.py): layers or obsm, and uns.
            from plexora.plugins.gating.server.classifier import source_write

            result.update(source_write.save_classifier(
                dataset.table.source,
                payload.get("image_id") or dataset.name,
                payload["classifier"],
                payload.get("imageid_column"),
            ))
    except ValueError as exc:
        return _refused(INVALID, message=str(exc))
    return _done(result)


@table_operation("gating.save_classifier_marker")
def save_classifier_marker(dataset, payload):
    """One batch of the Single Cell Classifier's markers into the source file:
    their columns of `layers["plexora_binary"|"plexora_scores"]` (or obsm),
    created full size the first time, and their records in
    `uns["plexora_classifier"]` (classifier/source_write.py). A save sends as
    many of these as its base64 needs (`source_write.BATCH_BYTES` each), then
    `gating.save_classifier_done`."""
    from plexora.plugins.gating.server.classifier import source_write

    try:
        result = source_write.save_markers(
            dataset.table.source, payload.get("image_id") or dataset.name, payload,
            payload.get("imageid_column"))
    except ValueError as exc:
        return _refused(INVALID, message=str(exc))
    return _done(result)


@table_operation("gating.save_classifier_done")
def save_classifier_done(dataset, payload):
    """The end of a classifier save: this image's `uns` record made whole, and
    what an earlier save wrote for markers no longer classified cleared."""
    from plexora.plugins.gating.server.classifier import source_write

    try:
        result = source_write.save_done(
            dataset.table.source, payload.get("image_id") or dataset.name, payload,
            payload.get("imageid_column"))
    except ValueError as exc:
        return _refused(INVALID, message=str(exc))
    return _done(result)


@table_operation("gating.load_gates")
def load_gates(dataset, payload):
    """Read gates already present in the source file."""
    from plexora.plugins.gating.server import anndata_gates

    try:
        result = anndata_gates.load_gates_from_anndata(
            dataset.table.source,
            payload.get("image_id") or dataset.name,
            table_name=payload.get("table_name") or "gates",
            imageid_column=payload.get("imageid_column"),
        )
    except ValueError as exc:
        return _refused(INVALID, message=str(exc))
    return _done(result)


@table_operation("gating.gmm")
def gmm(dataset, payload):
    """One channel's fitted density and the gate it implies.

    Body unchanged from where it used to live in `model.get_gating_gmm` -- the
    caching around it stayed on the primary, because a fit is worth caching
    wherever it happened and the cache key does not depend on which machine
    did the arithmetic.
    """
    import numpy as np

    from plexora.plugins.gating.server.model import _curve, auto_gate, values_logged

    channel_name = payload.get("channel")
    selection_ids = payload.get("selection_ids") or []

    packet_gmm = {}

    # Through `columns`, not `frame()[channel]`: a wide table (a whole
    # transcriptome) does not hold its genes in the frame, and `columns`
    # is the one read that knows where they are.
    column_data = np.asarray(dataset.table.columns([channel_name])[channel_name])
    # The histogram the curves below are laid over -- binned on the whole
    # column, in its own units, and deliberately not subsampled. Finite values
    # only: +inf is not scrubbed on load (only -inf is), and one would make
    # the range infinite and the binning raise. The fit skips it too.
    bin_edges = np.histogram_bin_edges(column_data[np.isfinite(column_data)], bins=50)
    midpoints = (bin_edges[1:] + bin_edges[:-1]) / 2

    if selection_ids:
        ids = dataset.table.frame()[dataset.schema.cell_id].to_numpy()
        column_data_filtered = column_data[np.isin(ids, selection_ids)]
    else:
        # No selection to filter by (the only case current callers use, since
        # lasso/spatial-selection was removed).
        column_data_filtered = column_data
        # The cells QC failed are left out of the fit (the caller resolved
        # them and sent them along: a node has no QC store to ask). The
        # histogram edges above stay the whole column's, so the curves sit on
        # the axis the panel draws.
        from plexora.agent import cell_exclusions

        with cell_exclusions.from_payload(payload) as record:
            if record is not None:
                column_data_filtered = cell_exclusions.masked(
                    dataset, channel_name, column_data, record)

    # One fit answers both: where to put the gate, and the two curves that show
    # why it went there. They used to be able to disagree -- the curves were
    # the fit, the gate was a summary of it that ignored their widths -- so the
    # auto button landed somewhere the picture did not explain.
    gate, background, positive = auto_gate(
        column_data_filtered, values_logged(dataset), at=midpoints)
    if gate is not None:
        packet_gmm['gate'] = gate
    packet_gmm['gmm_1'] = _curve(midpoints, background)
    packet_gmm['gmm_2'] = _curve(midpoints, positive)
    # Where the values are, for the decision ledger: how far a gate was moved
    # is told in percent of the cells, and they are only in hand here.
    # `model.gmm_for` takes it off again.
    from plexora import decisions

    packet_gmm['sketch'] = decisions.sketch(column_data_filtered)
    return packet_gmm


# Automatic gating's column work registers its own operations; importing it
# here is what makes a data node offer them wherever this module is imported.
from plexora.plugins.gating.server.autogate import tableops as _autogate_tableops  # noqa: E402,F401
