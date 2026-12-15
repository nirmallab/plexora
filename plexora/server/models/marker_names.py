"""Renaming the markers of a cell table: what to rename to, and the write.

Two surfaces ask for it, and they share everything below the screen:

- the viewer's channel-names dialog, which has just renamed the image's
  channels and offers to carry the names over to the table (`plan_from_channels`,
  then `rename_h5ad` on the user's file);
- the SCIMAP notebook's Preprocess step, where the scientist pastes a list, a
  mapping or a file, or types names one by one (`parse`, `plan_from_input`),
  and Prepare renames the notebook's working copy (`rename_anndata`).

**Why the matching is tiered.** A table often holds fewer markers than the
image has channels: DNA, autofluorescence and failed stains are left out
before analysis. So "the third name goes to the third marker" is wrong as soon
as one was dropped, and a wrong name is worse than an old one: gating and
phenotyping believe it. Each marker is matched by the most reliable link the
file offers, and the answer says which one it was:

1. `var["channelIndex"]` -- SCIMAP Pro's quantification writes where each
   marker sits in the image.
2. The same name -- the marker is called what the channel was called.
3. `uns["all_markers"]` -- SCIMAP Pro keeps the full panel there, in image
   order, when markers were left out of `var`.
4. A name that differs only in case, spaces or punctuation.
5. Position, only when the table has exactly one marker per name.

A marker no tier reaches keeps its name, and is listed as such.
"""

from __future__ import annotations

import ast
import json
import re
from typing import Iterable

#: How each row was matched, worded for the screen.
HOW = {
    "channel_index": "channel index",
    "name": "same name",
    "all_markers": "position in the full panel",
    "similar": "similar name",
    "position": "position",
    "mapping": "your mapping",
    "list": "position in your list",
}

class RenameError(ValueError):
    """Something the user can act on, already worded for them."""


# -- reading what was pasted ---------------------------------------------------


def _clean(value) -> str:
    text = str(value if value is not None else "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


def parse(text) -> dict:
    """What a pasted block holds.

    `{"kind": "empty"}`, `{"kind": "list", "names": [...]}` (an ordered list,
    one name per line or comma-separated on one line), or `{"kind": "mapping",
    "pairs": [[old, new], ...]}` (a JSON or Python dict, or one `old -> new`
    per line: `->`, `→`, `=>`, `:` or `=`, or a tab, `,` or `;` between two
    columns; the lines may mix them).
    """
    text = str(text or "").strip()
    if not text:
        return {"kind": "empty"}
    if text[0] in "{[":
        value = None
        try:
            value = json.loads(text)
        except ValueError:
            try:
                value = ast.literal_eval(text)
            except (ValueError, SyntaxError):
                value = None
        if isinstance(value, dict):
            return {"kind": "mapping", "pairs": [[_clean(k), _clean(v)] for k, v in value.items()]}
        if isinstance(value, (list, tuple)):
            return {"kind": "list", "names": [_clean(v) for v in value if _clean(v)]}
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) == 1:
        # One line is a list, whatever separates it ("CD3, CD4, CD8"), unless
        # it has an arrow: a mapping of one name has to say which way it goes.
        for arrow in ("->", "→", "=>"):
            if arrow in lines[0]:
                old, new = lines[0].split(arrow, 1)
                return {"kind": "mapping", "pairs": [[_clean(old), _clean(new)]]}
        parts = re.split(r"[,\t;]", lines[0])
        return {"kind": "list", "names": [_clean(p) for p in parts if _clean(p)]}
    pairs = [_pair(line) for line in lines]
    if all(pair and pair[0] for pair in pairs):
        return {"kind": "mapping", "pairs": pairs}
    return {"kind": "list", "names": [_clean(line) for line in lines if _clean(line)]}


def _pair(line):
    """One `old -> new` line as [old, new], or None. An arrow, `:` or `=` may
    be followed by anything; a comma, tab or semicolon must split the line in
    exactly two, since a table of more columns is not a mapping."""
    for arrow in ("->", "→", "=>", ":", "="):
        if arrow in line:
            old, new = line.split(arrow, 1)
            return [_clean(old), _clean(new)]
    for sep in ("\t", ",", ";"):
        if line.count(sep) == 1:
            old, new = line.split(sep)
            return [_clean(old), _clean(new)]
    return None


#: Column titles that name the marker column of a panel file (MCMICRO's
#: markers.csv calls it `marker_name`).
_NAME_HEADERS = ("marker_name", "marker", "markers", "name", "channel_name", "channel")


def from_grid(grid) -> dict:
    """`parse` for a file already read by `channel_file.read_grid`.

    One column is a list (a title row is kept out when it is one of the usual
    titles); two columns are a mapping, old then new; a panel file with a
    `marker_name` column (MCMICRO) is a list of that column. Anything else is
    refused with what to do instead.
    """
    if not grid:
        return {"kind": "empty"}
    width = len(grid[0])
    head = [str(cell).strip().lower() for cell in grid[0]]
    if width == 1:
        rows = grid[1:] if head[0] in _NAME_HEADERS else grid
        return {"kind": "list", "names": [row[0] for row in rows if row[0]]}
    for title in _NAME_HEADERS:
        if title in head:
            at = head.index(title)
            return {"kind": "list", "names": [row[at] for row in grid[1:] if row[at]]}
    if width == 2:
        pairs = [[row[0], row[1]] for row in grid if row[0]]
        return {"kind": "mapping", "pairs": pairs}
    raise RenameError("That file has several columns and none is called marker_name. "
                      "Save the column of names on its own, or a two-column file of old and new names.")


# -- deciding what each marker becomes ----------------------------------------


def _norm(name) -> str:
    return re.sub(r"[^0-9a-z]+", "", str(name).lower())


def _unique_norm(names: Iterable[str]) -> dict:
    """{normalized: index} for the names whose normalized form is unique."""
    seen: dict = {}
    for i, name in enumerate(names):
        seen.setdefault(_norm(name), []).append(i)
    return {key: at[0] for key, at in seen.items() if key and len(at) == 1}


def _finish(markers, chosen, how, extra_problems=()) -> dict:
    """The answer both planners give: one row per marker, the problems that
    stop the rename, and the mapping of what actually changes."""
    rows, problems = [], list(extra_problems)
    for marker in markers:
        new = chosen.get(marker)
        rows.append({"marker": marker, "new": new, "how": HOW.get(how.get(marker), "") if new else "",
                     "changed": bool(new) and new != marker})
    final = [row["new"] if row["new"] else row["marker"] for row in rows]
    counts: dict = {}
    for name in final:
        counts[name] = counts.get(name, 0) + 1
    clashes = sorted(name for name, count in counts.items() if count > 1)
    if clashes:
        problems.append("Two markers would have the same name: " + ", ".join(clashes[:5])
                        + (f" and {len(clashes) - 5} more" if len(clashes) > 5 else "") + ".")
    blank = [row["marker"] for row in rows if row["new"] is not None and not str(row["new"]).strip()]
    if blank:
        problems.append("A marker cannot be renamed to nothing: " + ", ".join(blank[:5]) + ".")
    mapping = {row["marker"]: row["new"] for row in rows if row["changed"]}
    return {"rows": rows, "mapping": mapping, "changed": len(mapping),
            "unmatched": [row["marker"] for row in rows if not row["new"]],
            "problems": problems, "ok": not problems}


def plan_from_channels(markers, before, after, *, all_markers=None, channel_index=None) -> dict:
    """What each table marker becomes when the image's channels go from
    `before` to `after` (same length, image order). See the module for the
    tiers. `channel_index` is `var["channelIndex"]`, one per marker."""
    markers = [str(m) for m in markers]
    before = [str(b) for b in before]
    after = [str(a) for a in after]
    if len(before) != len(after):
        raise ValueError("before and after must have one name per channel")
    n = len(after)
    chosen, how = {}, {}

    def take(marker, index, tier):
        if marker not in chosen and 0 <= index < n:
            chosen[marker] = after[index]
            how[marker] = tier

    if channel_index is not None:
        indices = list(channel_index)
        if len(indices) == len(markers):
            for marker, index in zip(markers, indices):
                try:
                    take(marker, int(index), "channel_index")
                except (TypeError, ValueError):
                    continue
    exact = {}
    for i, name in enumerate(before):
        exact.setdefault(name, i)
    for marker in markers:
        if marker in exact:
            take(marker, exact[marker], "name")
    panel = [str(m) for m in (all_markers or ())]
    if len(panel) == n:
        where = {}
        for i, name in enumerate(panel):
            where.setdefault(name, i)
        for marker in markers:
            if marker in where:
                take(marker, where[marker], "all_markers")
    similar = _unique_norm(before)
    for marker in markers:
        if _norm(marker) in similar:
            take(marker, similar[_norm(marker)], "similar")
    if len(markers) == n and not chosen:
        for i, marker in enumerate(markers):
            take(marker, i, "position")
    return _finish(markers, chosen, how)


def plan_from_input(markers, parsed, *, all_markers=None, aliases=None, orders=()) -> dict:
    """What each table marker becomes, from what the scientist gave (`parse`).

    A list goes by position over the markers; or over one of `orders` (the
    markers actually analysed, say, with DNA left out) when it has that many
    names; or over `all_markers` (the full panel). A mapping matches its old
    names to the markers exactly, then by `aliases` ({shown name: marker}, the
    names after text was stripped from them), then ignoring case and
    punctuation. Old names that match no marker are reported, not guessed.
    """
    markers = [str(m) for m in markers]
    kind = (parsed or {}).get("kind")
    chosen, how, problems = {}, {}, []
    if kind == "list":
        names = list(parsed.get("names") or [])
        panel = [str(m) for m in (all_markers or ())]
        order = next((list(map(str, o)) for o in [markers, *orders] if len(o) == len(names)), None)
        if order is not None:
            for marker, name in zip(order, names):
                if marker in markers:
                    chosen[marker], how[marker] = name, "list"
        elif panel and len(names) == len(panel):
            where = {}
            for i, name in enumerate(panel):
                where.setdefault(name, i)
            for marker in markers:
                if marker in where:
                    chosen[marker], how[marker] = names[where[marker]], "all_markers"
        else:
            counts = f"The list has {len(names)} names; the table has {len(markers)} markers"
            analysed = sorted({len(o) for o in orders if len(o) != len(markers)})
            if analysed:
                counts += f" ({' or '.join(map(str, analysed))} analysed)"
            if panel and len(panel) != len(markers):
                counts += f" and its full panel {len(panel)}"
            problems.append(counts + ". Paste one name per marker, in order, or a mapping of old to new names.")
    elif kind == "mapping":
        aliases = {str(k): str(v) for k, v in (aliases or {}).items()}
        similar = _unique_norm(markers)
        unknown = []
        for old, new in parsed.get("pairs") or []:
            old, new = str(old), str(new)
            marker = old if old in markers else aliases.get(old)
            if marker is None and _norm(old) in similar:
                marker = markers[similar[_norm(old)]]
            if marker is None:
                unknown.append(old)
                continue
            chosen[marker], how[marker] = new, "mapping"
        if unknown:
            problems.append("Not markers of this table, so left out: " + ", ".join(unknown[:6])
                            + (f" and {len(unknown) - 6} more" if len(unknown) > 6 else "") + ".")
    # Names nobody gave keep theirs; an unknown old name is said, not fatal.
    out = _finish(markers, chosen, how)
    out["notes"] = [p for p in problems if p.startswith("Not markers")]
    out["problems"] = [p for p in problems if not p.startswith("Not markers")] + out["problems"]
    out["ok"] = not out["problems"]
    return out


def check_mapping(markers, mapping) -> dict:
    """A mapping a client sends back, held against the table as it is now:
    every old name a marker, no two markers ending on one name. Raises
    `RenameError` when it would not apply cleanly."""
    markers = [str(m) for m in markers]
    mapping = {str(k): str(v).strip() for k, v in (mapping or {}).items()}
    missing = [old for old in mapping if old not in markers]
    if missing:
        raise RenameError("The table no longer has " + ", ".join(missing[:5])
                          + ". Open the names again to see what it has now.")
    plan = _finish(markers, mapping, {m: "mapping" for m in mapping})
    if plan["problems"]:
        raise RenameError(" ".join(plan["problems"]))
    return plan["mapping"]


# -- applying it ---------------------------------------------------------------


def _renamed(names, mapping):
    return [mapping.get(str(name), str(name)) for name in names]


def _rename_frame_index(frame, mapping):
    """A DataFrame keyed by marker (`uns["gates"]`, its versions), renamed."""
    import pandas as pd

    if not isinstance(frame, pd.DataFrame):
        return frame, False
    index = [str(i) for i in frame.index]
    if not any(i in mapping for i in index):
        return frame, False
    frame = frame.copy()
    frame.index = pd.Index(_renamed(index, mapping), name=frame.index.name)
    return frame, True


def _marker_keyed(frame, markers) -> bool:
    """Whether an `uns` table is one row per marker: named so (`var_names`, as
    gating and pp.rescale write it) or holding nothing but marker names."""
    import pandas as pd

    if not isinstance(frame, pd.DataFrame) or frame.shape[0] == 0:
        return False
    if frame.index.name == "var_names":
        return True
    return set(map(str, frame.index)) <= set(markers)


def rename_anndata(adata, mapping) -> dict:
    """Rename markers of an in-memory AnnData: `var`, `raw.var`,
    `uns["all_markers"]` and every marker-keyed `uns` table. Returns
    `{renamed: n, places: [...]}`."""
    mapping = {str(k): str(v) for k, v in (mapping or {}).items() if str(k) != str(v)}
    if not mapping:
        return {"renamed": 0, "places": []}
    markers = [str(v) for v in adata.var_names]
    check_mapping(markers, mapping)
    places = ["var"]
    adata.var_names = _renamed(markers, mapping)
    if adata.raw is not None and any(str(v) in mapping for v in adata.raw.var_names):
        raw = adata.raw.to_adata()
        raw.var_names = _renamed(raw.var_names, mapping)
        adata.raw = raw
        places.append("raw")
    if "all_markers" in adata.uns:
        panel = [str(m) for m in adata.uns["all_markers"]]
        if any(m in mapping for m in panel):
            adata.uns["all_markers"] = _renamed(panel, mapping)
            places.append("uns:all_markers")
    for key in list(adata.uns.keys()):
        value = adata.uns[key]
        if _marker_keyed(value, markers):
            frame, changed = _rename_frame_index(value, mapping)
            if changed:
                adata.uns[key] = frame
                places.append(f"uns:{key}")
    return {"renamed": len(mapping), "places": places}


def table_facts(path) -> dict:
    """`{markers, all_markers, channel_index}` of an .h5ad, read without its
    matrix. `all_markers` and `channel_index` are None when absent."""
    import h5py

    try:
        from anndata.io import read_elem
    except ImportError:  # pragma: no cover - older anndata
        from anndata._io.specs import read_elem

    with h5py.File(path, "r") as handle:
        var = read_elem(handle["var"])
        markers = [str(v) for v in var.index]
        index = list(var["channelIndex"]) if "channelIndex" in var.columns else None
        panel = None
        uns = handle.get("uns")
        if uns is not None and "all_markers" in uns:
            panel = [str(m) for m in read_elem(uns["all_markers"])]
    return {"markers": markers, "all_markers": panel, "channel_index": index}


def rename_h5ad(path, mapping) -> dict:
    """Rename markers in an .h5ad on disk, without reading its matrix: `var`,
    `raw/var`, `uns/all_markers` and every marker-keyed `uns` table, through
    anndata's own element codec (as gating writes its gates). The file is
    locked, and staged on the website, the way every write to a user's
    table is (`source_writes`). Returns `{renamed, places}`."""
    import h5py
    import numpy as np

    try:
        from anndata.io import read_elem, write_elem
    except ImportError:  # pragma: no cover - older anndata
        from anndata._io.specs import read_elem, write_elem
    from plexora.server.utils import source_writes

    mapping = {str(k): str(v) for k, v in (mapping or {}).items() if str(k) != str(v)}
    if not mapping:
        return {"renamed": 0, "places": []}
    if not str(path).endswith(".h5ad"):
        raise RenameError("Only an .h5ad table can be renamed here.")
    source_writes.check(path)
    places = []
    with source_writes.locked(path), source_writes.writable(path) as target, \
            h5py.File(target, "r+") as handle:
        var = read_elem(handle["var"])
        markers = [str(v) for v in var.index]
        check_mapping(markers, mapping)
        var.index = type(var.index)(_renamed(markers, mapping), name=var.index.name)
        write_elem(handle, "var", var)
        places.append("var")
        if "raw" in handle and "var" in handle["raw"]:
            raw_var = read_elem(handle["raw"]["var"])
            if any(str(v) in mapping for v in raw_var.index):
                raw_var.index = type(raw_var.index)(_renamed(raw_var.index, mapping),
                                                    name=raw_var.index.name)
                write_elem(handle["raw"], "var", raw_var)
                places.append("raw")
        uns = handle.get("uns")
        if uns is not None:
            if "all_markers" in uns:
                panel = [str(m) for m in read_elem(uns["all_markers"])]
                if any(m in mapping for m in panel):
                    write_elem(uns, "all_markers", np.array(_renamed(panel, mapping), dtype=object))
                    places.append("uns:all_markers")
            for key in list(uns.keys()):
                element = uns[key]
                if not isinstance(element, h5py.Group) or element.attrs.get("encoding-type") != "dataframe":
                    continue
                frame = read_elem(element)
                if not _marker_keyed(frame, markers):
                    continue
                frame, changed = _rename_frame_index(frame, mapping)
                if changed:
                    write_elem(uns, key, frame)
                    places.append(f"uns:{key}")
    return {"renamed": len(mapping), "places": places}


# -- a project's table ------------------------------------------------------------


def table_file(project):
    """`(path, None)` of a project's cell table when its markers can be renamed
    in place -- a local .h5ad -- else `(None, why)`, worded for the screen."""
    from pathlib import Path

    if project is None or not project.has_table or not project.dataset:
        return None, "This project has no cell table."
    src = str(project.dataset.src or "")
    if project.source_kind != "anndata" or not src.endswith(".h5ad"):
        kind = Path(src).suffix.lstrip(".").upper() or "this kind of"
        return None, (f"The cell table is a{'n' if kind[:1] in 'AEIOU' else ''} {kind} file; only an "
                      ".h5ad table can be renamed in place. Rename the markers in the file itself.")
    if project.resource("table") is not None or not Path(src).is_file():
        return None, "The cell table is not on this machine, so it cannot be renamed from here."
    return src, None


def projects_on(path) -> list:
    """Every project whose cell table is the file at `path`: one .h5ad is often
    shared by one viewer project per image."""
    import os

    from plexora.server.models.project import Project

    here = os.path.realpath(path)
    out = []
    for name in Project.load_all():
        project = Project.find(name)
        src = project.dataset.src if project and project.dataset else None
        if src and os.path.realpath(str(src)) == here:
            out.append(name)
    return out


def rename_table(path, mapping) -> dict:
    """Rename markers in the .h5ad at `path` (`rename_h5ad`) and bring every
    project reading it along: its recorded marker list, its plugins' state
    (gating's gates, `Plugin.markers_renamed_factory`) and its open tabs,
    which reload (`core`/`dataset.changed`, section `var`). The one path both
    the viewer's channel-names dialog and the notebook's Rename markers take.
    Returns `{renamed, places, renames, projects}`."""
    from plexora import api
    from plexora.api import features
    from plexora.server.models.project import Project

    done = rename_h5ad(path, mapping)
    renames = {str(k): str(v).strip() for k, v in (mapping or {}).items() if str(k) != str(v).strip()}
    projects = projects_on(path)
    for name in projects:
        def _follow(project):
            if not project.columns.markers:
                return project
            return project.with_columns([renames.get(m, m) for m in project.columns.markers],
                                        project.columns.metadata)

        Project.mutate(name, _follow)
        features.tell_markers_renamed(name, renames)
        api.notify_viewers(name, "core", "dataset.changed", {"sections": ["var"]})
    return {**done, "renames": renames, "projects": projects}
