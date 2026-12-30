"""A page to hand to somebody who has not seen the notebook: the assistant's own words with the notebook's plots and
tables in them, as a PDF.

    write(notebook_id, path, text, pages=None)     `text`: headings (#), paragraphs, lists (-), tables (| a | b |), **bold**,
                                                   *italic*, and on a line of its own ![caption](step id/plot id); two such
                                                   lines after each other stand side by side. `![caption](step id/table)`: the
                                                   step's table. `pages`: the most pages it may take; its figures give way first

"One page I can send to my PI, with two figures" was answered in the chat, which cannot be sent, with no figure in it.
"""

from __future__ import annotations

import io
import re

from plexora.plugins.scimap.server.adapter import RunError

_PLOT = re.compile(r"!\[(?P<caption>[^\]]*)\]\(\s*(?P<cell>c_\w+)(?:\s*[/:#]\s*(?P<view>[\w-]+))?\s*\)")
#: Pixels across of a full-width figure: 300 to the inch.
WIDE = 2100
#: Rows of a step's table on a page.
ROWS = 15
#: How far type and figures are taken down to fit the pages asked for.
SCALES = (1.0, 0.9, 0.8, 0.7, 0.6, 0.5)


def _refuse(message):
    raise RunError("invalid_input", message)


def _blocks(text) -> list:
    """`[(kind, value)]`: heading, words, list, table, plots."""
    out = []
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    at = 0
    while at < len(lines):
        line = lines[at].strip()
        at += 1
        if not line or re.fullmatch(r"[-*_]{3,}", line):
            continue
        heading = re.match(r"(#{1,4})\s+(.+)", line)
        if heading:
            out.append(("heading", (len(heading[1]), heading[2])))
        elif _PLOT.search(line):
            found = [m.groupdict() for m in _PLOT.finditer(line)]
            if out and out[-1][0] == "plots" and len(out[-1][1]) < 2 and not any(p["view"] == "table" for p in [*out[-1][1], *found]):
                out[-1][1].extend(found)
            else:
                out.append(("plots", found))
            rest = _PLOT.sub("", line).strip()
            if rest:
                out.append(("words", rest))
        elif line.startswith("|") and line.endswith("|"):
            rows = [line]
            while at < len(lines) and lines[at].strip().startswith("|"):
                rows.append(lines[at].strip())
                at += 1
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            out.append(("table", [r for r in cells if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]))
        elif re.match(r"([-*•]|\d+[.)])\s+", line):
            numbered, said = bool(re.match(r"\d", line)), re.sub(r"^([-*•]|\d+[.)])\s+", "", line)
            if out and out[-1][0] == "list" and out[-1][1][0] == numbered:
                out[-1][1][1].append(said)
            else:
                out.append(("list", (numbered, [said])))
        else:
            while at < len(lines) and lines[at].strip() and not re.match(r"\s*(#|\||!\[|[-*•]\s|\d+[.)]\s)", lines[at]):
                line += " " + lines[at].strip()
                at += 1
            out.append(("words", line))
    return out


def _styled(text) -> str:
    """Markdown's bold and italic as the marks reportlab reads; everything else is text."""
    said = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    said = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", said)
    return re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", said).replace("`", "")


def _drawn(notebook_id, plot) -> tuple:
    """`(the PNG, its width, its height)` of one plot, no larger than a page shows."""
    from PIL import Image

    from plexora.plugins.scimap.server import agentsteps, notebooks, store

    cells = {c["id"]: c for c in store.load(notebook_id)["cells"]}
    if plot["cell"] not in cells:
        _refuse(f"The notebook has no step {plot['cell']}.")
    offered = agentsteps.digest(notebook_id, plot["cell"], rows=1).get("plots") or []
    view = plot["view"] or next((p["view"] for p in sorted(offered, key=lambda p: not p.get("open"))), None)
    if view not in {p["view"] for p in offered}:
        _refuse(f"{agentsteps.step_name(cells[plot['cell']])} ({plot['cell']}) has no plot {view!r}. "
                f"It has: {', '.join(p['view'] for p in offered) or 'none'}.")
    data, _name = notebooks.figure_file(notebook_id, plot["cell"], view, "png", view=view,
                                        opts=agentsteps.settings_of(notebook_id, plot["cell"], view, None) or {})
    with Image.open(io.BytesIO(data)) as image:
        image = image.convert("RGB")
        if image.width > WIDE:
            image = image.resize((WIDE, round(image.height * WIDE / image.width)), Image.LANCZOS)
        out = io.BytesIO()
        image.save(out, "PNG")
        return out.getvalue(), image.width, image.height


def _rows_of(notebook_id, plot) -> list:
    from plexora.plugins.scimap.server import agentsteps, notebooks

    found = agentsteps.main_table(notebooks.summary(notebook_id, plot["cell"]), ROWS)
    if not found:
        _refuse(f"Step {plot['cell']} has no table.")
    # A count kept beside a missing one is a float: 6 patients, not 6.0.
    return [found["columns"], *[["" if v is None else str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
                                 for v in r] for r in found["rows"]]]


def _fonts(text) -> tuple:
    """`(regular, bold, italic)`: the PDF's own Helvetica, or a font that has the letters it lacks (Greek, ≥)."""
    try:
        str(text).encode("cp1252")
        return "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
    except UnicodeEncodeError:
        pass
    from pathlib import Path

    import matplotlib
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    folder = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    names = ("DejaVuSans", "DejaVuSans-Bold", "DejaVuSans-Oblique")
    for k, name in enumerate(names):
        pdfmetrics.registerFont(TTFont(name, str(folder / f"{name}.ttf")))
        addMapping("DejaVuSans", int(k == 1), int(k == 2), name)
    return names


def write(notebook_id, path, text, pages=None) -> dict:
    blocks = _blocks(text)
    if not blocks:
        _refuse("Give the page's `text`.")
    # Drawn once, whatever it takes to fit them.
    made = {id(p): (_rows_of if p["view"] == "table" else _drawn)(notebook_id, p) for kind, value in blocks if kind == "plots" for p in value}
    said = str(text) + "".join(str(m) for m in made.values() if isinstance(m, list))
    fonts, most = _fonts(said), int(pages or 0)
    for scale in SCALES if most else (1.0,):
        data, count = _built(blocks, made, fonts, scale)
        if not most or count <= most:
            break
    path.write_bytes(data)
    out = {"pages": count, "figures": sum(1 for m in made.values() if not isinstance(m, list))}
    if most and count > most:
        out["note"] = f"It takes {count} pages at the smallest size that reads: shorten the text or leave out a figure."
    return out


def _built(blocks, made, fonts, scale) -> tuple:
    """`(the PDF, how many pages)` with everything at `scale`."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    regular, bold, _italic = fonts
    ink, soft, line = colors.HexColor("#1d2939"), colors.HexColor("#6b7689"), colors.HexColor("#e4e7ec")
    type_ = max(scale, 0.8)    # type stops shrinking before figures do: below 8 points it is not read

    def style(name, size, **more):
        return ParagraphStyle(name, fontName=regular, fontSize=size * type_, leading=size * type_ * 1.35, textColor=ink, **more)

    words = style("words", 10, spaceAfter=6 * scale)
    item = style("item", 10, leftIndent=14, bulletIndent=3, spaceAfter=2.5 * scale)
    caption = ParagraphStyle("caption", parent=style("c", 8.5), textColor=soft, spaceBefore=2)
    small = style("small", 8.5)
    heads = {k: ParagraphStyle(f"h{k}", parent=words, fontName=bold, fontSize=s * type_, leading=s * type_ * 1.25,
                               spaceBefore=(0 if k == 1 else 8) * scale, spaceAfter=5 * scale, keepWithNext=1)
             for k, s in {1: 16, 2: 12, 3: 10.5, 4: 10}.items()}
    margin = 50 if scale > 0.8 else 40
    # A page's frame keeps 6 points to itself on every side.
    across, down = letter[0] - 2 * margin - 12, letter[1] - 2 * margin - 12

    def table(rows):
        n = max(len(r) for r in rows)
        rows = [[*r, *[""] * (n - len(r))] for r in rows]
        # No word is broken: a column is at least as wide as its longest word, and the type gives way when they do not all fit.
        size, gap = small.fontSize, 8
        plain = [[str(c).replace("*", "") for c in r] for r in rows]
        word = [max(stringWidth(w, bold, size) for r in plain for w in (r[k].split() or [""])) + gap for k in range(n)]
        whole = [max(stringWidth(r[k], bold, size) for r in plain) + gap for k in range(n)]
        by = min(1.0, max(across / sum(word), 0.6))
        spare, wanted = max(0.0, across - by * sum(word)), sum(w - m for w, m in zip(whole, word)) or 1.0
        widths = [by * m + (w - m) * min(1.0, spare / wanted) for w, m in zip(whole, word)]
        cell = ParagraphStyle("cell", parent=small, fontSize=size * by, leading=small.leading * by)
        body = Table([[Paragraph(f"<b>{_styled(c)}</b>" if k == 0 else _styled(c), cell) for c in r] for k, r in enumerate(rows)],
                     colWidths=widths, repeatRows=1, hAlign="LEFT")
        body.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.5, line), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2.5 * scale),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5 * scale)]))
        return body

    def figure(plot, width, height):
        data, w, h = made[id(plot)]
        by = min(width / w, height / h)
        return [Image(io.BytesIO(data), w * by, h * by, hAlign="LEFT"),
                *([Paragraph(_styled(plot["caption"]), caption)] if plot["caption"].strip() else [])]

    story = []
    for kind, value in blocks:
        if kind == "heading":
            story.append(Paragraph(_styled(value[1]), heads[min(value[0], 4)]))
        elif kind == "words":
            story.append(Paragraph(_styled(value), words))
        elif kind == "list":
            story += [Paragraph(_styled(v), item, bulletText=f"{k}." if value[0] else "•") for k, v in enumerate(value[1], 1)]
            story.append(Spacer(1, 4 * scale))
        elif kind == "table":
            story += [table(value), Spacer(1, 8 * scale)]
        else:
            for plot in [p for p in value if p["view"] == "table"]:
                story.append(KeepTogether([table(made[id(plot)]), *([Paragraph(_styled(plot["caption"]), caption)] if plot["caption"] else [])]))
            drawn = [p for p in value if p["view"] != "table"]
            for k in range(0, len(drawn), 2):
                pair = drawn[k:k + 2]
                wide = (across - 14 * (len(pair) - 1)) / len(pair)
                cells = [figure(p, wide * (scale if len(pair) == 1 else 1), down * 0.42 * scale) for p in pair]
                row = Table([cells], colWidths=[wide + (14 if n < len(pair) - 1 else 0) for n in range(len(pair))], hAlign="LEFT")
                row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                         ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2)]))
                story += [KeepTogether([row]), Spacer(1, 6 * scale)]
    out = io.BytesIO()
    title = next((v[1] for k, v in blocks if k == "heading"), "")
    page = SimpleDocTemplate(out, pagesize=letter, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=margin,
                             title=title)
    page.build(story)
    return out.getvalue(), page.page


__all__ = ["write"]
