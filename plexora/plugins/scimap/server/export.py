"""A notebook, written out: a Python script, a Jupyter notebook, a report, or
Plexora's own `.scimap` file.

The script and the Jupyter notebook are the same program -- the exact Scimap
Pro calls each step made, in order, with every argument and seed it ran with
(`run.effective`), so they rerun without Plexora. Paths are relative to the
export (`ROOT`), never this computer's; licence keys, server addresses and
images are never written.

The report is for reading: each step's settings, its headline numbers and its
tables, with the experimental unit beside every one. It says it is not a
workflow.

`.scimap` is a zip Plexora can open again: the notebook, its runs and its
result summaries, optionally the result columns, optionally the working file.
Importing one checks every member and runs nothing.
"""

from __future__ import annotations

import html
import io
import json
import math
import re
import time
import zipfile
from pathlib import Path

from plexora.plugins.scimap.server import lineage, notebooks, store, tools
from plexora.plugins.scimap.server.adapter import RunError

FORMAT = "plexora.scimap"
#: 2: Label cells runs and their cells (`labels/runs.json`, `labels/<step>/v<n>.npz`).
FORMAT_VERSION = 2
ALLOWED_MEMBERS = (".json", ".csv", ".parquet", ".png", ".h5ad", ".npz")


def _done_cells(document):
    out = []
    for index, cell in enumerate(document["cells"], start=1):
        run = notebooks._shown_run(cell)
        if run is not None:
            out.append((index, cell, run))
    return out


def _held(document, cell, run):
    """`(summary body, why)`: the cached numbers of a result the file still
    holds, or why it does not (its content stamps moved; ADVQA-R4-03). An
    export never recomputes."""
    why = None if cell.get("tool") in ("prepare", "gate") else lineage.not_in_file(run, document)
    if why:
        return None, why
    body = store.get_result(document["id"], run["run_id"])
    if body is not None and body.get("stamps", lineage.writes_digest(run)) != lineage.writes_digest(run):
        body = None  # drawn from other content than the run wrote
    return body, None


def _slug(title):
    import re

    return re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("_") or "notebook"


def _step_name(cell) -> str:
    """A step's name; a Custom plot and a Python step go by their title."""
    from plexora.plugins.scimap.server import functionstep, plotstep, pystep

    if cell.get("tool") == plotstep.TOOL:
        return plotstep.title(cell.get("params"))
    if cell.get("tool") == pystep.TOOL:
        return pystep.title(cell.get("params"))
    if cell.get("tool") == functionstep.TOOL and (cell.get("params") or {}).get("function"):
        return functionstep.title(cell["params"]["function"])
    return tools.TOOLS.get(cell["tool"], {}).get("name", cell["tool"])


def _call_lines(cell, run, work, document=None):
    """The Python for one step."""
    tool_id = cell["tool"]
    effective = run.get("effective") or {}
    if effective.get("code"):
        from plexora.plugins.scimap.server import plotstep, pystep

        tables = plotstep._tables(document["id"], effective, document) if document else {}  # noqa: SLF001
        return (pystep if tool_id == pystep.TOOL else plotstep).script(effective, work, {
            step: {"rows": t.astype(object).where(t.notna(), None).values.tolist(), "columns": list(t.columns)}
            for step, t in tables.items()})
    key = effective.get("key")
    kwargs = effective.get("kwargs") or {}
    if tool_id == "prepare":
        made = run.get("working") or {}
        lines = []
        calls = made.get("calls") or []
        read = bool(calls) and all(c.get("function") == "io.readIntensityTable" for c in calls)
        if len(calls) == 1 and read:
            call = calls[0]
            args = ", ".join(f"{k}={v!r}" for k, v in call["kwargs"].items())
            lines.append(f'adata = sm.io.readIntensityTable(str(DATA / {call["file"]!r}), {args})')
        elif read:
            lines.append("parts = []")
            for call in calls:
                args = ", ".join(f"{k}={v!r}" for k, v in call["kwargs"].items())
                lines.append(f'parts.append(sm.io.readIntensityTable(str(DATA / {call["file"]!r}), {args}))')
                if call.get("on_log_scale") == "logged":
                    # Logged already, joined with raw tables logged by the reader: the same layout, the
                    # intensities restored by expm1 (working._on_log_scale).
                    lines.append("import anndata as ad, numpy as np")
                    lines.append("parts[-1].raw = ad.AnnData(np.expm1(parts[-1].X), var=parts[-1].var, "
                                 "obs=parts[-1].obs[[]])")
                    lines.append('parts[-1].layers["log"] = parts[-1].X.copy()')
            keys = [c.get("kwargs", {}).get("customImageid") for c in calls]
            lines.append(f"adata = sm.tl.concatenate(parts, join='inner', keys={keys!r})")
        else:
            left = sorted({m for c in calls for m in c.get("markers_left_out") or ()})
            if left:
                # The working file was made without them (Preprocess > Markers); their values are obs columns.
                lines.append(f"# Left out of the markers under Preprocess (their values are obs columns): {left!r}")
            lines.append(f'adata = sm.io.init(str(DATA / {made.get("file", "working.h5ad")!r}), streamData=False)')
        lines.append(f'adata.obs["imageid"] = adata.obs["imageid"].astype(str).astype("category")')
        if read and made.get("renamed"):
            lines.append("# Marker names, as renamed under Preprocess")
            lines.append(f"adata.var_names = [{made['renamed']!r}.get(m, m) for m in adata.var_names]")
        if read and made.get("markers_left_out"):
            # Left out from the data card (one value in every cell); Prepare keeps their values as obs columns.
            lines.append(f"adata = sm.pp.dropFeatures(adata, dropMarkers={made['markers_left_out']!r})")
        if read:
            lines += _cast_lines(made.get("dtype") or _file_dtype(work))
        if document is not None:
            lines += _sample_lines(document, made, work)
        if (made.get("left_out") or {}).get("cells"):
            left = made["left_out"]
            lines.append(f"# {left['cells']:,} cells hold unmeasured or invalid values: flagged, then left out.")
            lines.append(f"sm.pp.flagInvalid(adata, label={left.get('column') or 'prepare_check'!r})")
            lines.append(f"__VALID__ = sm.tl.subset(adata, where={{{left.get('column') or 'prepare_check'!r}: "
                         f"['keep']}}, label='measured_cells')")
        return lines
    if tool_id == "subset":
        from plexora.plugins.scimap.server import labelbasis, subsetstep

        line = subsetstep.script_line(effective, "adata", "__TARGET__")
        if labelbasis.is_leave_out((effective.get("kwargs") or {}).get("where")):
            # WP36 (BIOLOGIST-R5-01): the leave-out, said; nothing is relabelled.
            return ["# Leave out the cells whose label was decided partly by neighbors (spill, neighbors);",
                    "# every other cell keeps its label.", line]
        return [line]
    if tool_id == "regions":
        # Regions are read out of Plexora; outside it there is no viewer to
        # ask, so the script says so and keeps the calls for a run inside.
        lines = ["# The ROIs are read out of Plexora, so this step needs it running. Without it, the ROIs already in",
                 "# the data file are used; for a file without them, export the ROIs as GeoJSON and use",
                 "# sm.hl.addExternalROI."]
        added = (effective.get("regions") or {}).get("added") or {}
        if added:
            from plexora.plugins.scimap.server.regionstep import BEFORE

            lines.append("# The ROIs are added to a column of the data: cells outside them keep what they had.")
            lines += [f"adata.obs[{name + BEFORE!r}] = adata.obs[{name!r}].copy()" for name in added]
        for step in [*(effective.get("before") or []), {"key": key, "kwargs": kwargs}, *(effective.get("after") or [])]:
            call = {k: v for k, v in (step.get("kwargs") or {}).items() if k != "peer"}
            said = f"sm.{step['key']}(adata, {_args(call, lines)})"
            kept = call.get("regionsLabel") if step["key"] == "hl.syncFromViewer" else None
            lines += ["try:", f"    {said}", "except (sm.hl._viewers.ViewerUnavailable, ValueError):",
                      f"    if {kept!r} not in adata.obs:", "        raise",
                      '    print("Plexora is not open with these images: using the ROIs already in the file.")'] if kept else [said]
        return lines
    if key:
        lines = []
        synced = False
        for step in effective.get("before") or []:
            kwargs = dict(step.get("kwargs") or {})
            if step["key"] == "hl.syncFromViewer" and "qc" in (kwargs.get("what") or ()):
                # Plexora's image QC: the script reads it from a running
                # Plexora (over its bridge, not inside this server).
                kwargs.pop("peer", None)
                lines.append("# Plexora's image QC; needs Plexora running with this project open.")
                lines.append(f"sm.{step['key']}(adata, {_args(kwargs, lines)})")
                continue
            if step["key"] == "hl.syncToViewer":
                continue  # the gates saved into Plexora: a script only needs their values, set below
            if step["key"] == "hl.syncFromViewer":
                # Run outside Plexora, the script has no viewer to read the
                # gates from. A Cell types run carries the thresholds it named
                # its cells with (WP09), so a gate moved since does not change
                # the script (ARCHITECTURE-R5-09); other steps, and Cell types
                # runs made before WP09, carry the working file's gates.
                if not synced:
                    synced = True
                    stored = _run_gates_frame(effective) if tool_id == "celltypes" else None
                    if stored is not None:
                        lines.append("# The gates this run named its cells with, as Plexora stored them with the run.")
                        lines.append(f"adata.uns['gates'] = {stored}")
                    else:
                        if tool_id == "celltypes":
                            lines.append("# This run was made before Plexora kept its gates with the run: these are "
                                         "the working file's gates at export time, which may have moved since.")
                        else:
                            lines.append("# The gates were read out of Plexora by sm.hl.syncFromViewer; these are them.")
                        lines.append(f"adata.uns['gates'] = {_gates_frame(work)}")
                continue
            lines.append(f"sm.{step['key']}(adata, {_args(kwargs, lines)})")
        kwargs = effective.get("kwargs") or {}
        if tool_id == "umap" and kwargs.get("randomState") is None:
            # D10: the record says no seed was set, so a rerun lays the cells out anew.
            lines.append("# No seed was set: the layout differs each run. Pass randomState=0 to fix it.")
        if key != "hl.syncToViewer":
            lines.append(f"sm.{key}(adata, {_args(kwargs, lines)})")
        for step in effective.get("after") or []:
            lines.append(f"sm.{step['key']}(adata, {_args(dict(step.get('kwargs') or {}), lines)})")
        if tool_id in ("composition", "expression"):
            # A folded call (sp.roiEnrichment, sp.roiPseudobulkDE), then the summary the step draws.
            lines += _summary_lines(tool_id, effective)
        if tool_id == "batch":
            # The measures before and after the correction, side by side, as the step's table shows them.
            said = (effective.get("display") or {}).get("metrics") or {}
            if said.get("before") and said.get("after"):
                lines.append(f"print(adata.uns[{said['before']!r}][['value']].join(adata.uns[{said['after']!r}]"
                             "[['value']], lsuffix='_before', rsuffix='_after'))")
        return lines
    if tool_id == "composition" and (effective.get("inputs") or {}).get("split"):
        return _summary_lines(tool_id, effective)
    if tool_id == "composition":
        return [f"counts = sm.pl.barplot(adata, xAxis={kwargs.get('imageId', 'imageid')!r}, "
                f"yAxis={kwargs.get('groupBy')!r}, method='absolute', returnData=True, show=False)",
                f"shares = sm.pl.barplot(adata, xAxis={kwargs.get('imageId', 'imageid')!r}, "
                f"yAxis={kwargs.get('groupBy')!r}, method='percent', returnData=True, show=False)",
                "print(counts)", "print((shares * 100).round(1))"]
    if tool_id == "compare" and not key and (effective.get("display") or {}).get("described"):
        # Owner D14: added with fewer than 3 per group; the shares side by side, never a test.
        by = (effective.get("inputs") or {}).get("by")
        return ["# Describe only: fewer than 3 images per group, so no test, no p and no fold.",
                f"shares = sm.pl.barplot(adata, xAxis={kwargs.get('imageId', 'imageid')!r}, "
                f"yAxis={kwargs.get('groupBy')!r}, groupBy={by!r}, method='percent', returnData=True, show=False)",
                "print((shares * 100).round(1))"]
    if tool_id == "expression":
        markers = kwargs.get("markers")
        return [f"means = sm.pl.heatmap(adata, groupBy={kwargs.get('groupBy')!r}, subsetMarkers={markers!r}, "
                "standardScale=None, returnData=True, show=False)",
                "print(means.round(3))"]
    return []


def _summary_lines(tool_id, effective) -> list:
    """What Cell composition split by a column, or Marker expression comparing two values, draws after its call:
    the shares per value of the column, or each group's means."""
    inputs = effective.get("inputs") or {}
    source = inputs.get("source")
    if tool_id == "composition":
        x = inputs.get("split") or (effective.get("kwargs") or {}).get("imageId") or "imageid"
        return [f"counts = sm.pl.barplot(adata, xAxis={x!r}, yAxis={source!r}, method='absolute', returnData=True, "
                "show=False)",
                f"shares = sm.pl.barplot(adata, xAxis={x!r}, yAxis={source!r}, method='percent', returnData=True, "
                "show=False)",
                "print(counts)", "print((shares * 100).round(1))"]
    markers = (effective.get("display") or {}).get("markers")
    return [f"means = sm.pl.heatmap(adata, groupBy={source!r}, subsetMarkers={markers!r}, standardScale=None, "
            "returnData=True, show=False)",
            "print(means.round(3))"]


def _file_dtype(work) -> str:
    """The working file's stored type, for a Prepare recorded before the
    record kept it; float32 (what SCIMAP Pro writes) when it cannot be read."""
    from plexora.plugins.scimap.server import working

    found = working.stored_dtype(work["path"]) if work.get("exists") and work.get("path") else None
    return found or "float32"


def _cast_lines(dtype) -> list:
    """Cast every matrix to the type the working file stores, right after
    reading: the reader gives float64 in memory, and a clustering on float64
    differs from the notebook's on float32 (POWER-USER-02)."""
    return [f"# The notebook's working file stores the values as {dtype}: the same here, "
            "so every step sees the same numbers.",
            f"adata.X = adata.X.astype({dtype!r})",
            "for _layer in list(adata.layers.keys()):",
            f"    adata.layers[_layer] = adata.layers[_layer].astype({dtype!r})",
            "if adata.raw is not None:",
            "    _raw = adata.raw.to_adata()",
            f"    _raw.X = _raw.X.astype({dtype!r})",
            "    adata.raw = _raw"]


def _sample_lines(document, made, work) -> list:
    """The sample details (Sample details run, else the table Prepare wrote),
    as the `tl.addMetadata` call that wrote them (POWER-USER-11)."""
    from plexora.plugins.scimap.server import pseudo, samples

    found = pseudo.find(document, pseudo.step_id("sample_details")) or {}
    kwargs = dict(((found.get("run") or {}).get("effective") or {}).get("kwargs") or {})
    on = (document.get("working") or {}).get("image_column") or work.get("image_column") or "imageid"
    meta = kwargs.get("metadata")
    if isinstance(meta, dict) and "rows" in meta and "__frame__" not in meta:
        kwargs = samples.call_kwargs(meta, kwargs.get("on") or on)  # recorded before A9a
    elif not kwargs and made.get("metadata"):
        kwargs = samples.call_kwargs(samples.get(document["context"]), on)
    if not kwargs.get("columns"):
        return []
    lines = ["# The sample details set in Plexora: one row per image, onto every cell of it."]
    lines.append(f"sm.tl.addMetadata(adata, {_args(kwargs, lines)})")
    return lines


def _label_runs(document) -> list:
    """`[(column, [runs])]`: each hand-label column's Label cells runs that
    still count, oldest first (an undone run and its undo both left out)."""
    out = []
    for step in document.get("pseudo") or []:
        if step.get("tool") != "label_cells" or not step.get("key"):
            continue
        runs = [r for r in notebooks._versions(document["id"], step["id"]) if r.get("status") == "done"]  # noqa: SLF001
        undone = {r.get("undoes") for r in runs if r.get("undoes")}
        kept = [r for r in runs if not r.get("undoes") and r["run_id"] not in undone]
        if kept:
            out.append((step["key"], step, kept))
    return out


def _cells_literal(path) -> tuple:
    """`(packed, n, count)`: the chosen rows as a zlib-packed bitmask in
    base64, the file's cell count, and how many were chosen."""
    import base64
    import zlib

    import numpy as np

    with np.load(path, allow_pickle=False) as saved:
        rows, n = saved["rows"], int(saved["n"])
    mask = np.zeros(n, dtype=bool)
    mask[rows] = True
    packed = base64.b64encode(zlib.compress(np.packbits(mask, bitorder="little").tobytes(), 9)).decode()
    return packed, n, int(rows.size)


#: Turns a packed selection back into a True/False mask over the rows.
_CELLS_HELPER = (
    "def _cells(packed, n):\n"
    "    \"\"\"Cells drawn by hand in Plexora: a True/False mask over the rows of the prepared data.\"\"\"\n"
    "    import base64, zlib\n"
    "    import numpy as np\n"
    "    bits = np.frombuffer(zlib.decompress(base64.b64decode(packed)), dtype=np.uint8)\n"
    "    return np.unpackbits(bits, bitorder='little')[:n].astype(bool)"
)


def _label_lines(document, column, step, runs) -> list:
    """One `tl.labelCells` call per Label cells run, with its cells."""
    from plexora.plugins.scimap.server import versions

    lines = []
    for run in runs:
        kwargs = dict((run.get("effective") or {}).get("kwargs") or {})
        path = versions.version_dir(store.notebook_dir(document["id"]), step["folder"], run["version"]) / "cells.npz"
        head = f"# Label cells v{run['version']}: drawn by hand in Plexora"
        try:
            packed, n, count = _cells_literal(path)
        except (OSError, KeyError, ValueError):
            lines.append(f"{head}; its cells were not kept, so this label cannot be replayed.")
            lines.append(f"# sm.tl.labelCells(adata, cells=..., value={kwargs.get('value')!r}, label={column!r})")
            continue
        lines.append(f"{head}, {count:,} cells.")
        kwargs = {**{k: v for k, v in kwargs.items() if k != "cells"}, "label": column}
        call = _args(kwargs, lines)
        lines.append(f"sm.tl.labelCells(adata, cells=_cells({packed!r}, {n}), {call})")
    return lines


def _reads_column(run, column) -> bool:
    """Whether a run read `column`: one of its inputs, or a recorded read."""
    effective = (run or {}).get("effective") or {}
    if column in set((effective.get("inputs") or {}).values()):
        return True
    reads = ((run or {}).get("lineage") or {}).get("reads") or []
    return any(t.get("slot") == "obs" and t.get("name") == column for t in reads)


def _out_of_date(document, cell) -> str | None:
    """Why a step's shown result is out of date on the page, or None: the
    export comments it out and says so (BEGINNER-19)."""
    if cell.get("tool") == "prepare":
        return None
    try:
        shown = notebooks._cell_view(cell, document, notebooks.work_for(document, cell), {})  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- the page's own rule failed: fall back to the stored mark
        return (lineage.stale(cell) or {}).get("reason")
    derived = shown.get("derived") or {}
    if shown.get("state") == "outdated" or derived.get("state") in ("outdated", "needs_fixing"):
        return ((shown.get("stale") or {}).get("reason") or derived.get("cause")
                or "its inputs changed since it ran")
    return None


#: What a table argument is called in the script, by the argument it fills.
_FRAME_NAMES = {"gate": "gates", "phenotype": "rules", "workflow": "rules", "metadata": "samples"}


def _args(kwargs, lines) -> str:
    """`k=v, ...` for a call; a table argument (`tools.frame`) is written as a
    DataFrame on the lines before it."""
    out = []
    for k, v in kwargs.items():
        if isinstance(v, dict) and "__frame__" in v:
            name = _FRAME_NAMES.get(k, k)
            spec = v["__frame__"]
            if name == "gates":
                lines.append("# Gates set in Plexora's gating, as log1p of the raw intensity, one column per image.")
            index = f", index={[str(i) for i in spec['index']]!r}" if spec.get("index") is not None else ""
            lines.append(f"{name} = pd.DataFrame({spec.get('rows')!r}, columns={spec.get('columns')!r}{index})")
            out.append(f"{k}={name}")
        else:
            out.append(f"{k}={v!r}")
    return ", ".join(out)


def _gates_frame(work) -> str:
    """`uns["gates"]` of the working file, as the Python that builds it."""
    try:
        from plexora.plugins.scimap.server import results

        frame = results._uns_frame(work["path"], "gates")
    except Exception:  # noqa: BLE001 -- no gates stored: say so in the script
        return "pd.DataFrame()  # no gates were stored"
    frame = frame.reset_index()
    first = str(frame.columns[0])
    rows = [[None if isinstance(v, float) and v != v else v for v in row] for row in frame.values.tolist()]
    return (f"pd.DataFrame({rows!r}, columns={[str(c) for c in frame.columns]!r})"
            f".set_index({first!r}).astype(float)")


def _run_gates_frame(effective) -> str | None:
    """`uns["gates"]` as a Cell types run saw it, from the thresholds stored
    with the run (`gate_thresholds`, `{project: {marker: [low, high]}}`): one
    row per marker, one column per image, the lower bound as the gate (what
    `hl.syncFromViewer` writes), on the scale that call was told to bring them to. None for a run made before
    they were stored."""
    stored = effective.get("gate_thresholds")
    if not isinstance(stored, dict):
        return None
    images = []  # (image, project, log), as the run read them
    for step in effective.get("before") or []:
        if step.get("key") != "hl.syncFromViewer":
            continue
        kwargs = step.get("kwargs") or {}
        for image in kwargs.get("subset") or []:
            images.append((str(image), str(kwargs.get("project")), bool(kwargs.get("log"))))
    if not images:
        return None
    markers = sorted({str(m) for project in stored.values() for m in (project or {})})
    rows = []
    for marker in markers:
        row = [marker]
        for _image, project, log in images:
            gate = (stored.get(project) or {}).get(marker)
            row.append(_on_scale(float(gate[0]), _was_logged(effective, project, stored), log) if gate else None)
        rows.append(row)
    columns = ["markers", *(image for image, _, _ in images)]
    return f"pd.DataFrame({rows!r}, columns={columns!r}).set_index('markers').astype(float)"


#: No intensity's log1p comes near it (a 32-bit image's largest is 22): a gate above it is on the raw scale.
_LOG_TOP = 25


def _was_logged(effective, project, stored):
    """Whether a run's stored gates of one project are on log1p. A run made before that was kept with it: raw when
    a gate is too large for a log, else as the project's gates are now; None when nothing says."""
    kept = (effective.get("gate_logged") or {}).get(project)
    if kept is not None:
        return bool(kept)
    if any(gate[0] > _LOG_TOP for gate in (stored.get(project) or {}).values()):
        return False
    try:
        from plexora.plugins.scimap.server import gates

        return bool(gates._gates_of(project)["logged"])  # noqa: SLF001
    except Exception:  # noqa: BLE001 -- the project is gone
        return None


def _on_scale(value, was, log) -> float:
    if was is None or was == log:
        return value
    return math.log1p(max(value, 0.0)) if log else math.expm1(value)


def _header(document):
    versions = {}
    for _, _, run in _done_cells(document):
        versions.update({k: v for k, v in (run.get("software") or {}).items() if v})
    context = document.get("context") or {}
    return {
        "title": document.get("title") or "SCIMAP notebook",
        "context": f"{context.get('kind', '')} {context.get('name', '')}".strip(),
        "projects": context.get("projects") or [],
        "versions": versions,
        "exported": time.strftime("%Y-%m-%d %H:%M"),
    }


def _unit_note(unit) -> str:
    """The step's unit under its heading. Cells and neighbor pairs are never
    called replicates (BIOLOGIST-05); with a cross-image test the test's unit
    is named and the pairs describe (POWER-USER-R5-01)."""
    unit = unit or {}
    if not unit.get("unit"):
        return ""
    n = unit.get("nReplicates")
    what = {"cell": "cells, each counted separately: describes, does not test",
            "edge": "neighbor pairs, not independent: describes, does not test"}.get(
        str(unit["unit"]), f"{unit['unit']}, each counted once")
    described = unit.get("descriptive") or {}
    if described.get("unit") == "edge":
        what += f" in the test across images; {described.get('nReplicates')} neighbor pairs describe them"
    return f"\n\nUnit: {n} {what}."


def _script_colors(document, work) -> dict:
    """The notebook's map (WP35) over the label columns its data hold: the main file's, and each subset's own."""
    from plexora.plugins.scimap.server import palette

    kept = palette.stored(document.get("id"))
    held = [work] if work.get("columns") else []
    for entry in notebooks.data_list(document)[1:] if kept else ():
        try:
            held.append(notebooks.work_of(document, entry["id"]))
        except Exception:  # noqa: BLE001 -- a subset whose file is gone: its steps are not exported either
            continue
    names = {c.get("name") for one in held for c in one.get("columns") or () if c.get("kind") == "category"}
    return {name: kept[name] for name in sorted(kept) if name in names and kept[name]}


def _own_work(document, cell, work) -> dict:
    """The data a step ran on: the main file's, or its subset's (whose gates, columns and units are its own)."""
    data_id = notebooks.data_id_of(document, cell)
    if data_id == notebooks.MAIN or cell["tool"] == "prepare":
        return work
    try:
        return notebooks.work_of(document, data_id)
    except Exception:  # noqa: BLE001 -- the subset's file is gone: what the main file says
        return work


def _program(document, work):
    """`[(markdown, code)]` per step, for the script and the notebook."""
    head = _header(document)
    preamble = (
        "from pathlib import Path\n"
        "import os\n\n"
        "import pandas as pd\n"
        "import scimappro as sm\n\n"
        "# The folder this export is in; set SCIMAP_EXPORT_ROOT to run it from elsewhere.\n"
        "_HERE = Path(__file__).resolve().parent if '__file__' in globals() else Path.cwd()\n"
        "ROOT = Path(os.environ.get('SCIMAP_EXPORT_ROOT') or _HERE)\n"
        "# Put the cell table(s) named below in this folder.\n"
        "DATA = ROOT / 'data'"
    )
    versions = ", ".join(f"{k} {v}" for k, v in head["versions"].items())
    intro = (f"# {head['title']}\n\nExported from Plexora's SCIMAP notebook on {head['exported']}. "
             f"Context: {head['context']}" + (f" ({', '.join(head['projects'])})" if len(head['projects']) > 1 else "")
             + "." + (f"\n\nRan with {versions}." if versions else ""))
    taken = (document.get("adopted") or {}).get(notebooks.MAIN) or {}
    if taken:
        intro += ("\n\nUsed from the imported file, not made by a step here: "
                  + ", ".join(f"{slot.partition(':')[2]} ({entry.get('label') or entry.get('role')})"
                              for slot, entry in sorted(taken.items())) + ".")
    done = _done_cells(document)
    stale = {cell["id"]: why for _, cell, _ in done if (why := _out_of_date(document, cell))}
    if stale:
        # Out-of-date results are not replayed as if current (BEGINNER-19).
        intro += ("\n\nOut of date in the notebook, so commented out below: "
                  + "; ".join(f"{i:02d} {tools.TOOLS.get(c['tool'], {}).get('name', c['tool'])}"
                              for i, c, _ in done if c["id"] in stale) + ".")
    labels = _label_runs(document)
    if labels:
        preamble += "\n\n" + _CELLS_HELPER
    colors = _script_colors(document, work)
    if colors:
        preamble += ("\n\n# The notebook's colour for each category (one per column, as in every plot there).\n"
                     "# Pass COLORS['<column>'] to a plot (customColors=, or color= for barplot) to match it.\n"
                     f"COLORS = {colors!r}")
    blocks = [(intro, preamble)]
    names = _variables(document)
    told = set()
    for index, cell, run in done:
        # A hand label goes in before the first step that reads it.
        for entry in [e for e in labels if _reads_column(run, e[0])]:
            labels.remove(entry)
            blocks.append((f"## Label cells: {entry[0]}", "\n".join(_label_lines(document, *entry))))
        name = _step_name(cell)
        note = f"## {index:02d} {name}" + _unit_note(run.get("experimental_unit"))
        lines = _call_lines(cell, run, _own_work(document, cell, work), document)
        if cell["tool"] == "prepare":
            lines = [line.replace("__VALID__", names.get("d_valid", "adata_measured_cells")) for line in lines]
        if cell["tool"] != "prepare":
            # Each data object is its own variable: a step on a subset reads
            # `adata_<name>`, and a Subset step makes one.
            var = names.get(notebooks.data_id_of(document, cell), "adata")
            made = names.get(((run.get("effective") or {}).get("data") or {}).get("id"), "adata_subset")
            lines = [re.sub(r"\badata\b", var, line).replace("__TARGET__", made) for line in lines]
            lines = [re.sub(r"__DATA_(.+?)__", lambda m: names.get(m[1], "adata"), line) for line in lines]
        if lines and cell["id"] in stale:
            note += (f"\n\nOut of date in the notebook: {str(stale[cell['id']]).rstrip('.')}. "
                     "Not run here; rerun it in Plexora first.")
            lines = [f"# {line}" for line in lines]
        if lines:
            blocks.append((note, "\n".join(lines)))
        blocks += _summary_blocks(document, told, cell["id"])
    blocks += _summary_blocks(document, told)
    for entry in labels:  # read by no step
        blocks.append((f"## Label cells: {entry[0]}", "\n".join(_label_lines(document, *entry))))
    saves = ["adata.write_h5ad(ROOT / 'results.h5ad')"]
    for data_id, var in names.items():
        if data_id != notebooks.MAIN:
            saves.append(f"{var}.write_h5ad(ROOT / '{var[len('adata_'):]}.h5ad')")
    blocks.append(("## Save", "\n".join(saves)))
    return blocks


def _until(document, told, cell_id=None) -> list:
    """The summary cells not written yet that stand after `cell_id` or before it (None: the rest). `told`: written ones."""
    from plexora.plugins.scimap.server import summaries

    held, order = summaries.between(document), [None, *(c["id"] for c in document.get("cells") or ())]
    upto = order[:order.index(cell_id) + 1] if cell_id in order[1:] else order
    now = [s for at in upto for s in held.get(at) or () if s["id"] not in told]
    told.update(s["id"] for s in now)
    return now


def _summary_blocks(document, told, cell_id=None) -> list:
    from plexora.plugins.scimap.server import summaries

    return [("## Summary\n\n" + summaries.markdown(document, s), "") for s in _until(document, told, cell_id)]


def _variables(document) -> dict:
    """`{data_id: variable}`: `adata` for the prepared data, `adata_<name>`
    for each subset, unique."""
    out, taken = {notebooks.MAIN: "adata"}, {"adata"}
    for entry in notebooks.data_list(document)[1:]:
        base = "adata_" + (re.sub(r"[^A-Za-z0-9]+", "_", str(entry.get("name") or "subset")).strip("_").lower()
                           or "subset")
        name, i = base, 2
        while name in taken:
            name, i = f"{base}_{i}", i + 1
        taken.add(name)
        out[entry["id"]] = name
    # A Subset step that ran before its data was registered still gets a name.
    for cell in document.get("cells") or []:
        if cell.get("tool") == "subset":
            out.setdefault(f"d_{cell['id']}", f"adata_subset_{cell['id'][-4:]}")
    return out


def script(document, work) -> str:
    out = []
    for markdown, code in _program(document, work):
        comment = "\n".join(f"# {line}" if line else "#" for line in markdown.splitlines())
        out.append(f"{comment}\n{code}\n" if code else f"{comment}\n")
    return '"""' + (document.get("title") or "SCIMAP notebook") + ', exported from Plexora."""\n\n' \
        + "\n".join(out)


def ipynb(document, work) -> str:
    cells = []
    for markdown, code in _program(document, work):
        if markdown:
            cells.append({"cell_type": "markdown", "metadata": {}, "source": markdown.splitlines(True)})
        if code:
            cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                          "source": code.splitlines(True)})
    return json.dumps({"nbformat": 4, "nbformat_minor": 5,
                       "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3",
                                                   "language": "python"},
                                    "plexora": {"format": FORMAT, "notebook": document.get("title")}},
                       "cells": cells}, indent=1)


def _swatch(colors, name) -> str:
    """A category's square in the notebook's colour (WP35), or nothing."""
    colour = (colors or {}).get(str(name))
    if not colour or not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(colour)):
        return ""
    return f"<span class='sw' style='background:{colour}'></span>"


def _table_html(head, rows, colors=None, head_colors=None):
    """A table; `colors` puts each row's category square before its first
    cell, `head_colors` before each column heading (WP35)."""
    th = "".join(f"<th>{_swatch(head_colors, h)}{html.escape(str(h))}</th>" for h in head)
    body = "".join("<tr>" + "".join(f"<td>{_swatch(colors, v) if i == 0 else ''}"
                                    f"{html.escape('—' if v is None else str(v))}</td>" for i, v in enumerate(r))
                   + "</tr>" for r in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>"


def _colors_of(work, column) -> dict:
    """A label column's colours as the notebook keeps them (WP35)."""
    for info in work.get("columns") or ():
        if info.get("name") == column and info.get("kind") == "category":
            return dict(info.get("colors") or {})
    return {}


def _in_result(cell, body, work) -> list:
    """WP19: "In your result" for the step's first view (its first panel, else the default view)."""
    from plexora.plugins.scimap.server import reading, views

    panels = cell.get("views") or []
    first = panels[0] if panels and isinstance(panels[0], dict) else {}
    view = first.get("view") or (views.DEFAULTS.get(views.FAMILY.get(cell.get("tool")) or "") or (None,))[0]
    return reading.in_result(cell.get("tool"), view, body, opts=first.get("opts") or {},
                             mode=(work or {}).get("data_mode"))


def _questions_html(document) -> str:
    """The questions first, each hypothesis with its verdict, the numbers behind it and the steps they come from."""
    from plexora.plugins.scimap.server import questions

    try:
        asked = questions.ledger(document["id"])["questions"]
    except store.UnknownNotebook:  # a document that is not saved has none
        return ""
    parts = []
    for q in asked:
        parts.append(f"<section><h2>{html.escape(q['text'])}</h2>")
        if q["answer"]:
            stands = ", ".join(f"{s['number']:02d} {s['name']}" for s in q["answer"]["steps"])
            parts.append("".join(f"<p>{html.escape(p)}</p>" for p in q["answer"]["text"].split("\n\n"))
                         + (f"<p class='meta'>Written by the assistant from {html.escape(stands)}.</p>" if stands else ""))
        for h in q["hypotheses"]:
            steps = ", ".join(f"{s['number']:02d} {s['name']}" for s in h["steps"] if s.get("number"))
            parts.append(f"<p><span class='tag {'computed' if h['tone'] != 'warn' else 'hypothesis'}'>"
                         f"{html.escape(h['word'])}</span> {html.escape(h['text'])}</p>")
            if h.get("said"):
                parts.append(f"<p class='meta'>{html.escape(h['said'])}{html.escape(' From ' + steps + '.') if steps else ''}</p>")
            parts += [f"<p class='note'>Objection: {html.escape(str(c['text']))}</p>"
                      for c in h["objections"] if c["state"] == "open"]
        parts.append("</section>")
    return "".join(parts)


#: How long the report's plots may take in all, in seconds, and how wide each is kept, in pixels.
REPORT_SECONDS = 120
REPORT_WIDTH = 1400


def _pictures(document, work):
    """`(cell, run) -> html` of the plots a step shows, drawn as their downloads are. A plot that cannot be drawn
    leaves the numbers under it; past `REPORT_SECONDS` in all, the rest say where to look."""
    import base64
    import io
    import time

    from PIL import Image

    from plexora.plugins.scimap.server import figures, registry

    began = time.monotonic()

    def picture(raw) -> str:
        with Image.open(io.BytesIO(raw)) as image:
            image = image.convert("RGB")
            if image.width > REPORT_WIDTH:
                image = image.resize((REPORT_WIDTH, round(image.height * REPORT_WIDTH / image.width)), Image.LANCZOS)
            out = io.BytesIO()
            image.quantize(256).save(out, "PNG", optimize=True)
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()

    def of(cell, run) -> str:
        # An Image overlay is the image itself, read in the viewer: the report draws the step's own plot instead.
        plotted = {**cell, "views": [p for p in cell.get("views") or [] if (p or {}).get("view") != "overlay"]}
        try:
            _, _, there, effective, display = notebooks._figure_inputs(document["id"], cell["id"])  # noqa: SLF001
            own = registry.added(cell["tool"])
            drew = own is not None and own.export is not None and (own.make is None or effective.get("drew"))
            shown = [{"name": "picture", "title": _step_name(cell), "view": "picture"}] if drew else []
            if own is None or own.export is None or own.make is not None:
                shown += [s for s in figures.plan(cell["tool"], effective, there, display, plotted) if s.get("view") != "picture"]
        except Exception:  # noqa: BLE001 -- the numbers stand without the plot
            return ""
        made, drawn = [], set()
        for spec in shown:
            if time.monotonic() - began > REPORT_SECONDS:
                made.append("<p class='meta'>Plot left out: this report was taking too long. It is in the notebook.</p>")
                break
            try:
                raw, _ = notebooks.figure_file(document["id"], cell["id"], spec["name"], "png", view=spec.get("view"),
                                               opts=spec.get("opts"))
                if raw in drawn:
                    continue  # two views of one result that download as the same figure
                drawn.add(raw)
                made.append(f"<figure><img alt='{html.escape(str(spec.get('title') or ''), quote=True)}' src='{picture(raw)}'>"
                            f"<figcaption>{html.escape(str(spec.get('title') or ''))}</figcaption></figure>")
            except Exception:  # noqa: BLE001 -- a view with no file (a table), or one that would not draw
                continue
        return "".join(made)

    return of


def _answers_told(document) -> set:
    """The answers the report's questions already give: `{(conversation, turn)}`."""
    from plexora.plugins.scimap.server import questions

    try:
        asked = questions.ledger(document["id"])["questions"]
    except (KeyError, store.UnknownNotebook):
        return set()
    return {(q["answer"].get("conversation"), q["answer"].get("turn")) for q in asked if q.get("answer") and q["answer"].get("conversation")}


def report(document, work, pictures=None) -> str:
    from plexora.plugins.scimap.server import summaries

    head = _header(document)
    parts = [f"<h1>{html.escape(head['title'])}</h1>",
             f"<p class='meta'>{html.escape(head['context'])} · exported {head['exported']} · "
             f"{html.escape(', '.join(f'{k} {v}' for k, v in head['versions'].items()))}</p>",
             "<p class='note'>A report to read. To run the analysis again, export the script or the Jupyter notebook.</p>", _questions_html(document)]
    told, written = _answers_told(document), set()

    def close(cell_id=None):
        parts.extend(summaries.as_html(document, s) for s in _until(document, written, cell_id)
                     if (s.get("conversation"), s.get("turn")) not in told)

    done = _done_cells(document)
    for index, cell, run in done:
        if index > 1:
            close(document["cells"][index - 2]["id"])
        name = _step_name(cell)
        parts.append(f"<section><h2>{index:02d} {html.escape(name)}</h2>")
        chips = tools.chips(cell["tool"], run.get("effective") or {}, work)
        if chips:
            parts.append("<p class='chips'>" + " · ".join(html.escape(c) for c in chips) + "</p>")
        body, why = _held(document, cell, run)
        if why:
            parts.append(f"<p class='note'>{html.escape(why)}</p></section>")
            continue
        body = body or {}
        unit = body.get("unit") or {}
        from plexora.plugins.scimap.server import headlines

        said = headlines.text(body.get("headline"))
        if said:
            parts.append(f"<p>{html.escape(said)}</p>")
        if unit.get("text"):
            parts.append(f"<p class='meta'>{html.escape(unit['text'])}</p>")
        if pictures:
            parts.append(pictures(cell, run))
        # The caveats the page folds under the headline (what the test cannot say, what chance means).
        for note in body.get("notes") or ():
            if isinstance(note, dict) and note.get("kind") == "caveat" and note.get("text"):
                parts.append(f"<p class='note'>{html.escape(str(note['text']))}</p>")
        said = _in_result(cell, body, work)
        if said:
            # WP19: "In your result" for the step's first view, each sentence tagged as on the page.
            parts.append("<div class='inres'><p class='meta'>In your result</p><ul>" + "".join(
                f"<li><span class='tag {s['kind']}'>{'Computed' if s['kind'] == 'computed' else 'Could mean'}"
                f"</span> {html.escape(s['text'])}</li>" for s in said) + "</ul></div>")
        effective = run.get("effective") or {}
        source = (effective.get("inputs") or {}).get("source")
        # A grouping's counts; a comparison's `groups` are the names of the two sides.
        if body.get("groups") and all(isinstance(g, dict) and "pct" in g for g in body["groups"]):
            parts.append(_table_html(["Group", "Cells", "%"],
                                     [[g["id"], f"{g['count']:,}", f"{g['pct']:.1f}"] for g in body["groups"]],
                                     colors=_colors_of(work, effective.get("label") or body.get("column"))))
        if body.get("categories") and body.get("pcts") and body.get("images"):
            parts.append(_table_html(["Image"] + body["categories"],
                                     [[img] + [f"{v:.1f}" for v in row] for img, row in zip(body["images"], body["pcts"])],
                                     head_colors=_colors_of(work, source)))
        if body.get("matrices") and body.get("categories"):
            for image, matrix in body["matrices"].items():
                # The interaction matrix is observed over expected (log2), as on
                # the page; the row-scaled score is not (COMPUTATIONAL-01).
                grid = (matrix.get("log_ratio") or matrix.get("score")) if isinstance(matrix, dict) else matrix
                what = "log2 neighbors vs chance, " if isinstance(matrix, dict) and matrix.get("log_ratio") else ""
                parts.append(f"<p class='meta'>{html.escape(image)}: {what}from row to column</p>")
                parts.append(_table_html([""] + body["categories"],
                                         [[c] + [None if v is None or v != v or v in (float("inf"), float("-inf")) else f"{v:.2f}"
                                                 for v in row]
                                          for c, row in zip(body["categories"], grid)]))
        parts.append("</section>")
    close()
    style = ("body{font-family:'Source Sans 3','Source Sans Pro',system-ui,sans-serif;color:#344054;"
             "max-width:980px;margin:40px auto;padding:0 24px}h1{font-size:22px;color:#1d2939}"
             "h2{font-size:15px;color:#1d2939;margin:28px 0 6px}.meta{font-size:12px;color:#6b7689}"
             ".note{font-size:13px;background:#f4f5f8;border-radius:8px;padding:10px 12px}"
             ".chips{font-size:12px;color:#526075}table{border-collapse:collapse;font-size:12px;margin:8px 0}"
             "th,td{border-bottom:1px solid #eef0f4;padding:4px 10px;text-align:right}"
             "th:first-child,td:first-child{text-align:left}th{color:#526075;font-weight:600}"
             ".sw{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px;vertical-align:0}"
             ".inres ul{margin:4px 0 8px;padding-left:18px;font-size:13px}.inres li{margin:2px 0}"
             ".tag{font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;border-radius:4px;"
             "padding:1px 5px;margin-right:4px}.tag.computed{background:#eef2f7;color:#344054}"
             ".tag.hypothesis{background:#fdf3e4;color:#8a5a14}figure{margin:12px 0 16px}figure img{max-width:min(100%,760px)}"
             "figcaption{font-size:12px;color:#6b7689}")
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><title>{html.escape(head['title'])}"
            f"</title><style>{style}</style></head><body>{''.join(parts)}</body></html>")


def _public_document(document):
    """The notebook without this computer's paths."""
    from plexora.plugins.scimap.server import summaries

    clean = json.loads(json.dumps(document))
    clean.pop("results_dir", None)
    clean.pop("label_undo", None)
    clean["summaries"] = summaries.carried(document)
    if clean.get("working"):
        clean["working"] = {k: v for k, v in clean["working"].items() if k not in ("path", "results_dir")}
    for entry in clean.get("data") or []:
        if isinstance(entry, dict):
            entry.pop("path", None)  # a data object's file is this computer's (ADVQA-R4-11)
    for cell in [*(clean.get("cells") or []), *(clean.get("pseudo") or [])]:
        cell["job_id"] = None
        run = cell.get("run") or {}
        for each in (run, run.get("previous") or {}):
            _public_run(each)
    return clean


def _public_run(each) -> dict:
    """One run record without this computer's paths (in place)."""
    if each.get("working"):
        each["working"] = {k: v for k, v in each["working"].items() if k not in ("path", "results_dir")}
    effective = each.get("effective") or {}
    effective.pop("results_dir", None)
    (effective.get("data") or {}).pop("path", None)
    (effective.get("kwargs") or {}).pop("outputDir", None)
    if isinstance(each.get("lineage"), dict):
        each["lineage"].pop("file", None)
    return each


def _label_history(document) -> dict:
    """`{step id: [run]}`: every Label cells run, oldest first, without paths,
    so an import keeps the whole history the script replays."""
    out = {}
    for step in document.get("pseudo") or []:
        if step.get("tool") == "label_cells":
            runs = [_public_run(json.loads(json.dumps(r))) for r in notebooks._versions(document["id"], step["id"])]  # noqa: SLF001
            if runs:
                out[step["id"]] = runs
    return out


def native(document, work, include):
    """The `.scimap` file: bytes, or with the data a temporary file positioned at its start (a working file of
    several GB is streamed into the zip and out to the download, never held in memory twice)."""
    import tempfile

    buffer = tempfile.TemporaryFile() if include == "data" and work.get("exists") else io.BytesIO()
    # The cells of every Label cells run, so an imported notebook replays its
    # hand-drawn labels (WP12 left, ARCHITECTURE-13). A file without them is
    # still version 1, which an older Plexora opens.
    history = _label_history(document)
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        manifest = {"format": FORMAT, "version": FORMAT_VERSION if history else 1, "contents": include,
                    "title": document.get("title"), "exported_at": time.time(),
                    "software": notebooks.software()}
        zf.writestr("manifest.json", json.dumps(manifest, indent=1))
        public = _public_document(document)
        from plexora.plugins.scimap.server import palette

        kept = palette.stored(document.get("id"))
        if kept:
            public["palette"] = kept  # the notebook's colours travel with it (WP35)
        from plexora.plugins.scimap.server import questions

        asked = questions.carried(document.get("id"))
        if asked:
            public["questions"] = asked  # what it asks, and the tests written down before they were run
        zf.writestr("notebook.json", json.dumps(public, indent=1))
        summaries, gone = {}, {}
        for _, cell, run in _done_cells(document):
            body, why = _held(document, cell, run)
            if why:
                gone[run["run_id"]] = why
            elif body is not None:
                summaries[run["run_id"]] = body
        zf.writestr("results/summaries.json", json.dumps(summaries))
        if history:
            zf.writestr("labels/runs.json", json.dumps(history, indent=1))
        for name, path in _label_files(document):
            zf.write(path, name)
        if gone:
            # Results the file no longer holds are named, not exported.
            zf.writestr("results/not_in_file.json", json.dumps(gone, indent=1))
        if include in ("results", "data") and work.get("exists"):
            stale = {(run.get("effective") or {}).get("label") for _, _, run in _done_cells(document)
                     if run["run_id"] in gone}
            labels = [((run.get("effective") or {}).get("label")) for _, _, run in _done_cells(document)
                      if run["run_id"] not in gone and (run.get("effective") or {}).get("label") not in stale]
            # The hand-drawn label columns too (Label cells runs).
            labels += [str(step["key"]) for step in document.get("pseudo") or []
                       if step.get("tool") == "label_cells" and step.get("key") and step["key"] not in labels]
            columns = [c for c in labels if c and c in {x["name"] for x in work.get("columns") or []}]
            if columns:
                import pandas as pd

                from plexora.plugins.scimap.server import results

                frame = pd.DataFrame({c: results.obs_column(work["path"], c) for c in columns})
                frame.insert(0, "imageid", results.obs_column(work["path"], work.get("image_column") or "imageid"))
                if work.get("cell_column"):
                    frame.insert(1, work["cell_column"], results.obs_column(work["path"], work["cell_column"]))
                zf.writestr("results/columns.csv", frame.to_csv(index=False))
        if include == "data" and work.get("exists"):
            # Stored, not deflated: an h5ad is compressed already, and DEFLATE over it only cost time.
            zf.write(work["path"], f"data/{Path(work['path']).name}", compress_type=zipfile.ZIP_STORED)
    if isinstance(buffer, io.BytesIO):
        return buffer.getvalue()
    buffer.seek(0)
    return buffer


def _label_member(step_id, version) -> str:
    return f"labels/{step_id}/v{int(version)}.npz"


def _label_files(document) -> list:
    """`[(member, path)]`: the kept cells (`cells.npz`) of every Label cells run."""
    from plexora.plugins.scimap.server import versions

    out = []
    for step in document.get("pseudo") or []:
        if step.get("tool") != "label_cells" or not step.get("folder"):
            continue
        for run in notebooks._versions(document["id"], step["id"]):  # noqa: SLF001
            path = versions.version_dir(store.notebook_dir(document["id"]), step["folder"], run["version"]) / "cells.npz"
            if path.is_file():
                out.append((_label_member(step["id"], run["version"]), path))
    return out


#: The largest cells file or columns table an import unpacks.
_IMPORT_MAX_BYTES = 256 * 1024 * 1024


def _label_folder(step) -> str:
    """A Label cells step's folder, made here from its key, never taken from the file."""
    from plexora.plugins.scimap.server import pseudo

    return pseudo.folder_of("label_cells", step.get("key"))


def _read_cells(raw: bytes):
    """`(rows, n)` from a bundle's cells file, or None when it is not one."""
    import numpy as np

    try:
        with np.load(io.BytesIO(raw), allow_pickle=False) as saved:
            rows, n = np.asarray(saved["rows"]), int(saved["n"])
    except (OSError, KeyError, ValueError, TypeError, zipfile.BadZipFile):
        return None
    if rows.ndim != 1 or rows.dtype.kind not in "iu" or n < 0 or (rows.size and (rows.min() < 0 or rows.max() >= n)):
        return None
    return rows.astype(np.int64), n


def _save_cells(dest, rows, n) -> None:
    import numpy as np

    dest.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(dest, rows=rows, n=np.int64(n))


def _imported_labels(made_id, document, members, columns) -> list:
    """Put each Label cells run's cells in the new notebook's version folders:
    from the bundle's `labels/` member, else (a bundle written before they
    were carried) from its column in `results/columns.csv`. Returns the
    `(step id, version)` pairs whose cells came from the column."""
    import numpy as np

    from plexora.plugins.scimap.server import versions

    rebuilt = []
    root = store.notebook_dir(made_id)
    for step in document.get("pseudo") or []:
        if step.get("tool") != "label_cells" or not step.get("key"):
            continue
        for run in notebooks._versions(made_id, step["id"]):  # noqa: SLF001
            dest = versions.version_dir(root, step["folder"], run["version"]) / "cells.npz"
            found = members.get(_label_member(step["id"], run["version"]))
            if found is not None:
                _save_cells(dest, *found)
                continue
            value = ((run.get("effective") or {}).get("kwargs") or {}).get("value")
            column = columns.get(str(step["key"])) if columns is not None else None
            if run.get("undoes") or value is None or column is None:
                continue
            chosen = np.flatnonzero(column.astype(str).to_numpy() == str(value))
            _save_cells(dest, chosen, len(column))
            rebuilt.append((step["id"], run["version"]))
    return rebuilt


def build(notebook_id, fmt, include="workflow"):
    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    name = _slug(document.get("title") or "notebook")
    if fmt == "py":
        return f"{name}.py", "text/x-python", script(document, work)
    if fmt == "ipynb":
        return f"{name}.ipynb", "application/x-ipynb+json", ipynb(document, work)
    if fmt in ("verdicts", "verdicts.json"):
        # Each verdict reproduced with SCIMAP Pro alone: the steps, then the judgement (reproduce.py).
        from plexora.plugins.scimap.server import reproduce

        return reproduce.build(notebook_id, fmt)
    if fmt == "html":
        return f"{name}.html", "text/html", report(document, work, _pictures(document, work))
    if fmt == "scimap":
        if include not in ("workflow", "results", "data"):
            raise RunError("invalid_input", f"unknown contents {include!r}")
        return f"{name}.scimap", "application/zip", native(document, work, include)
    raise RunError("invalid_input", f"unknown format {fmt!r}")


def estimate(notebook_id) -> dict:
    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    workflow = len(json.dumps(_public_document(document))) + 4096
    n = int(work.get("n_cells") or 0)
    labels = sum(1 for _, _, run in _done_cells(document) if (run.get("effective") or {}).get("label"))
    results_size = workflow + n * (labels + 2) * 8
    data = results_size + int(work.get("size") or 0)
    return {"workflow": workflow, "results": results_size, "data": data}


def import_native(payload, kind=None, ref=None) -> dict:
    """Open a `.scimap` file as a new notebook. Runs nothing; refuses anything
    it does not recognise. `payload`: the file's bytes, or a seekable file (an
    upload is read from its stream, never into memory whole)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(payload) if isinstance(payload, (bytes, bytearray)) else payload)
    except zipfile.BadZipFile as exc:
        raise RunError("invalid_input", "That is not a .scimap file.") from exc
    with zf:
        for info in zf.infolist():
            name = info.filename
            if name.startswith("/") or ".." in Path(name).parts or not name.endswith(ALLOWED_MEMBERS):
                raise RunError("invalid_input", f"The file holds something unexpected: {name}")
            if name.endswith(".npz") and not re.fullmatch(r"labels/c_[0-9a-f]{8}/v\d+\.npz", name):
                raise RunError("invalid_input", f"The file holds something unexpected: {name}")
            # Every member read here is checked by its unpacked size first: a small zip can unpack to
            # gigabytes. The data member is never read (the notebook attaches its data itself).
            if not name.startswith("data/") and info.file_size > _IMPORT_MAX_BYTES:
                raise RunError("invalid_input", f"{name} in that file is too large to open "
                               f"({info.file_size / 1e6:,.0f} MB).")
        try:
            manifest = json.loads(zf.read("manifest.json"))
            document = json.loads(zf.read("notebook.json"))
        except (KeyError, ValueError) as exc:
            raise RunError("invalid_input", "That .scimap file is incomplete.") from exc
        try:
            summaries = json.loads(zf.read("results/summaries.json"))
        except (KeyError, ValueError):
            summaries = {}
        # The hand-drawn labels' cells, and the result columns (WP12 left).
        cells_of = {}
        for info in zf.infolist():
            if not info.filename.endswith(".npz"):
                continue
            found = _read_cells(zf.read(info)) if info.file_size <= _IMPORT_MAX_BYTES else None
            if found is None:
                raise RunError("invalid_input", f"The file holds something unexpected: {info.filename}")
            cells_of[info.filename] = found
        columns_csv = None
        try:
            info = zf.getinfo("results/columns.csv")
        except KeyError:
            info = None
        if info is not None and info.file_size <= _IMPORT_MAX_BYTES:
            columns_csv = zf.read(info)
        try:
            history = json.loads(zf.read("labels/runs.json"))
        except (KeyError, ValueError):
            history = {}
    if manifest.get("format") != FORMAT or int(manifest.get("version", 0)) > FORMAT_VERSION:
        raise RunError("invalid_input", "That file was written by a newer Plexora.")
    for cell in document.get("cells") or []:
        if cell.get("tool") not in tools.TOOLS:
            raise RunError("invalid_input", f"The notebook uses an unknown tool: {cell.get('tool')}")
    # The Label cells history rides through the id remap with the notebook,
    # so a label made on a subset still names the subset's new id.
    labels = [p for p in document.get("pseudo") or [] if isinstance(p, dict) and p.get("tool") == "label_cells"]
    document["__label_history__"] = {p["id"]: history.get(p["id"]) for p in labels
                                     if isinstance(history, dict) and isinstance(history.get(p.get("id")), list)}
    document = _remap_ids(document)
    from plexora.plugins.scimap.server import summaries as closings

    closings.taken_in(document)
    history = document.pop("__label_history__", None) or {}
    for step in document.get("pseudo") or []:
        # A pseudo-step's folder is made here from its tool and key, never
        # taken from the file.
        if isinstance(step, dict) and step.get("tool"):
            from plexora.plugins.scimap.server import pseudo

            step["folder"] = pseudo.folder_of(step["tool"], step.get("key"))
    runs = []
    for cell in [*(document.get("cells") or []), *(document.get("pseudo") or [])]:
        cell["job_id"] = None
        run = cell.get("run") or {}
        kept = [r for r in history.get(cell["id"]) or [] if isinstance(r, dict) and r.get("run_id")]
        for each in [*kept, run, run.get("previous") or {}]:
            if each.get("run_id"):
                # Its tokens name the other notebook's file: none holds here.
                each.pop("lineage", None)
                each["imported"] = True
                runs.append((cell["id"], each))
        if cell.get("run") and not cell.get("pseudo"):
            lineage.mark(cell, IMPORTED)
            cell["stale"]["kind"] = "imported"  # the page says Imported and offers Run, not Keep
    # The result columns the file carries (results/columns.csv): kept with the
    # notebook, named on it, and read for any hand-drawn label whose cells the
    # file does not carry (a file written before it carried them).
    columns = None
    if columns_csv is not None:
        import pandas as pd

        try:
            columns = pd.read_csv(io.BytesIO(columns_csv), dtype=str, keep_default_na=False)
        except (ValueError, pd.errors.ParserError):
            columns = None
    if columns is not None:
        document["imported_columns"] = {"file": "imported/columns.csv", "cells": int(len(columns)),
                                        "columns": [str(c) for c in columns.columns]}
    # A data object's file is the other notebook's: each is made again here
    # when its step runs (QA-STATE-09), never shared by a path.
    for entry in document.get("data") or []:
        if isinstance(entry, dict):
            entry.update(path=None, saved=False)
    document.pop("label_undo", None)
    if kind and ref:
        from plexora.plugins.scimap.server import context

        document["context"] = context.resolve(kind, ref)
    document.pop("id", None)
    document.pop("revision", None)
    document["working"] = None
    document["title"] = f"{document.get('title') or 'Notebook'} (imported)"
    from plexora.plugins.scimap.server import context

    document["results_dir"] = context.default_results_dir(document["context"])
    document.pop("data_choice", None)
    # The data here, as for a new notebook: asked when another notebook
    # works on it (owner D1), never the exported notebook's file.
    notebooks.attach_working(document, "ask")
    kept, asked = document.pop("palette", None), document.pop("questions", None)
    made = store.create(document)
    if asked:
        from plexora.plugins.scimap.server import questions

        questions.put_carried(made["id"], asked)
    if isinstance(kept, dict) and kept:
        from plexora.plugins.scimap.server import palette

        palette.put_stored(made["id"], kept)
    for cell_id, run in runs:
        record = {"cell_id": cell_id, **{k: v for k, v in run.items() if k != "previous"}}
        store.put_run(made["id"], record)
        body = summaries.get(run["run_id"])
        if isinstance(body, dict):
            # Shown as the exported notebook's, not recomputed here.
            store.put_result(made["id"], run["run_id"], {**body, "imported": True,
                                                         "stamps": lineage.writes_digest(record)})
    if columns is not None:
        dest = store.notebook_dir(made["id"]) / "imported" / "columns.csv"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(columns_csv)
    _imported_labels(made["id"], made, cells_of, columns)
    return made


#: What an imported step says until it is run here.
IMPORTED = "From the exported notebook (not recomputed here). Run it to recompute."


def _remap_ids(document) -> dict:
    """Every step gets a new id, and every place the old one is written (data
    ids `d_<step>`, pinned inputs, per-step result names) follows it, so an
    import never writes under the source notebook's names (ADVQA-R4-11). The
    old id stays in `imported_id`."""
    mapping = {}
    for cell in document.get("cells") or []:
        if cell.get("id"):
            mapping[cell["id"]] = store.new_cell_id()
    text = re.sub(r"c_[0-9a-f]{8}", lambda m: mapping.get(m.group(0), m.group(0)), json.dumps(document))
    out = json.loads(text)
    back = {new: old for old, new in mapping.items()}
    for cell in out.get("cells") or []:
        if cell.get("id") in back:
            cell["imported_id"] = back[cell["id"]]
    return out
