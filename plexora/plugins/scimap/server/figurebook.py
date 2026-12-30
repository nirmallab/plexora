"""One figure of several plots, for a paper: laid out in rows with its letters and legend, kept in the Figure Builder where the
person can go on editing it, and saved as a PDF or PNG.

A person sends a step's plot to a figure from its menu. The assistant had no such way: asked for "a figure for the paper: tissue
map, composition and distances", it computed all three again in a script of its own (2026-12-30). `make` is what
`handson.save_file(what="figure")` runs.
"""

from __future__ import annotations

import io
import itertools
import math
import shutil
import tempfile
from pathlib import Path

from plexora.plugins.scimap.server.errors import RunError

#: Millimeters: the page's width (A4) and its longest height, its margin, the space between panels, the strip above a panel for its letter.
WIDTH, TALLEST, MARGIN, GAP, STRIP = 210.0, 297.0, 10.0, 4.0, 6.0
#: The height a row of panels is meant to have, and the most it is given.
ROW, MOST_ROW = 62.0, 100.0
MOST = 12
LEGEND_PT = 8.0


def _refuse(message):
    raise RunError("invalid_input", message)


def rows_of(shapes, width, height, own=None) -> list:
    """`[(x, y, w, h)]` in millimeters of pictures `shapes` wide for one high, in their order: rows filled to `width`, near `ROW`
    high, and all of them smaller where the page would not hold them. `own`: each picture's height printed at 300 dots an inch.
    Enlarged by more than a quarter it is soft, and its words are larger than its neighbors'."""
    most = [min(MOST_ROW, 1.25 * h) for h in own] if own else [MOST_ROW] * len(shapes)
    n, best = len(shapes), None
    for cuts in itertools.product((False, True), repeat=n - 1):
        rows, row = [], [0]
        for i, cut in enumerate(cuts, 1):
            if cut:
                rows.append(row)
                row = []
            row.append(i)
        rows.append(row)
        full = [(width - GAP * (len(r) - 1)) / sum(shapes[i] for i in r) for r in rows]
        high = [min(h, *(most[i] for i in r)) for h, r in zip(full, rows)]
        total = sum(high) + (STRIP + GAP) * len(rows) - GAP
        cost = sum(math.log(h / ROW) ** 2 + math.log(f / h) ** 2 for f, h in zip(full, high)) / len(rows) + 4 * max(0.0, total / height - 1)
        if best is None or cost < best[0]:
            best = (cost, rows, high, total)
    _cost, rows, high, total = best
    spare = (STRIP + GAP) * len(rows) - GAP
    scale = min(1.0, max(0.2, (height - spare) / max(1e-6, total - spare)))
    out, y = [None] * n, 0.0
    for row, h in zip(rows, high):
        x, h = 0.0, h * scale
        for i in row:
            out[i] = (x, y, shapes[i] * h, h + STRIP)
            x += shapes[i] * h + GAP
        y += h + STRIP + GAP
    return out


def _lines(text, width_mm) -> list:
    """The legend's lines, broken where Helvetica fills the width, as the Figure Builder keeps them."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    room, out = width_mm / 25.4 * 72 - 6, []
    for paragraph in str(text).strip().split("\n"):
        line, first = "", True
        for word in paragraph.split():
            if line and stringWidth(f"{line} {word}", "Helvetica", LEGEND_PT) > room:
                out.append({"hard": first, "runs": [{"text": line + " "}]})
                line, first = word, False
            else:
                line = f"{line} {word}".strip()
        out.append({"hard": first, "runs": [{"text": line}] if line else []})
    return out


def _picture(notebook_id, panel) -> tuple:
    """`(PNG bytes, what it is)` of one panel: a step's plot, or a picture in the notebook's Files folder."""
    from plexora.plugins.scimap.server import agentsteps, handson, notebooks, store

    if panel.get("file"):
        path = handson.file_of(notebook_id, panel["file"])
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
            _refuse(f"{path.name} is no picture: a panel is a step's plot, or a PNG, JPEG or TIFF file of the notebook.")
        return path.read_bytes(), path.name
    cell = next((c for c in store.load(notebook_id).get("cells") or [] if c["id"] == panel.get("cell_id")), None)
    if cell is None:
        _refuse("Which step is each panel from? Give its cell_id and `name`, the plot's id.")
    if not panel.get("name"):
        shown = [p["view"] for p in agentsteps.digest(notebook_id, cell["id"], rows=1).get("plots") or []]
        _refuse(f"Which plot of {agentsteps.step_name(cell)}? name is one of: {', '.join(shown)}.")
    opts = agentsteps.settings_of(notebook_id, cell["id"], panel["name"], panel.get("settings")) or {}
    entry = notebooks.view_for(notebook_id, cell["id"], panel["name"], opts)
    if entry.get("error") or entry.get("unavailable"):
        _refuse(entry.get("error") or entry["unavailable"])
    data, _file = notebooks.figure_file(notebook_id, cell["id"], panel["name"], "png", view=panel["name"], opts={**opts, "panel": True})
    return data, f"{agentsteps.step_name(cell)}, {entry.get('title') or panel['name']}"


def _on_white(data, strip) -> tuple:
    """The picture with a white strip above it for its letter, `strip` of its height: `(PNG bytes, width, height)`."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as held:
        picture = held.convert("RGBA")
    above = round(picture.height * strip)
    page = Image.new("RGB", (picture.width, picture.height + above), "white")
    page.paste(picture, (0, above), picture)
    out = io.BytesIO()
    page.save(out, "PNG")
    return out.getvalue(), page.width, page.height


def make(notebook_id, path, *, fmt, panels, title=None, legend=None) -> dict:
    """Write the figure to `path`, and keep it in the Figure Builder: `{figure, panels}`."""
    from PIL import Image

    from plexora.plugins.figure_builder.server import export, repository, schema
    from plexora.plugins.scimap.server import store

    if not panels:
        _refuse("Which plots? `panels` is a list, in order: each a step's cell_id and `name`, the plot's id.")
    if len(panels) > MOST:
        _refuse(f"At most {MOST} panels in one figure.")
    pictures = [_picture(notebook_id, p) for p in panels]
    shapes, own = [], []
    for data, _of in pictures:
        with Image.open(io.BytesIO(data)) as held:
            shapes.append(held.width / held.height)
            own.append(held.height / 300 * 25.4)
    wide = WIDTH - 2 * MARGIN
    lines = _lines(legend, wide) if str(legend or "").strip() else []
    below = len(lines) * LEGEND_PT * 1.25 / 72 * 25.4 + GAP if lines else 0.0
    boxes = rows_of(shapes, wide, TALLEST - 2 * MARGIN - below, own)
    used = max(y + h for _x, y, _w, h in boxes)

    title = str(title or store.load(notebook_id).get("title") or "Figure")[:120]
    figure = repository.create(title=title)
    try:
        page = next(iter(repository.load(figure)["pages"]))
        operations = [{"op": "update_page", "page_id": page["page_id"], "changes": {
            "preset": "custom", "size_mm": {"w": WIDTH, "h": round(used + below + 2 * MARGIN, 1)}}}]
        for i, ((data, of), (x, y, w, h)) in enumerate(zip(pictures, boxes)):
            data, across, down = _on_white(data, STRIP / (h - STRIP))
            asset = repository.import_asset(figure, f"{handled(of)}.png", data)
            source, frame = f"src_nb{i + 1}", {"x": 0, "y": 0, "w": across, "h": down}
            operations += [
                {"op": "add_source", "source": {"source_id": source, "kind": "imported_asset", "asset_id": asset["asset_id"], "display_name": of,
                                                "image": {"width": across, "height": down}, "pixel_size": None, "channels": [], "status": "ok"}},
                {"op": "add_panel", "panel": {
                    "panel_id": f"pnl_nb{i + 1}", "source_id": source, "scene": {"source_id": source, "viewport": frame}, "origin": "upload",
                    "placement": {"page_id": page["page_id"], "x_mm": MARGIN + x, "y_mm": MARGIN + y, "w_mm": w, "h_mm": h, "z": i},
                    "label": {"text": chr(65 + i), "auto": True, "visible": True, "color": "#000000", "size_pt": 11.0},
                    "scalebar": {"visible": False}, "colorbar": {"visible": False}, "render_revision": 1}}]
        if lines:
            operations.append({"op": "add_annotation", "annotation": {
                "annotation_id": "ann_nb1", "type": "text", "page_id": page["page_id"], "z": len(panels),
                "geometry": {"x_mm": MARGIN, "y_mm": MARGIN + used + GAP, "w_mm": wide, "h_mm": below - GAP},
                "text": str(legend).strip(), "rich": {"lines": lines}, "style": {"font_size_pt": LEGEND_PT, "line_height": 1.25, "color": "#000000"}}})
        repository.apply(figure, repository.load(figure)["revision"], operations)
        document = repository.load(figure)
        with tempfile.TemporaryDirectory() as folder:
            made = export.export(document, folder, {"format": fmt, "dpi": 300, "provenance": False})
            shutil.copyfile(made["download"], path)
            small = made["download"] if fmt == "png" else export.export(document, Path(folder) / "small", {"format": "png", "dpi": 72})["download"]
            with Image.open(small) as held:
                held = held.convert("RGB")
                held.thumbnail((480, 480))
                out = io.BytesIO()
                held.save(out, "WEBP")
            repository.put_thumbnail(figure, out.getvalue())
    except BaseException:
        repository.delete(figure)
        raise
    return {"figure": schema.validate_figure_id(figure) or figure, "title": title,
            "panels": [{"letter": chr(65 + i), "shows": of} for i, (_data, of) in enumerate(pictures)],
            "look": f"See it once, scimap_look_at_plot with file \"{figure}\": what is hard to read is changed by making it again, with fewer "
                    "panels or other settings. The person can go on editing it in the Figure Builder."
                    + ("" if lines else " It has no legend yet: make it once more with `text`, what each letter shows and how many patients.")}


def seen(notebook_id, name) -> dict:
    """A figure made here, by its id, or a picture of the notebook's Files folder, to look at."""
    from plexora.plugins.figure_builder.server import export, repository
    from plexora.plugins.scimap.server import handson

    if str(name).startswith("fig_") and repository.exists(name):
        with tempfile.TemporaryDirectory() as folder:
            made = export.export(repository.load(name), folder, {"format": "png", "dpi": 130})
            return {"file": name, "_images": [Path(made["download"]).read_bytes()]}
    path = handson.file_of(notebook_id, name)
    if path.suffix.lower() != ".png":
        _refuse(f"{path.name} is no picture. A figure is looked at by the id it was saved with (`figure`).")
    return {"file": path.name, "_images": [path.read_bytes()]}


def handled(text) -> str:
    """A name the Figure Builder takes for a file."""
    return "".join(c if c.isalnum() or c in " ,-_" else " " for c in str(text))[:80].strip() or "panel"
