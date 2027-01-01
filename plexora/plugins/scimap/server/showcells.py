"""Examples of the cells of any group a notebook names (a cell type, a cluster, a neighborhood, a flag), on the tissue.

The viewer's own gallery (`render_cell_gallery`) picks cells by one marker or by their ids: the groups a notebook makes
are in its data, not in the viewer's. Here the cells are picked at random, the same number in each of a few images, so
what is seen is what the group is like and not its clearest cells. The picture is a file the chat shows, and the
assistant sees it too.

Each marker has a picture of its own. Two drawn over each other mix into a third color, and CD3 with a dim CD8 was read
as CD3 alone: half of a group of true CD8 T cells was called negative (2026-12-31). The measured values of the very cells
drawn go with the picture, held against the other cells of their image, so what a cell is never rests on its color.
"""

from __future__ import annotations

import io
import re

from plexora.plugins.scimap.server.adapter import RunError

#: Cells in a picture, the most (the gallery's own), and the images they come from when none is named.
CELLS, MOST, IMAGES = 24, 48, 3
#: How far above the middle of the other cells a value is out of their range, in their own spread (the median's, so a
#: bright artifact over some of them does not hide it).
OUT_OF_RANGE = 3.0
#: Markers drawn beside the nuclear stain, and the cells of each side read to find those that tell the group apart.
MARKERS, READ = 2, 20_000
#: "brightest CD20": the cells that settle whether a dim stain worked, which no group of cells is.
_BRIGHTEST = re.compile(r"(?:the\s+)?(?:brightest|highest|strongest)\s+(?:in\s+)?(.+?)(?:\s+cells?)?", re.I)
#: Pixels between the images' blocks.
GAP = 12
#: The marker asked about, the nuclei, and the other marker in its own picture.
_COLORS = ("yellow", "gray", "blue")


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


def _asked_first(value, drawn) -> list:
    """`drawn` with the marker the group is named by first: CD8 of "CD8 T cell" is the one in question."""
    words = [w.casefold() for w in re.findall(r"[A-Za-z0-9]+", str(value)) if len(w) > 2]

    def named(marker):
        m = re.sub(r"[^a-z0-9]", "", marker.casefold())
        return any(m == w or (m.startswith(w) and not m[len(w):len(w) + 1].isdigit()) for w in words)
    return sorted(drawn, key=lambda m: not named(m))


def _number(v) -> str:
    return "none" if v is None or v != v else f"{v:,.0f}" if abs(v) >= 100 else f"{v:.3g}"


def _held_against(values, shown, others) -> dict:
    """One marker in one image: the cells drawn against the image's cells outside the group."""
    import numpy as np

    mine, rest = values[shown], values[others]
    mine, rest = mine[np.isfinite(mine)], rest[np.isfinite(rest)]
    out = {"shown": f"{_number(mine.min())} to {_number(mine.max())}"} if len(mine) else {}
    if len(mine) and len(rest):
        middle = float(np.median(rest))
        top = middle + OUT_OF_RANGE * 1.4826 * float(np.median(np.abs(rest - middle)))
        out.update(others_median=_number(middle), others_usual_most=_number(top),
                   above_others=f"{int((mine > top).sum())} of {len(mine)}")
    return out


def _pictures(outcome) -> list:
    found = (outcome.get("result") or {}).get("_images") or outcome.get("_images") or []
    return [f["data"] if isinstance(f, dict) else f for f in found]


def _drawn(session, name, arguments, what) -> tuple:
    """`(picture, result)` of one of the viewer's own abilities."""
    from PIL import Image

    from plexora.agent import registry

    outcome = registry.invoke(session, name, arguments)
    found = _pictures(outcome) if outcome.get("ok") else []
    if not found:
        raise RunError("invalid_input", (outcome.get("error") or {}).get("message") or f"{what} could not be drawn.")
    return Image.open(io.BytesIO(found[0])).convert("RGB"), outcome.get("result") or {}


def _in_blue(picture):
    """The same picture with its yellow marker blue: red and blue changed places, which leaves gray as it is."""
    from PIL import Image

    r, g, b = picture.split()
    return Image.merge("RGB", (b, g, r))


def _region(session, project, channels, spots, ids) -> tuple:
    """The tissue the cells drawn sit in, in one picture: the part that holds them all with a margin, and the marker in
    question alone over the nuclei."""
    from plexora.agent.presets import NUCLEAR_COLOR, TARGET_COLOR
    from plexora.plugins.scimap.server import viewertools

    where = {}
    if spots:
        xs, ys = [x for x, _y in spots], [y for _x, y in spots]
        side = max(max(xs) - min(xs), max(ys) - min(ys), 100.0) * 1.2
        where = {"bounds": {"x": max(0.0, (min(xs) + max(xs) - side) / 2), "y": max(0.0, (min(ys) + max(ys) - side) / 2),
                            "width": side, "height": side}}
    picture, _result = _drawn(session, viewertools.capabilities()["render_region"].name, {
        "project": project, **where, "output": {"width": 1024, "height": 1024},
        **({"channels": [{"name": c, "color": color} for c, color in zip(channels, (TARGET_COLOR, NUCLEAR_COLOR)) if c]}
           if any(channels) else {}),
        "cells": {"highlight": {"kind": "ids", "cell_ids": ids}, "show_negative": False}}, "The region")
    return picture, where.get("bounds")


def show(notebook_id, group, *, column=None, image=None, n=CELLS, markers=None, crop_um=None, filename=None,
         region=False) -> dict:
    """The picture as a file in the notebook's Files folder and as `_images`, with what was drawn. `region`: the tissue
    the cells of each image sit in as well, a file of its own."""
    import numpy as np

    from plexora.agent import plots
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
    drawn = _asked_first(value, asked[:MARKERS] or _telling(work, inside, [m for m in known if m in seen]))
    measured = {m: np.asarray(embedding.marker_values(work, m), dtype=float) for m in drawn}
    render = viewertools.capabilities()["render_cell_gallery"]
    rng, parts, counted, cells, regions_drawn = np.random.default_rng(0), [], {}, [], []
    session = autogates._session()  # noqa: SLF001
    for name in chosen:
        at = np.flatnonzero(inside & (where == name))
        if len(at) > each:
            at = at[np.argsort(-level[at], kind="stable")[:each]] if top else rng.choice(at, each, replace=False)
        channels = _channels(projects[name], drawn)
        stack, tiles = [], {}
        for k, marker in enumerate(drawn or [None]):
            order = [c for c in (channels.get(marker) if marker else None, channels[None]) if c]
            picture, result = _drawn(session, render.name, {
                "project": projects[name], "cell_ids": [ids[i] for i in at], "n": len(at), "sort_by": "given",
                **({"channels": order} if order else {}), **({"crop_um": crop_um} if crop_um else {})}, "The cells")
            if marker and channels.get(marker):
                picture = _in_blue(picture) if k else picture
                picture = plots.header(picture, f"{marker} {_COLORS[2 if k else 0]}")
            tiles = tiles or {t.get("cell_id"): t for t in (result.get("manifest") or {}).get("tiles") or ()}
            stack.append(picture)
        parts.append((name, _joined(stack, down=True)))
        counted[name] = {"shown": len(at), "of": held[name], "measured": {
            m: _held_against(v, at, np.flatnonzero(~inside & (where == name))) for m, v in measured.items()}}
        spots = []
        for i in at:
            tile = tiles.get(ids[i]) or {}
            if tile.get("x") is not None:
                spots.append((float(tile["x"]), float(tile["y"])))
            cells.append(f"{name} #{ids[i]}: " + ", ".join(
                [f"{m} {_number(float(v[i]))}" for m, v in measured.items()]
                + ([f"at x {tile['x']:.0f}, y {tile['y']:.0f}"] if tile.get("x") is not None else [])))
        if region:
            picture, bounds = _region(session, projects[name], [channels.get(drawn[0]) if drawn else None, channels[None]],
                                      spots, [ids[i] for i in at])
            regions_drawn.append((name, picture, bounds))
    # Side by side, one image a block.
    whole = _joined([p for _n, p in parts])
    colors = dict(zip([drawn[0] if drawn else None, "nuclei" if seen[None] else None, drawn[1] if len(drawn) > 1 else None], _COLORS))
    colors.pop(None, None)
    whole = plots.header(whole, f"{value}  |  " + ", ".join(f"{m} {c}" for m, c in colors.items()))
    held_bytes = io.BytesIO()
    whole.save(held_bytes, "PNG", optimize=True)
    saved = handson.keep(notebook_id, filename or f"{value} cells", "png", held_bytes.getvalue())
    pictures = [held_bytes.getvalue()]
    for k, (name, picture, bounds) in enumerate(regions_drawn):
        part = io.BytesIO()
        plots.header(picture, f"{name}  |  " + ", ".join(f"{m} {c}" for m, c in list(colors.items())[:2])).save(part, "PNG", optimize=True)
        regions_drawn[k] = {"image": name, "pixels": bounds or "the whole image",
                            **handson.keep(notebook_id, f"{name} region", "png", part.getvalue())}
        pictures.append(part.getvalue())
    return {**saved, "group": value, "column": column, "images": counted, "colors": colors, "cells": cells,
            **({"regions": regions_drawn} if region else {}),
            "how_to_read": ("Say whether a cell carries a marker from `cells` and `measured`, never from the colors: a dim color in "
                            "a picture with something very bright in it is not a low value. `above_others`: the cells drawn that "
                            "are above the usual range of the image's cells outside the group. Each marker has its own rows."),
            "picked": (f"The {each} cells of each image with the most {top}. A stain that worked is on the cells, where the marker "
                       "sits; haze, specks and glowing debris are not one." if top else "At random, never the clearest ones.")
            + " The cell itself is outlined in magenta.",
            "shown_to_person": True, "_images": pictures}


def _joined(pictures, down=False):
    """Pictures in one, side by side or one under the other."""
    from PIL import Image

    wide, high = [p.width for p in pictures], [p.height for p in pictures]
    gaps = GAP * (len(pictures) - 1)
    out = Image.new("RGB", (max(wide), sum(high) + gaps) if down else (sum(wide) + gaps, max(high)), (18, 20, 24))
    at = 0
    for p in pictures:
        out.paste(p, (0, at) if down else (at, 0))
        at += (p.height if down else p.width) + GAP
    return out
