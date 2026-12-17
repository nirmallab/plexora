"""The Subset step: the cells that meet a set of conditions, as data of their own.

The run is SCIMAP Pro's `tl.subset`, which reads the step's data (all cells, or
another subset) and writes the kept cells to a file of their own in the
notebook's folder. That file is one of the notebook's data objects
(`notebooks.data_list`): steps can be switched onto it, and Save data asks
whether to keep it among the user's files.

A condition is one column and what to keep from it: a list of values for a
category, a range for a number. Every condition must hold (AND).
"""

from __future__ import annotations

import json
import re


def _slug(text) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", str(text or "")).strip("_").lower()[:40] or "subset"


def _typed(values, kind, column) -> list:
    """A condition's values in the column's own type: numbers stay numbers
    (a number column compared with "3" matches nothing), labels are text."""
    if kind != "number":
        return [str(v) for v in values]
    out = []
    for value in values:
        try:
            out.append(float(value))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{column} holds numbers; {value!r} is not one.") from exc
    return out


def clean_where(where, work) -> dict:
    """The step's conditions, checked against the data's columns."""
    columns = {c["name"]: c for c in (work or {}).get("columns") or []}
    out = {}
    if where is not None and not isinstance(where, dict):
        raise ValueError("The conditions could not be read.")
    for column, rule in (where or {}).items():
        column = str(column)
        if column not in columns:
            raise ValueError(f"The data has no column {column}; choose another.")
        kind = columns[column].get("kind")
        if isinstance(rule, dict):
            kept = {}
            for key in ("min", "max"):
                if rule.get(key) not in (None, ""):
                    try:
                        kept[key] = float(rule[key])
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f"{column}: {key} must be a number.") from exc
            if "min" in kept and "max" in kept and kept["min"] > kept["max"]:
                raise ValueError(f"{column}: the lowest value is above the highest.")
            for key in ("in", "not"):
                if rule.get(key):
                    kept[key] = _typed(rule[key], kind, column)
            if kept:
                out[column] = kept
        elif isinstance(rule, (list, tuple)):
            if rule:
                out[column] = _typed(rule, kind, column)
        elif rule not in (None, ""):
            out[column] = _typed([rule], kind, column)
    return out


def describe(where) -> list:
    """Each condition in words, for the step's settings line."""
    out = []
    for column, rule in (where or {}).items():
        if isinstance(rule, dict):
            if "min" in rule and "max" in rule:
                out.append(f"{column} {rule['min']:g} to {rule['max']:g}")
            elif "min" in rule:
                out.append(f"{column} at least {rule['min']:g}")
            elif "max" in rule:
                out.append(f"{column} at most {rule['max']:g}")
            if rule.get("in"):
                out.append(f"{column}: {_values(rule['in'])}")
            if rule.get("not"):
                out.append(f"{column} not {_values(rule['not'])}")
        else:
            out.append(f"{column}: {_values(rule)}")
    return out


def _values(values) -> str:
    values = [f"{v:g}" if isinstance(v, float) else str(v) for v in values]
    return ", ".join(values[:3]) + (f" and {len(values) - 3} more" if len(values) > 3 else "")


def data_id(cell_id) -> str:
    """The data object a Subset step makes: one per step, rerun in place."""
    return f"d_{cell_id}"


def target(document, cell_id, name) -> str:
    """Where a Subset step's file goes before it is saved: Plexora's own cache
    (`store.cache_dir`), never the person's results folder -- the step is the
    record, and the file is made again from it when it is gone. Once saved,
    it lives where it was saved."""
    from plexora.plugins.scimap.server import notebooks, store

    existing = notebooks.data_object(document, data_id(cell_id))
    if existing and existing.get("saved") and existing.get("path"):
        return existing["path"]
    folder = store.cache_dir(document["id"]) / "data"
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder / f"{_slug(name)}-{cell_id}.h5ad")


def with_leave_out(document, work, where) -> dict:
    """`where`, plus `prepare_check: keep` when the data still holds the cells
    Prepare flagged and they are to be left out, so a subset of All cells is
    as clean as one of Measured cells and expression steps run on it."""
    from plexora.plugins.scimap.server import validate

    from plexora.plugins.scimap.server import subsets

    left = (document.get("working") or {}).get("left_out") or {}
    column = validate.FLAG_COLUMN
    expression = subsets.is_expression(where)
    named = subsets.columns_read(where) if expression else where
    if (validate.policy(document) != "leave_out" or not left.get("cells") or column in named
            or validate.is_clean(document, work.get("data_id"))
            or column not in {c["name"] for c in work.get("columns") or []}):
        return where
    if expression:
        return {"all": [where, {"obs": column, "in": ["keep"]}]}
    return {**where, column: ["keep"]}


def carried_layers(work):
    """What `tl.subset` carries besides X: every layer of the data and `.raw`
    (BEGINNER-R4-10). `layers=True` alone carries the named layers but not
    `.raw`, and Cell types from gates, the gated rescale and the log-layer
    steps read `.raw`, so on quality-filtered cells they would refuse. `True`
    when the data's matrices are not known."""
    listed = (work or {}).get("layers")
    if not isinstance(listed, list) or not listed:
        return True
    named = [str(name) for name in listed if name not in (None, "X")]
    return named or None


def _pieces(where, work, document):
    """`subsets.across_pieces`: an image split into tissue pieces since the conditions were written."""
    from plexora.plugins.scimap.server import subsets

    return subsets.across_pieces(where, work, document)


def plan(document, work, p, cell_id) -> dict:
    from plexora.plugins.scimap.server import install

    if not install.supports("subset"):
        from plexora.plugins.scimap.server.adapter import RunError

        raise RunError("not_available", install.why_not("subset"))
    if p.get("node"):
        return _node_plan(document, work, p, cell_id)
    from plexora.plugins.scimap.server import subsets

    if p.get("review") and subsets.is_expression(p.get("where")):
        # Check quality's QC review (qcreview): one expression of what its decisions leave out.
        if not install.supports("subset_tree"):
            from plexora.plugins.scimap.server.adapter import RunError

            raise RunError("not_available", install.why_not("subset_tree"))
        where = with_leave_out(document, work, p["where"])
        conditions = [str((p.get("review") or {}).get("words") or "QC review")]
    else:
        where = clean_where(p.get("where"), work)
        if not where:
            raise ValueError("Add a condition: a column and what to keep from it.")
        conditions = describe(where)
        where = with_leave_out(document, work, _pieces(where, work, document))
    name = str(p.get("name") or "").strip()[:60] or "Subset"
    path = target(document, cell_id, name)
    kwargs = {"where": where, "label": _slug(name), "outputDir": path,
              "layers": carried_layers(work)}
    data = {"id": data_id(cell_id), "name": name, "path": path, "where": where,
            "source": work.get("data_id") or "main"}
    if p.get("markers"):
        # Check quality's leave-out: the markers of the cycles kept (a cycle whose nuclei are lost reads glass).
        if not install.supports("subset_markers"):
            from plexora.plugins.scimap.server.adapter import RunError

            raise RunError("not_available", install.why_not("subset_markers"))
        have = {str(m) for m in work.get("markers") or ()}
        kept = [str(m) for m in p["markers"] if not have or str(m) in have]
        if not kept:
            raise ValueError("None of the markers to keep is in the data.")
        kwargs["markers"] = kept
        data["markers"] = kept
        conditions = [*conditions, f"{len(kept)} of {len(have) or len(kept)} markers"]
    return {"key": "tl.subset", "kwargs": kwargs, "label": None, "before": [],
            # The columns it reads: a rewrite of any of them (regions updated,
            # cell types rerun) marks it outdated by the usual rule.
            "inputs": {f"where:{column}": column for column in (subsets.columns_read(where)
                                                                 if subsets.is_expression(where) else where)},
            "derives": True, "conditions": conditions, "data": data}


def _node_plan(document, work, p, cell_id) -> dict:
    """A node of the subset tree, built: its filter is the chain of filters
    from below its base down to it (`subsets.effective`), read from the data
    the step works on (its base). The chain from the top is recorded, so a
    change to any filter above outdates the build (`subsets.changed`)."""
    from plexora.plugins.scimap.server import install, subsets
    from plexora.plugins.scimap.server.adapter import RunError

    nodes = subsets.nodes_of(document)
    node = subsets.find(nodes, p["node"])
    if node is None:
        raise ValueError("This subset is no longer in the tree.")
    where = subsets.effective(document, nodes, node["id"])
    if not where:
        raise ValueError(f"{node['name']} keeps every cell of its parent: give it a filter first.")
    # Images split into tissue pieces since the filter was written: read as their pieces.
    where = subsets.across_pieces(where, work, document)
    if subsets.is_expression(where):
        if not install.supports("subset_tree"):
            raise RunError("not_available", install.why_not("subset_tree"))
    else:
        where = clean_where(where, work)
    name = node["name"]
    path = target(document, cell_id, name)
    kwargs = {"where": where, "label": _slug(name), "outputDir": path, "layers": carried_layers(work)}
    wanted = subsets.markers_of(nodes, node["id"])
    kept = wanted
    if kept is not None:
        if not install.supports("subset_markers"):
            raise RunError("not_available", install.why_not("subset_markers"))
        have = {str(m) for m in work.get("markers") or ()}
        kept = [m for m in kept if not have or m in have]
        if not kept:
            raise ValueError(f"None of the markers {name} keeps is in the data it is made from.")
        kwargs["markers"] = kept
    return {"key": "tl.subset", "kwargs": kwargs, "label": None, "before": [],
            "inputs": {f"where:{column}": column for column in subsets.columns_read(where)},
            "derives": True, "conditions": [subsets.words(node.get("expr"))],
            "data": {"id": data_id(cell_id), "name": name, "path": path, "where": where,
                     "source": work.get("data_id") or "main", "node": node["id"],
                     "chain": subsets.chain_of(nodes, node["id"]), "markers": wanted}}


def count(document, work, where) -> int:
    """How many cells the conditions keep, without making anything."""
    from plexora.plugins.scimap.server.adapter import scimappro

    from plexora.plugins.scimap.server import subsets

    where = _pieces(where, work, document)
    where = with_leave_out(document, work, where if subsets.is_expression(where) else clean_where(where, work))
    if not where:
        return int(work.get("n_cells") or 0)
    from plexora.plugins.scimap.server.adapter import stream_mode

    sm = scimappro()
    return int(sm.tl.subset(str(work["path"]), where=where, countOnly=True, streamData=stream_mode(),
                            verbose=False, progress=False))


def preview(document, work, where, *, image=None, by=None, sample=20000) -> dict:
    """What the conditions keep, without making anything: `{kept, total,
    share, steps, per_image, by, histograms, sample}`, from SCIMAP Pro's
    preview of `tl.subset` (it reads obs only). With no condition yet,
    everything is kept."""
    from plexora.plugins.scimap.server.adapter import scimappro

    where = clean_where(where, work)
    conditions = describe(where)
    where = with_leave_out(document, work, _pieces(where, work, document))
    column = work.get("image_column") or "imageid"
    categories = {c["name"] for c in work.get("columns") or [] if c.get("kind") == "category"}
    options = {"imageId": column, "sampleSize": int(sample),
               "x": work.get("x_column") or "X_centroid", "y": work.get("y_column") or "Y_centroid"}
    if image is not None:
        options["image"] = str(image)
    if by and by in categories:
        options["by"] = str(by)
    sm = scimappro()
    from plexora.plugins.scimap.server.adapter import stream_mode

    found = sm.tl.subset(str(work["path"]), where=where, preview=options, streamData=stream_mode(),
                         verbose=False, progress=False) or {}
    total = int(found.get("total") or work.get("n_cells") or 0)
    kept = int(found.get("kept") if found.get("kept") is not None else total)
    # Images that keep at least one cell, of the images the data holds.
    per = [v for v in (found.get("per_image") or {}).get("values") or [] if isinstance(v, dict)]
    images_total = len(per) if per else len(work.get("images") or [])
    images_kept = sum(1 for v in per if (v.get("kept") or 0) > 0) if per else (images_total if kept else 0)
    return {**found, "kept": kept, "total": total, "share": (kept / total) if total else 0.0,
            "images_kept": images_kept, "images_total": images_total,
            "where": where, "conditions": conditions}


def script_line(effective, source_var, var) -> str:
    """The export's line for a Subset step. The filter is written as a Python
    literal (`True`, `None`), not JSON, so the script runs as it reads."""
    kwargs = effective.get("kwargs") or {}
    return (f"{var} = sm.tl.subset({source_var}, where={_literal(kwargs.get('where'))}, "
            f"label={kwargs.get('label')!r})")


def _literal(value) -> str:
    """`value` as Python source: dicts, lists, strings, numbers, booleans, None."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_literal(k)}: {_literal(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_literal(v) for v in value) + "]"
    if isinstance(value, bool) or value is None:
        return repr(value)
    if isinstance(value, (int, float)):
        return repr(value)
    return json.dumps(str(value), ensure_ascii=False)
