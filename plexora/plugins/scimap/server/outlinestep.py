"""Outline regions: the places where chosen cells crowd together, each drawn as an outline that can be kept as an ROI.

Germinal centers by GL7, tumor nests by their cells, islets by insulin: any structure that a cell type, a column of
labels or a gated marker gives away. SCIMAP Pro finds and draws them (`sp.spatialRegions`); this module says which
cells are meant (a marker's own gates, image by image) and `keep` puts the outlines into Plexora's ROI store, through
the ROI sheet's own save. From there they are ROIs like any other: seen and edited in the viewer, undone, read by
every step that takes a region.

Keeping them again after a rerun replaces the ones this step made that nobody has touched. An ROI a person drew or
changed stays, and an outline over one of the same category is not drawn a second time.
"""

from __future__ import annotations

import json

from plexora.plugins.scimap.server import registry
from plexora.plugins.scimap.server.adapter import RunError

TOOL = "outline"
KEY = "sp.spatialRegions"
#: Thinner than this (1 is a disc) is a strip: a vessel, a fold, a layer. On the edge: this share of the outline.
THIN, EDGE = 0.45, 0.25
#: An outline this much covered by an ROI that is there is the same structure.
SAME = 0.5


# -- the call -----------------------------------------------------------------------------------


def gated(work, document, marker) -> dict:
    """`{threshold, layer, missing}`: the marker's own gate in each image, on the values as they are stored."""
    import math

    import pandas as pd

    from plexora.plugins.scimap.server import gatestep, results

    images = [str(i) for i in work.get("images") or ()]
    try:
        table = pd.DataFrame(results._uns_frame(work["path"], "gates"))  # noqa: SLF001
        row = table.loc[marker]
    except Exception:  # noqa: BLE001 -- no gates, or none of this marker
        return {"threshold": {}, "layer": None, "missing": images}
    try:
        how = results._uns_frame(work["path"], "gateSummary_params")  # noqa: SLF001
    except Exception:  # noqa: BLE001
        how = {}
    how = how if isinstance(how, dict) else {}
    log, layer = how.get("log"), how.get("layer")
    if log is None:
        log = gatestep.saved_scale(document, work)
        layer = "raw" if work.get("raw", True) else None
    layer = None if str(layer) in ("X", "None", "") else str(layer)
    own = _written_on(work, marker)
    found, read = {}, {}
    for image in images:
        value = row.get(image)
        if value is not None and not math.isnan(float(value)):
            undo, read[image] = own.get(image) or (math.expm1 if log else float, layer)
            found[image] = undo(float(value))
    return {"threshold": found, "layer": next(iter(read.values()), layer), "missing": [i for i in images if i not in found]}


def _written_on(work, marker) -> dict:
    """`{image: (the gate back to stored values, their matrix)}` where the file says what a gate was written on.

    Gates that came with the data were read as the matrix's own: 6.2 of log1p against intensities of 700, and every cell
    was PD-L1 positive (2026-12-30)."""
    import math

    from plexora.plugins.scimap.server import results

    try:
        rows = results._uns_frame(work["path"], "gates_provenance")  # noqa: SLF001
        rows = rows[(rows["marker"].astype(str) == str(marker))]
        kept = zip(rows["image_id"].astype(str), rows["space"].astype(str), rows["matrix"].astype(str))
    except Exception:  # noqa: BLE001 -- a file with none, or from before they were written
        return {}
    out = {}
    for image, space, matrix in kept:
        # "log1p", "raw", "arcsinh/150" are of the raw intensities; "log1p(X)", "arcsinh(X/150)" of the matrix they name.
        name = matrix.split(":", 1)[-1]
        layer = None if name in ("X", "", "nan") else name
        if "(" not in space and space.split("/")[0] in ("raw", "log1p", "arcsinh"):
            layer = "raw" if work.get("raw", True) else layer
        try:
            by = float(space.rstrip(")").rsplit("/", 1)[1]) if space.startswith("arcsinh") else 1.0
        except (IndexError, ValueError):
            continue
        if space.startswith("log1p"):
            out[image] = (math.expm1, layer)
        elif space.startswith("arcsinh"):
            out[image] = (lambda v, by=by: math.sinh(v) * by, layer)
        elif space not in ("", "nan", "None"):
            out[image] = (float, layer)
    return out


def gates_first(work, document, markers) -> None:
    """Say that the Gate step comes first (`tools.StepFirst`) when the viewer holds gates of `markers` this data has not
    read in yet: that step reads them as they are."""
    from plexora.plugins.scimap.server import gates, tools

    unread = [m for m in markers if not gated(work, document, m)["threshold"]]
    held = {m for each in (gates.thresholds(document, unread) if unread else {}).values() for m in each}
    if held:
        raise tools.StepFirst("gate", f"The gates of {', '.join(sorted(held))} are set in the image viewer. Read them in with the "
                              "Gate step first.", {"refresh": True})


def _number(p, name, what, low, high=None, whole=False):
    value = p.get(name)
    if value in (None, ""):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what} is a number.") from None
    if value < low or (high is not None and value > high):
        raise ValueError(f"{what} is {low:g} or more." if high is None else f"{what} is between {low:g} and {high:g}.")
    return int(round(value)) if whole else value


def plan(params, work, document, cell_id) -> dict:
    from plexora.plugins.scimap.server import tools, units

    p = params or {}
    roles = tools.column_roles(document, work)
    image = work.get("image_column") or "imageid"
    kwargs, inputs, left_out = {}, {}, []
    if (p.get("what") or "celltype") == "marker":
        marker = p.get("marker")
        marker = str(marker[0] if isinstance(marker, (list, tuple)) and marker else marker or "")
        if not marker:
            raise ValueError("Choose the marker first.")
        if marker not in {str(m) for m in work.get("markers") or ()}:
            raise ValueError(f"The data has no marker {marker!r}.")
        gates_first(work, document, [marker])
        found = gated(work, document, marker)
        if not found["threshold"]:
            raise ValueError(f"{marker} has no gates yet. Gate it first: they say which cells are positive.")
        left_out = found["missing"]
        kwargs.update(feature=marker, threshold=found["threshold"], layer=found["layer"])
        said = marker
    else:
        source = p.get("source") or tools.default_choice("labels", tools.columns_for("labels", roles, work), roles, document,
                                                         cell_id=cell_id)
        if not source:
            raise ValueError("Choose the column of cell labels first.")
        chosen = p.get("celltype")
        if not chosen:
            raise ValueError("Choose the cells the structure is made of.")
        chosen = tools._values_of(source, chosen, work, "a value")  # noqa: SLF001
        kwargs.update(feature=source, values=chosen)
        inputs["source"] = source
        said = " and ".join(chosen) if len(chosen) < 3 else f"{len(chosen)} cell types"
    share = _number(p, "share", "The share of cells", 1, 100)
    radius = _number(p, "reach", "The reach", 0.001)
    kwargs.update(radius=radius, share=None if share is None else share / 100,
                  minCells=_number(p, "min_cells", "The smallest region", 3, whole=True) or 50,
                  grow=_number(p, "grow", "Grow by", -100000) or 0, name=str(p.get("name") or "").strip()[:80] or said,
                  imageId=image)
    xy = {"xCoordinate": work.get("x_column") or "X_centroid", "yCoordinate": work.get("y_column") or "Y_centroid"}
    before = [c for c in (tools._micron_call(document, work, "function", image, xy),) if c]  # noqa: SLF001
    if before:
        xy = {"xCoordinate": units.X_UM, "yCoordinate": units.Y_UM}
    kwargs.update(xy)
    if left_out:
        kwargs["subset"] = [i for i in kwargs["threshold"]]
    ran = (((next((c for c in (document or {}).get("cells") or [] if c["id"] == cell_id), None) or {}).get("run")
            or {}).get("effective") or {})
    taken = {c["name"] for c in work.get("columns") or []} | {str(k) for k in work.get("uns") or []} \
        | tools.other_labels(document or {}, cell_id)
    label = str(p.get("label") or "").strip() or (ran.get("label") if ran.get("key") == KEY else None) \
        or tools._unique("outlines", taken)  # noqa: SLF001
    out = {"key": KEY, "kwargs": {**{k: v for k, v in kwargs.items() if v is not None}, "label": label}, "label": label,
           "inputs": inputs, "ungated": left_out}
    if "threshold" in kwargs:
        out["reads_sections"] = ["X", "uns:gates"]
    return {**out, "before": before} if before else out


# -- its result ---------------------------------------------------------------------------------

_COLUMNS = (("image", "Image", 0), ("region", "Region", 1), ("cells", "Cells", 1), ("share", "Chosen cells, %", 1),
            ("area", "Area", 1), ("roundness", "Roundness", 1), ("rim", "On the tissue's edge, %", 1))


def _table(eff, path):
    import pandas as pd

    from plexora.plugins.scimap.server import results

    return pd.DataFrame(results._uns_frame(path, eff["label"]))  # noqa: SLF001


def _look_at(row) -> str | None:
    """Why a region may not be the structure, in a word or two; None when nothing speaks against it."""
    if float(row["roundness"]) < THIN:
        return "a thin strip"
    if float(row["rim"]) > EDGE:
        return "at the tissue's edge"
    return None


def summarize(eff, path, work) -> dict:
    from plexora.plugins.scimap.server import units

    found = _table(eff, path)
    k = eff.get("kwargs") or {}
    images = [i for i in (str(i) for i in work.get("images") or ()) if i not in (eff.get("ungated") or ())]
    per = {i: 0 for i in images}
    for image in found["image"].astype(str) if len(found) else ():
        per[image] = per.get(image, 0) + 1
    some = sum(1 for v in per.values() if v)
    name = str(k.get("name") or "region")
    # A region found in pixels is told in µm where the size of one is known.
    size = None if k.get("xCoordinate") == units.X_UM else units.per_px(work)
    um = bool(size) or k.get("xCoordinate") == units.X_UM or work.get("coordinates") == "um"
    rows, doubt = [], 0
    for row in found.to_dict("records"):
        why = _look_at(row)
        doubt += bool(why)
        rows.append([str(row["image"]), int(row["region"]), int(row["cells"]), round(100 * float(row["share"])),
                     round(float(row["area"]) * (size or 1) ** 2), round(float(row["roundness"]), 2), round(100 * float(row["rim"])), why or ""])
    body = {"table": {"name": "Regions", "total": len(rows), "rows": rows, "columns": [
        *({"key": key, "label": label + ((", µm²" if um else ", px²") if key == "area" else ""), **({"num": True} if num else {})}
          for key, label, num in _COLUMNS), {"key": "look", "label": "Look at"}]},
        "regions_found": [{"image": r[0], "region": r[1], "look": r[7]} for r in rows],
        "contract": {"function": KEY, "tested": False, "p_read": False, "describes": True}, "notes": []}
    if not rows:
        body["headline"] = {"strong": f"No {name} region found", "rest": ". The cells are scattered, or the groups are smaller "
                                                                        "than the smallest region.", "plain": True}
        return body
    many = f"{len(rows):,} region{'s' if len(rows) != 1 else ''}"
    counts = sorted(per.values())
    spread = f", {counts[0]} to {counts[-1]} an image" if len(counts) > 1 and counts[0] != counts[-1] else ""
    body["headline"] = {"strong": f"{many} in {some} of {len(per)} image{'s' if len(per) != 1 else ''}",
                        "rest": f"{spread} ({name}). The largest holds {max(r[2] for r in rows):,} cells."}
    if doubt:
        body["notes"].append({"kind": "caveat", "text": f"{doubt} of them {'is' if doubt == 1 else 'are'} thin or at the edge of the "
                              "tissue (Look at, in the table): a vessel or a fold can take up a stain too. Look before keeping them."})
    if eff.get("ungated"):
        body["notes"].append({"kind": "caveat", "text": f"Left out, no gate for {k.get('feature')}: {', '.join(eff['ungated'][:6])}"
                              + ("." if len(eff["ungated"]) < 7 else f" and {len(eff['ungated']) - 6} more.")})
    return body


def chips(eff, work) -> list:
    from plexora.plugins.scimap.server import units

    k = eff.get("kwargs") or {}
    out = [f"{k.get('feature')} positive, by each image's gate" if "threshold" in k else
           f"{', '.join(map(str, (k.get('values') or [])[:3]))} in {k.get('feature')}"]
    per = None if k.get("xCoordinate") == units.X_UM else units.per_px(work)
    long = lambda v: f"{units.shown(v, per)} µm" if per else f"{v:g}"  # noqa: E731
    out += [f"Within {long(k['radius'])}"] if k.get("radius") else []
    out += [f"At least {100 * k['share']:.0f}% of cells"] if k.get("share") else []
    out.append(f"{k.get('minCells')} cells or more")
    return out + ([f"Grown by {long(k['grow'])}"] if k.get("grow") else [])


# -- as ROIs ------------------------------------------------------------------------------------


def _outlines(notebook_id, cell_id) -> tuple:
    """`(document, work, eff, [feature])` of a finished step, each outline in the working file's coordinates."""
    from plexora.plugins.scimap.server import lineage, notebooks, regions, results, store, units

    document = store.load(notebook_id)
    cell = next((c for c in document.get("cells") or [] if c["id"] == cell_id), None)
    if cell is None or cell.get("tool") != TOOL:
        raise RunError("invalid_input", "ROIs are kept from an Outline regions step: name its cell_id.")
    eff = (lineage.shown_run(cell) or {}).get("effective") or {}
    if not eff.get("label") or (cell.get("run") or {}).get("status") != "done":
        raise RunError("invalid_input", "Run Outline regions first.")
    work = notebooks.work_for(document, cell_id)
    held = json.loads(str(results._uns_frame(work["path"], f"{eff['label']}_outlines")))["features"]  # noqa: SLF001
    if (eff.get("kwargs") or {}).get("xCoordinate") == units.X_UM:
        per = units.scale(document, work).get("convert") or {}
        for f in held:
            size = float(per.get(str(f["properties"]["image_id"])) or 1.0)
            f["geometry"] = regions._affine([[1 / size, 0.0, 0.0], [0.0, 1 / size, 0.0]], f["geometry"])  # noqa: SLF001
    numbered: dict = {}
    for f in held:
        image = str(f["properties"]["image_id"])
        numbered[image] = numbered.get(image, 0) + 1
        f["image"], f["region"] = image, numbered[image]
    return document, work, eff, held


def _there(document, work, category) -> dict:
    """`{image: [{id, mine, changed, shape}]}`: the ROIs of `category` that are there, in the working file's coordinates."""
    from shapely.geometry import shape

    from plexora.plugins.roi.server import service
    from plexora.plugins.scimap.server import regions

    made = regions.frames(document, work)
    out = {}
    for image in regions.images_of(document, work):
        frame = made.get(image["name"]) or {}
        if "xy" not in frame:
            continue
        found = service.outlines(image["project"], budget=0)
        labels = {c["id"]: c["label"] for c in found["categories"]}
        out[image["name"]] = [{
            "id": f["id"], "step": str((f.get("origin") or {}).get("id") or "").partition(":")[0],
            "changed": bool(f.get("changed") or f.get("locked") or f.get("name") != _named(
                category, str((f.get("origin") or {}).get("id") or "").partition(":")[2])), "shape": shape(regions.from_pixels(frame, f["geometry"])).buffer(0)}
            for f in found["features"] if labels.get(f["category_id"], "").casefold() == category.casefold()]
    return out


def keep(notebook_id, cell_id, *, name=None, leave_out=(), by=None) -> dict:
    """The step's outlines as ROIs of one category, named `name`; `leave_out`: `[{image, region}]` that are not the
    structure. Returns `{view, regions_cell, kept: {image: n}, left_out, already, column}`."""
    from shapely.geometry import shape

    from plexora.plugins.scimap.server import regions, regionwrite

    document, work, eff, held = _outlines(notebook_id, cell_id)
    category = str(name or (eff.get("kwargs") or {}).get("name") or "Region").strip()[:80]
    out = set()
    for item in leave_out or ():
        one = (str(item.get("image")), int(item.get("region") or 0))
        if one not in {(f["image"], f["region"]) for f in held}:
            raise RunError("invalid_input", f"There is no region {one[1]} in {one[0]}.")
        out.add(one)
    kept_in = {i["name"] for i in regions.images_of(document, work)}
    frames, there = regions.frames(document, work), _there(document, work, category)
    create, delete, kept, already, unplaced = [], [], {}, 0, []
    for image, rois in there.items():
        delete += [{"image": image, "id": r["id"]} for r in rows_of(rois, cell_id)]
    for f in held:
        image = f["image"]
        if (image, f["region"]) in out:
            continue
        if image not in kept_in or "xy" not in (frames.get(image) or {}):
            unplaced.append(image)
            continue
        mine = shape(f["geometry"]).buffer(0)
        gone = {r["id"] for r in rows_of(there.get(image) or (), cell_id)}
        if any(mine.intersection(r["shape"]).area > SAME * min(mine.area, r["shape"].area)
               for r in there.get(image) or () if r["id"] not in gone):
            already += 1
            continue
        kept[image] = kept.get(image, 0) + 1
        create.append({"image": image, "category": category, "name": _named(category, f["region"]), "geometry": f["geometry"],
                       "from_step": f"{cell_id}:{f['region']}"})
    if not create and not delete:
        why = f"{', '.join(dict.fromkeys(unplaced))}: not linked to an image in Plexora, so no ROI can be drawn on it." if unplaced else \
            "Every outline is an ROI already." if already else "There is no outline to keep."
        raise RunError("invalid_input", why)
    saved = regionwrite.save(notebook_id, {"create": create, "delete": delete, "run": True, "by": by})
    saved["view"] = _mark(notebook_id, cell_id)
    cell = next((c for c in saved["view"]["notebook"]["cells"] if c["id"] == saved["cell"]), None) or {}
    return {**saved, "regions_cell": saved["cell"], "kept": kept, "left_out": len(out), "already": already,
            "not_linked": list(dict.fromkeys(unplaced)), "category": category,
            "column": ((cell.get("run") or {}).get("effective") or {}).get("label") or (cell.get("params") or {}).get("label")}


def drawn(notebook_id, cell_id, *, name=None, leave_out=(), by=None, on_step=None) -> dict:
    """`keep` for the assistant: waits until the cells carry the ROIs, and says what there is now."""
    from plexora.plugins.scimap.server import agentsteps, runner

    said = keep(notebook_id, cell_id, name=name, leave_out=leave_out, by=by)
    regions_cell, ran = said["regions_cell"], said.get("ran") or {}
    if on_step:
        on_step(regions_cell, "started")
    job = runner.wait(ran["job_id"], agentsteps.WAIT_SECONDS) if ran.get("job_id") else {}
    status = (job or {}).get("status") or ("failed" if ran.get("error") else "done")
    if on_step:
        on_step(regions_cell, status)
    out = {"cell_id": regions_cell, "status": status, "rois": said["kept"], "category": said["category"],
           "column": _column_of(notebook_id, regions_cell), "left_out": said["left_out"],
           "already_rois": said["already"], "not_linked_to_an_image": said["not_linked"],
           "error": ran.get("error") or (job or {}).get("error")}
    return {k: v for k, v in out.items() if v not in (None, 0, [], {}, "")}


def _mark(notebook_id, cell_id) -> dict:
    """The step remembers which of its runs was kept, so its button can say so. Returns the notebook as the page has it."""
    from plexora.plugins.scimap.server import lineage, notebooks, store

    def change(document):
        for c in document.get("cells") or []:
            if c["id"] == cell_id:
                c["kept_rois"] = (lineage.shown_run(c) or {}).get("run_id")

    store.mutate(notebook_id, change)
    return notebooks.view(notebook_id)


def _column_of(notebook_id, cell_id) -> str | None:
    from plexora.plugins.scimap.server import lineage, store

    cell = next((c for c in store.load(notebook_id).get("cells") or [] if c["id"] == cell_id), None)
    return ((lineage.shown_run(cell) or {}).get("effective") or {}).get("label") if cell else None


def _named(category, region) -> str:
    return f"{category} {region}"


def rows_of(rois, cell_id) -> list:
    """Those of `rois` this step made and nobody has changed since."""
    return [r for r in rois if r["step"] == cell_id and not r["changed"]]


# -- the card -----------------------------------------------------------------------------------


def _views() -> tuple:
    from plexora.plugins.scimap.server import views

    tissue = views.View(
        "tissue", "Tissue map", "Where the regions are", "map", "spatialScatterPlot",
        lambda c, o: views._scatter(c, o, c.label), lambda c, o: "Outlined regions in the tissue",  # noqa: SLF001
        controls=("image", "points"), quick=("image",), defaults={"points": 1.0}, kind="embedding",
        when=lambda c: bool(c.images))
    return (tissue, views._overlay(tissue, "The outlined cells on the image"),  # noqa: SLF001
            views.View("perimage", "By image", "The share of each image's cells inside a region", "columns", "barplot",
                       lambda c, o: dict(xAxis=c.image, yAxis=c.label, method=o.get("bars") or "percent",
                                         subsetXAxis=views._clean(o, "images"), color=views._custom_colors(c, c.label)),  # noqa: SLF001
                       lambda c, o: "Cells inside a region, by image", controls=("images", "bars"),
                       defaults={"bars": "percent"}, when=lambda c: bool(c.images)),
            views.TABLE)


def install() -> None:
    """Register the step, with a SCIMAP Pro that has the function. Called once, when the plugin's server side loads."""
    from plexora.plugins.scimap.server import install as engine
    from plexora.plugins.scimap.server.tools import _f

    if not engine.has_function(KEY):
        return
    registry.register(registry.Registration(
        id=TOOL, category="advanced", before="aggregates", run_label="Outline regions",
        card={"diagram": "outline", "group": "Spatial",
              "line": "Draws an outline around each structure, to keep as ROIs."},
        form={"name": "Outline regions", "icon": "outline", "call": None, "produces": "regions",
              "summary": "Outlines each place where chosen cells crowd together (a germinal center, a tumor nest, an islet), "
                         "to keep as an ROI.",
              "fields": [
                  _f("name", "Name", "text", None, placeholder="Germinal center", wide=True, optional=True,
                     help="What the structure is called."),
                  _f("what", "Found by", "segmented", "celltype", choices=[["celltype", "Cell types"], ["marker", "Marker"]],
                     help="A marker is read with its gates: each image's own.",
                     choice_help={"celltype": "Cell types: the cells with these labels.",
                                  "marker": "Marker: the cells positive for it, by each image's own gate."}),
                  _f("source", "Cell labels", "column", None, role="labels", show_if={"what": "celltype"}),
                  _f("celltype", "Cells", "categories", None, of="source", noun="cell types", show_if={"what": "celltype"},
                     need=1, need_text="Choose the cells the structure is made of", placeholder="Choose one or more"),
                  _f("marker", "Marker", "category", None, of="@markers", show_if={"what": "marker"},
                     need=1, need_text="Choose the marker", placeholder="Choose one"),
                  _f("min_cells", "Smallest region", "number", 50, min=3, max=100000, step=1, unit="cells",
                     help="Smaller groups are left out, and smaller holes are filled."),
                  _f("reach", "Reach", "number", None, min=1, max=5000, step=1, unit="px", optional=True, placeholder="Automatic",
                     group="advanced", help="How far around each cell is looked. Automatic takes in about 50 cells. Smaller follows "
                                            "small structures, larger joins what lies close together."),
                  _f("share", "Chosen cells", "number", None, min=1, max=100, step=5, unit="%", optional=True,
                     placeholder="Automatic", group="advanced",
                     help="How many of the cells there must be the chosen ones. Lower for loose structures, higher for dense "
                          "cores. Automatic is read from the data, one for all images."),
                  _f("grow", "Grow by", "number", 0, min=-5000, max=5000, step=1, unit="px", group="advanced", optional=True,
                     help="Moves every outline out by this much, or in when negative."),
                  _f("label", "Result name", "label", None)]},
        graph={"ask": "Where is each germinal center, tumor nest or islet, as an outline?",
               "calls": [KEY, "pp.micronCoordinates"], "needs": [], "uses": [{"role": "labels"}],
               "gives": [{"slot": "obs:{label}", "role": "regions"}],
               "waives": {"coords:X_centroid": "the positions are passed from the working record",
                          "coords:Y_centroid": "the positions are passed from the working record",
                          "obs:imageid": "the image column is passed from the working record",
                          "layer:raw": "the layer is passed by name"},
               "next": [{"tool": "composition", "ask": "Which cell types does each region hold?", "params": {"split_by": "@label"},
                         "why": "Cell composition split by the regions, with the cell types each holds more or less of."},
                        {"tool": "expression", "why": "What the cells inside express."}],
               "alternatives": [{"tool": "aggregates", "why": "Whether a cell type gathers more than by chance."},
                                {"tool": "hotspots", "why": "Where something is concentrated, a p-value per cell."}],
               "not_for": []},
        views=_views(), opens=("tissue",), plan=plan, summarize=summarize, chips=chips,
        reads=("images", "coords", "markers", "policy"),
        limits={"tests": "nothing: it describes. The share of cells inside is compared between groups like any other label."}))
