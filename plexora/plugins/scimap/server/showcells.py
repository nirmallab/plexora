"""Examples of the cells of any group a notebook names (a cell type, a cluster, a neighborhood, a flag), on the tissue.

The viewer's own gallery (`render_cell_gallery`) picks cells by one marker or by their ids: the groups a notebook makes
are in its data, not in the viewer's. Here the cells are picked at random, the same number in each of a few images, so
what is seen is what the group is like and not its clearest cells. The picture is a file the chat shows, and the
assistant sees it too.
"""

from __future__ import annotations

import io
import re

from plexora.plugins.scimap.server.adapter import RunError

#: Cells in a picture, the most, and the images they come from when none is named.
CELLS, MOST, IMAGES = 24, 64, 3
#: Markers drawn beside the nuclear stain, and the cells of each side read to find those that tell the group apart.
MARKERS, READ = 2, 20_000
#: "brightest CD20": the cells that settle whether a dim stain worked, which no group of cells is.
_BRIGHTEST = re.compile(r"(?:the\s+)?(?:brightest|highest|strongest)\s+(?:in\s+)?(.+?)(?:\s+cells?)?", re.I)
#: Pixels between the images' blocks.
GAP = 12
#: The colors the gallery draws its channels in, in order (cell_gallery.py).
_COLORS = ("yellow", "gray", "cyan")


def _has_image(project) -> bool:
    """Whether a sample has an image to draw cells on: one made from a cell table alone has none."""
    from plexora import api

    try:
        return bool((api.project_info(project).get("image") or {}).get("channels"))
    except Exception:  # noqa: BLE001 -- unreadable: the gallery says why
        return True


def _refuse(message):
    raise RunError("invalid_input", message)


def _group(notebook_id, work, group, column) -> tuple:
    """`(column, value)`: the group as the data names it, looked for among the cell types first, then the clusters and
    every other grouping."""
    from plexora.plugins.scimap.server import agentsteps, naming

    held = agentsteps.labelled(notebook_id)
    for c in work.get("columns") or []:
        if c.get("kind") == "category" and c["name"] not in held and c["name"] != work.get("image_column"):
            held[c["name"]] = [str(v) for v in c.get("categories") or []]
    if column:
        found = naming.one_of(column, held)
        if not found:
            _refuse(f"The data has no grouping {column!r}. It has: {', '.join(list(held)[:20])}.")
        held = {found: held[found]}
    for name, values in held.items():
        value = naming.one_of(group, values)
        if value is not None:
            return name, value
    said = "; ".join(f"{name}: {', '.join(values[:12])}" for name, values in list(held.items())[:4])
    _refuse(f"No group is called {group!r}. " + (f"There are {said}." if said else "Name the cells first."))


def brightest(group, known) -> str | None:
    """The marker of "brightest CD20"."""
    from plexora.plugins.scimap.server import naming

    said = _BRIGHTEST.fullmatch(str(group).strip())
    return naming.one_of(said[1], known) if said else None


def can_show(document, work) -> bool:
    """Whether the data has an image to show its cells on: its cells linked to images that have channels."""
    from plexora.plugins.scimap.server import regions

    try:
        return bool(_id_column(work)) and any(e.get("project") and _has_image(e["project"])
                                               for e in regions.images_of(document, work))
    except Exception:  # noqa: BLE001 -- unreadable: offer nothing that would be refused
        return False


def _id_column(work) -> str | None:
    """The column that holds each cell's number in the image's segmentation."""
    from plexora.plugins.scimap.server import embedding

    return work.get("cell_column") or embedding._cell_id_column(work["path"])  # noqa: SLF001


def _ids(path, column) -> list:
    from plexora.plugins.scimap.server import results

    return [int(i) for i in results.obs_column(path, column)]


def _telling(work, inside, names) -> list:
    """The markers of `names` highest in the cells `inside` against the rest, each on its own spread."""
    import numpy as np

    from plexora.plugins.scimap.server import embedding

    rng = np.random.default_rng(0)
    rows = []
    for at in (np.flatnonzero(inside), np.flatnonzero(~inside)):
        rows.append(np.sort(rng.choice(at, READ, replace=False)) if len(at) > READ else at)
    if not len(rows[0]) or not len(rows[1]):
        return []
    scored = []
    for name in names:
        values = np.asarray(embedding.marker_values(work, name), dtype=float)
        one, rest = values[rows[0]], values[rows[1]]
        spread = float(np.nanstd(np.concatenate([one, rest])))
        if spread > 0:
            scored.append((float(np.nanmean(one) - np.nanmean(rest)) / spread, name))
    return [name for score, name in sorted(scored, reverse=True)[:MARKERS] if score > 0]


def _channels(project, markers) -> dict:
    """`{marker: channel}` of the project's image, and its nuclear stain under None."""
    from plexora import api
    from plexora.agent.presets import nuclear_channel
    from plexora.ai import vocabulary

    names = [str(c.get("fullname") or c.get("name") if isinstance(c, dict) else c)
             for c in (api.project_info(project).get("image") or {}).get("channels") or []]
    out = {m: vocabulary.match_name(m, names) for m in markers}
    return {**{m: c for m, c in out.items() if c}, None: nuclear_channel(names)}


def show(notebook_id, group, *, column=None, image=None, n=CELLS, markers=None, crop_um=None, filename=None) -> dict:
    """The picture as a file in the notebook's Files folder and as `_images`, with what was drawn."""
    import numpy as np
    from PIL import Image

    from plexora.agent import plots, registry
    from plexora.plugins.scimap.server import autogates, embedding, handson, naming, notebooks, regions, results, store, viewertools

    document = store.load(notebook_id)
    work = notebooks.work_of(document)
    path, known = work["path"], [str(m) for m in work.get("markers") or ()]
    top = brightest(group, known)
    if top:
        column, value, markers = None, f"Brightest {top}", markers or [top]
        level = np.nan_to_num(np.asarray(embedding.marker_values(work, top), dtype=float), nan=-np.inf)
        inside = np.isfinite(level)
    else:
        column, value = _group(notebook_id, work, group, column)
        inside = np.asarray(results.obs_column(path, column)).astype(str) == value
    where = np.asarray(results.obs_column(path, work.get("image_column") or "imageid")).astype(str)
    id_column = _id_column(work)
    projects = {e["name"]: e["project"] for e in regions.images_of(document, work) if e.get("project")}
    if not id_column or not projects:
        _refuse("The cells of this data are not linked to an image, so there is no tissue to show them on.")
    projects = {name: project for name, project in projects.items() if _has_image(project)}
    if not projects:
        _refuse("This data is a cell table with no images, so there is no tissue to show cells on. Read the numbers.")
    ids = _ids(path, id_column)
    held = {i: int((inside & (where == i)).sum()) for i in projects}
    if image:
        named = naming.one_of(image, projects)
        if not named:
            _refuse(f"This notebook has no image {image!r}. It has: {', '.join(list(projects)[:40])}.")
        held = {named: held[named]}
    held = {i: c for i, c in sorted(held.items(), key=lambda kv: -kv[1]) if c}
    if not held:
        _refuse(f"No cell is {value} {'in ' + str(image) if image else 'in an image'}.")
    # The image with the most, one from the middle and one with few: of those that can fill their part of the picture.
    each = max(1, min(int(n or CELLS), MOST) // min(IMAGES, len(held)))
    full = [i for i, c in held.items() if c >= each] or list(held)[:1]
    chosen = [full[k] for k in sorted({0, len(full) // 2, len(full) - 1})] if len(full) > IMAGES else full
    each = max(1, min(int(n or CELLS), MOST) // len(chosen))

    asked = [m for m in (naming.one_of(m, known) for m in markers or ()) if m]
    if markers and not asked:
        _refuse(f"The data has none of {', '.join(map(str, markers))}. It has: {', '.join(known[:60])}.")
    seen = _channels(projects[chosen[0]], known)
    drawn = asked[:MARKERS] or _telling(work, inside, [m for m in known if m in seen])
    render = viewertools.capabilities()["render_cell_gallery"]
    rng, parts, counted = np.random.default_rng(0), [], {}
    for name in chosen:
        at = np.flatnonzero(inside & (where == name))
        if len(at) > each:
            at = at[np.argsort(-level[at], kind="stable")[:each]] if top else rng.choice(at, each, replace=False)
        channels = _channels(projects[name], drawn)
        order = [channels.get(drawn[0]) if drawn else None, channels[None], channels.get(drawn[1]) if len(drawn) > 1 else None]
        outcome = registry.invoke(autogates._session(), render.name, {  # noqa: SLF001
            "project": projects[name], "cell_ids": [ids[i] for i in at], "n": len(at), "sort_by": "given",
            **({"channels": [c for c in order if c]} if any(order) else {}), **({"crop_um": crop_um} if crop_um else {})})
        if not outcome.get("ok"):
            raise RunError("invalid_input", (outcome.get("error") or {}).get("message") or "The cells could not be drawn.")
        found = (outcome.get("result") or {}).get("_images") or outcome.get("_images")
        data = found[0]["data"] if isinstance(found[0], dict) else found[0]
        parts.append((name, Image.open(io.BytesIO(data)).convert("RGB")))
        counted[name] = {"shown": len(at), "of": held[name]}
    # Side by side, one image a block.
    whole = Image.new("RGB", (sum(p.width for _n, p in parts) + GAP * (len(parts) - 1), max(p.height for _n, p in parts)), (18, 20, 24))
    left = 0
    for _name, part in parts:
        whole.paste(part, (left, 0))
        left += part.width + GAP
    used = [m for m in (drawn[0] if drawn else None, "nuclei", drawn[1] if len(drawn) > 1 else None) if m]
    if not seen[None]:
        used.remove("nuclei")
    colors = dict(zip(used, _COLORS))
    whole = plots.header(whole, f"{value}  |  " + ", ".join(f"{m} {c}" for m, c in colors.items()))
    held_bytes = io.BytesIO()
    whole.save(held_bytes, "PNG", optimize=True)
    saved = handson.keep(notebook_id, filename or f"{value} cells", "png", held_bytes.getvalue())
    return {**saved, "group": value, "column": column, "images": counted, "colors": colors,
            "picked": (f"The {each} cells of each image with the most {top}. A stain that worked is on the cells, where the marker "
                       "sits; haze, specks and glowing debris are not one." if top else "At random, never the clearest ones.")
            + " The cell itself is outlined in magenta.",
            "shown_to_person": True, "_images": [held_bytes.getvalue()]}
