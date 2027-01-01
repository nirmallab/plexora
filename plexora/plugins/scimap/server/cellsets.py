"""Cells named in words where a call takes a column: by the signs of their markers ("PD-L1+", "IL1B+ CXCL8+") or by what
they are near ("within 25 µm of Tumor", "within 25 µm of the edge of tumor_nest"); and a number of each sample, for `between` ("share of Ki67+ in Tumor",
"distance from Treg to CD8 T cell").

    read(notebook_id, tool, given, by, on_step)     `(given, made)`: the call with each such phrase as the column that says it of
                                                    every cell, made first by a small Python step where it is not there yet
    of_each(notebook_id, phrases, by, on_step)      a table with one row a patient and such a number a column

"What fraction of the macrophages near the tumor are PD-L1 positive" took four scripts (2026-12-30): every analysis reads a
column, and nothing made one of a gate or a distance. With these two, composition, expression and the tests answer it as they
answer anything else, each image counted once.
"""

from __future__ import annotations

import itertools
import json
import re

from plexora.plugins.scimap.server.adapter import RunError

#: These read markers and cells in their own way.
_NOT_FOR = frozenset({"python", "custom_plot", "celltypes", "gate", "prepare", "quality"})
#: The arguments of SCIMAP Pro's functions that take a column of the cells.
_COLUMNS_OF_A_FUNCTION = frozenset({"variable", "phenotype", "groupBy", "groupby", "splitBy", "cluster", "label1", "label2"})
#: More markers than this in one phrase make more groups than anybody reads.
MOST = 3
_NEAR = re.compile(r"\s*(?:cells?\s+)?(?:within|closer than|less than|<)\s*(\d+(?:\.\d+)?)\s*(µm|μm|um|microns?|micrometers?|px|pixels?)"
                   r"\s*(?:of|from|to)\s+(?:(?:a|an|any|the)\s+)?(.+?)\s*", re.I)
#: The same inside a longer phrase, near or away: "T cell within 30 µm of Tumor, share of".
_NEAR_IN = re.compile(r"(?:(?:cells?\s+)?(?:that\s+are\s+)?)?((?:(?:not\s+)?within|closer than|less than|(?:farther|further|more)(?:\s+away)?\s+than|beyond|[<>])\s*\d+(?:\.\d+)?\s*(?:µm|μm|um|microns?|micrometers?|px|pixels?)"
                      r"\s*(?:of|from|to)\s+(?:(?:a|an|any|the)\s+)?.+?)(?=\s+(?:in|among|across|per|share|density|to|and)\b|$)", re.I)
_LENGTH = r"\d+(?:\.\d+)?\s*(?:µm|μm|um|microns?|micrometers?|px|pixels?)"
#: "Tumor farther than 40 µm from T cell", "Tumor within 40 µm of T cell", "Tumor with no T cell within 40 µm": some cells,
#: the ones of them, and a distance.
_PLACED = tuple((re.compile(p, re.I), near) for p, near in (
    (rf"\s*(?P<which>.*?)\s*\b(?:that\s+(?:is|are)\s+)?(?:(?:farther|further|more)(?:\s+away)?\s+than|beyond|over|not\s+within|>)\s*(?P<far>{_LENGTH})"
     r"\s*(?:away\s+)?(?:of|from|to)\s+(?P<to>.+?)\s*", False),
    (rf"\s*(?P<which>.*?)\s*\b(?:without|with\s+no)\s+(?:any\s+|an?\s+)?(?P<to>.+?)\s+(?:within|closer than)\s*(?P<far>{_LENGTH})\s*", False),
    (rf"\s*(?P<which>.+?)\s+(?:that\s+(?:is|are)\s+)?(?:within|closer\s+than|less\s+than|<)\s*(?P<far>{_LENGTH})\s*(?:of|from|to)\s+(?P<to>.+?)\s*", True),
    (rf"\s*(?P<which>.+?)\s+with\s+(?:an?\s+)?(?P<to>.+?)\s+(?:within|closer\s+than)\s*(?P<far>{_LENGTH})\s*", True)))
_YES, _NO = frozenset({"true", "yes", "1"}), frozenset({"false", "no", "0"})
#: What the regions of Outline regions, and ROIs, call a cell in none of them.
OUTSIDE = "Outside"
_SHARE = r"(?:share|fraction|percent(?:age)?|proportion|abundance|frequency|%)"
_PER = r"(?:\s+(?:across|per|in each|of each)\s+(?:patient|sample|image)s?)?"
_AMOUNTS = tuple(re.compile(p + _PER, re.I) for p in (
    rf"(?:the\s+)?{_SHARE}\s+(?:of\s+)?(?P<of>.+?)(?:\s+(?:in|among|within|of)\s+(?:all\s+)?(?P<within>.+?))?",
    rf"(?P<of>.+?)\s+{_SHARE}(?:\s+(?:in|among|within|of)\s+(?:all\s+)?(?P<within>.+?))?",
    r"(?:the\s+)?density\s+of\s+(?P<of>.+?)(?:\s+(?:in|inside)\s+(?P<within>.+?))?", r"(?P<of>.+?)\s+density", r"(?P<of>.+?)(?:\s+cells)?\s+per\s+mm(?:²|2|\^2)"))
#: "ratio of lymphocytes to macrophages", "CD8 T cell to Treg ratio", "CD8 T cell/Treg ratio".
_RATIO = tuple(re.compile(p + _PER, re.I) for p in (
    r"(?:the\s+)?ratio\s+(?:of|between)\s+(?P<of>.+?)\s+(?:to|and|over|vs\.?|versus)\s+(?P<over>.+?)",
    r"(?:the\s+)?(?P<of>.+?)(?:\s+(?:to|over|vs\.?|versus)\s+|\s*[:/]\s*)(?P<over>.+?)\s+ratio"))
#: "median distance from Treg to the nearest CD8 T cell", "Treg to CD8 T cell distance".
_AWAY = tuple(re.compile(p + _PER, re.I) for p in (
    r"(?:the\s+)?(?:(?:median|typical|mean|average)\s+)?distance\s+(?:of|from|between)\s+(?:an?\s+|the\s+)?(?P<of>.+?)\s+(?:to|and)\s+"
    r"(?:(?:an?|the|their|its)\s+)?(?:(?:nearest|closest)\s+)?(?P<to>.+?)",
    r"(?:the\s+)?(?:(?:median|typical|mean|average)\s+)?(?P<of>.+?)\s+to\s+(?:the\s+)?(?:(?:nearest|closest)\s+)?(?P<to>.+?)\s+distance"))
#: "mean PD-L1 in Macrophage", "average PD-L1 expression on macrophages", "PD-L1 intensity in Tumor at the edge of the nest".
_ON = r"(?:\s+(?:in|on|of|within|among|across)\s+(?:all\s+|the\s+)?(?P<within>.+?))?"
_LEVEL = r"(?:log\s+)?(?:expression|intensity|level|signal|staining|value)s?"
_MEAN = tuple(re.compile(p + _PER, re.I) for p in (
    rf"(?:the\s+)?(?P<how>mean|average|median)\s+(?:{_LEVEL}\s+of\s+|of\s+)?(?P<of>.+?)(?:\s+{_LEVEL})?{_ON}",
    rf"(?:the\s+)?(?P<of>.+?)\s+(?P<how>mean|average|median)?\s*{_LEVEL}{_ON}"))
#: More patients than this are a table to save, not a list to read.
_READ = 40
#: Fewer cells than this in an image say no typical distance.
_FEW = 5
#: "the edge of tumor_nest", "the tumor_nest border".
_NEARBY = "\u00abnear\u00bb"
_EDGE = re.compile(r"(?:the\s+)?(?:edge|border|boundary|margin|rim)s?\s+of\s+(?:the\s+)?(?P<of>.+)"
                   r"|(?:the\s+)?(?P<its>.+?)(?:'s)?\s+(?:edge|border|boundary|margin|rim)s?", re.I)
#: "inside large Tumor nest", "small Tumor nests"; "size of Tumor nest", "Tumor nest size".
_SIZE = "Size of "
_SIZED = re.compile(r"\b(?P<size>large|larger|big|bigger|small|smaller)\s+(?P<of>\S.*)", re.I)
_SIZE_OF = re.compile(r"(?:the\s+)?size\s+of\s+(?:the\s+|each\s+)?(?P<of>.+)|(?:the\s+)?(?P<its>.+?)\s+size", re.I)
_SIGN_WORDS = ((re.compile(r"\s*[- ]?\bpositive\b|\s+pos\b", re.I), "+"), (re.compile(r"\s*[- ]?\bnegative\b|\s+neg\b", re.I), "-"))


def signed(phrase, names) -> list:
    """`[(marker, "+" or "-")]` when the whole phrase is markers with their signs, else []."""
    from plexora.plugins.scimap.server import agentsteps, phenostep

    text = str(phrase)
    for pattern, sign in _SIGN_WORDS:
        text = pattern.sub(sign, text)
    text = re.sub(r"([+\u2212])(?=[^\s,;)+\-\u2212])", r"\1 ", text).replace("&", " and ")
    if not re.search(r"[+\-\u2212]", text) or re.search(r"\bor\b", text, re.I):
        return []
    out = []
    for name, sign, _maybe in phenostep._written(agentsteps._grouped(text.strip())):  # noqa: SLF001
        marker = name if name in names.panel else names.resolve(name)[0]
        if marker not in names.panel or sign not in ("+", "-", "\u2212"):
            return []
        out.append((marker, "+" if sign == "+" else "-"))
    out = sorted(set(out), key=lambda m: names.panel.index(m[0]))
    return out if len({m for m, _s in out}) == len(out) else []


def _placed(phrase) -> tuple | None:
    """`(the cells, "within 40 µm of T cell", whether they are)` of cells named with a distance; None for anything else. The
    cells are "" when it names none."""
    if not isinstance(phrase, str):
        return None
    for pattern, near in _PLACED:
        found = pattern.fullmatch(phrase)
        if found:
            which = re.sub(r"(?i)^(?:all\s+)?cells?$", "", found["which"].strip())
            return which, f"within {found['far']} of {found['to']}", near
    return None


def _placing(work, phrase) -> tuple | None:
    """`_placed`, or the same of cells in or around a region drawn before: "Treg deep in Tumor nest"."""
    from plexora.plugins.scimap.server import placewords

    # A region's own words first: "B cell inside Nest, within 5 µm of its edge" also reads as cells near "its edge".
    said = placewords.zone(phrase, lambda name: _region(work, name)[0])
    return (said["which"], placewords.words(said), True) if said else _placed(phrase)


def _only_apart(notebook_id, work, only):
    """`only` with "Tumor farther than 40 µm from T cell" as the two conditions it is: that type, and not near one
    (2026-12-30: four calls refused before one was found that worked)."""
    from plexora.plugins.scimap.server import agentsteps, naming

    if not isinstance(only, dict):
        return only
    image, kinds, out = work.get("image_column") or "imageid", agentsteps.labelled(notebook_id), {}
    columns = {str(c["name"]) for c in work.get("columns") or ()}
    for column, values in only.items():
        listed = values if isinstance(values, (list, tuple)) else None
        held = _placing(work, column) if column not in columns and str(values).lower() in ("true", "false", "['true']", "[true]") else None
        parts = [held] if held else [_placing(work, v) for v in listed] if listed and column in columns else []
        if not parts or not all(parts) or len({p[1:] for p in parts}) > 1:
            out[column] = values
            continue
        _which, place, near = parts[0]
        at = re.fullmatch(r"(.+?)\s+in\s+(\S.*)", place)
        if at and (name := naming.one_of(at[2], [str(i) for i in work.get("images") or ()])):
            place, out[image] = at[1], [name]
        which = [p[0] for p in parts if p[0]]
        if which and held:
            holds = next((c for c, vs in kinds.items() if naming.one_of(which[0], vs) or naming.broader(which[0], vs)), None)
            if not holds:
                out[column] = values
                continue
            out[holds] = which
        elif which:
            out[column] = which
        said_no = bool(held) and str(values).lower() == "false"
        out[place] = near != said_no
    return out


def says_cells(phrase, names) -> bool:
    """Whether a phrase names some cells of every image: by a distance, or by the signs of markers."""
    return isinstance(phrase, str) and bool(_NEAR.fullmatch(phrase) or signed(phrase, names) or (_placed(phrase) or ("x",))[0] == "")


def _gated(document, work, markers) -> None:
    """Refuse markers with no gate to be positive by."""
    from plexora.plugins.scimap.server import agentsteps, outlinestep, tools

    if len(markers) > MOST:
        agentsteps._refuse(f"At most {MOST} markers at once. More of them make a cell type: `celltypes` with rules.")  # noqa: SLF001
    if not tools._rna(work):  # noqa: SLF001
        open_ = [m for m in markers if not outlinestep.gated(work, document, m)["threshold"]]
        if open_:
            agentsteps._refuse(f"{' and '.join(open_)} {'has' if len(open_) == 1 else 'have'} no gate in this data yet: "  # noqa: SLF001
                               "scimap_gate with it first, then this call again.")


def _rule(work) -> str:
    from plexora.plugins.scimap.server import tools

    return "positive: holds a count of the gene" if tools._rna(work) else "positive: above the marker's gate in its image"  # noqa: SLF001


def _by_signs(document, work, signs) -> dict:
    markers = [m for m, _s in signs]
    _gated(document, work, markers)
    column = f"{' '.join(markers)} status"
    code = (f"label = None\nfor marker in {json.dumps(markers, ensure_ascii=False)}:\n"
            "    said = positive(marker).map({True: marker + '+', False: marker + '-'})\n"
            "    label = said if label is None else label + ' ' + said\n"
            f"adata.obs[{json.dumps(column, ensure_ascii=False)}] = label")
    alone = signs[0] if len(signs) == 1 else None
    return {"column": column, "yes": " ".join(m + s for m, s in signs), "code": code,
            "no": alone[0] + ("-" if alone[1] == "+" else "+") if alone else None,
            "title": f"{', '.join(markers)}: positive cells", "rule": _rule(work)}


def _apart(phrase, names) -> tuple:
    """`(signs, the rest)` of "PD-L1+ macrophages"; `([], phrase)` where it opens with no signed marker."""
    text = re.sub(r"\s+cells?$", "", str(phrase).strip(), flags=re.I)
    whole = signed(text, names)
    if whole:
        return whole, ""
    found = re.fullmatch(r"(.*(?:[+\-\u2212]|\bpositive|\bnegative))\s+(.+)", text, re.I)
    signs = signed(found[1], names) if found else []
    if signs:
        return signs, found[2]
    # The sign may stand behind the type or inside it: "CD8 T cell PD-1+", "CD8 PD-1+ T cell".
    words = text.split()
    marked = [w for w in words if w[-1] in "+-\u2212" and signed(w, names)]
    signs = signed(" ".join(marked), names) if marked else []
    return (signs, " ".join(w for w in words if w not in marked)) if signs else ([], str(phrase).strip())


def _region(work, said) -> tuple:
    """`(the column of the regions drawn before that `said` names, the ones in it when it does not mean all)`. By the
    column, by one region, or by the name a step gave its regions: "Tumor nest" for "Tumor nest 1" and "Tumor nest 2".
    A column in which nothing was drawn (every cell outside) has no region to name."""
    drawn = {str(c["name"]): [v for v in map(str, c.get("categories") or ()) if v != OUTSIDE] for c in work.get("columns") or ()
             if OUTSIDE in map(str, c.get("categories") or ())}
    plain = lambda v: re.sub(r"s$", "", str(v).strip().casefold())  # noqa: E731
    column = next((c for c, held in drawn.items() if held and c.casefold() == said.casefold()), None)
    if column:
        return column, []
    for column, held in reversed(drawn.items()):    # the last drawn first
        for named in ([v for v in held if plain(v) == plain(said)],
                      [v for v in held if plain(re.sub(r"[\s_#-]*\d+$", "", v)) == plain(said)]):
            if named:
                return column, named
    return None, []


#: "share of each cell type", "density of every cluster": every value of the labels at once.
_EVERY = re.compile(rf"(?:the\s+)?(?P<how>{_SHARE}|density|composition)(?:\s+(?:of|for|across|by))?\s+(?:each|every|all)"
                    rf"(?:\s+of)?(?:\s+the)?\s+(?P<of>.+?){_PER}", re.I)
#: What the values of a labels column are called when the column is not named.
_EVERY_OF = ("cell type", "celltype", "type", "cluster", "label", "phenotype", "population", "cell population")


def _every_type(notebook_id, tool, params) -> tuple:
    """`(params, read_as)`: a measure that names every cell type at once ("share of each cell type") is the composition
    across the labels, which Composition and Compare groups measure by themselves: their own setting, and what was read.
    A labels column named in it ("share of each leiden cluster") is the one read."""
    from plexora.plugins.scimap.server import agentsteps

    if tool not in ("composition", "compare"):
        return params, {}
    key = next((k for k in ("measure", "what") if isinstance(params.get(k), str) and _EVERY.fullmatch(params[k].strip())), None)
    if not key:
        return params, {}
    said = _EVERY.fullmatch(params[key].strip())
    of = re.sub(r"s$", "", re.sub(r"\s+", " ", said["of"].strip().casefold()))
    held = {c.casefold(): c for c in agentsteps.labelled(notebook_id)}
    column = next((c for name, c in held.items() if of in (name, re.sub(r"s$", "", name), f"{name} cluster", f"{name} type")), None)
    if not column and of not in _EVERY_OF:
        return params, {}
    dense = said["how"].casefold() == "density"
    out = {k: v for k, v in params.items() if k != key}
    if tool == "compare":
        out["what"] = "density" if dense else "composition"
    elif dense:
        out["measure"] = "density"
    if column:
        out["source"] = column
    labels = out.get("source")
    return out, {params[key]: ("cells per mm² of" if dense else "the share of") + " every "
                 + (f"value of {labels}" if labels else "cell type") + (", compared between the groups" if tool == "compare" else "")}


def _those(notebook_id, document, work, names, phrase, source) -> tuple:
    """`(what to call them, [a line of Python that is True for them])` of cells named in words: a cell type, several, the
    positive cells of a marker, both, or a region drawn before ("tumor_nest": every cell inside one)."""
    from plexora.plugins.scimap.server import agentsteps, naming

    kinds = agentsteps.labelled(notebook_id)
    if source and source not in kinds:    # a grouping a script made, named as the one to read
        kinds = {**{c["name"]: [str(v) for v in c.get("categories") or ()] for c in work.get("columns") or () if c["name"] == source}, **kinds}
    own = any(naming.one_of(phrase, held) for held in kinds.values())    # "CD4+ T cell" where the data calls a type that
    signs, said = ([], str(phrase).strip()) if own else _apart(phrase, names)
    region, parts = _region(work, said) if said else (None, [])
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    masks, values, column = [], [], None
    if parts:    # one region of several, or the name all of them were given
        masks.append(f"cells[{q(region)}].astype(str).isin({q(parts)}).to_numpy()")
        region = said
    elif region:
        masks.append(f"~cells[{q(region)}].astype(str).isin([{q(OUTSIDE)}, 'nan', 'None', '']).to_numpy()")
    elif said and not re.fullmatch(r"(?:all\s+)?cells?", said, re.I):
        asked = [v for v in re.split(r"\s*,\s*|\s+or\s+|\s+and\s+", said) if v]
        reader = naming.Reader(notebook_id)
        for held in sorted(kinds, key=lambda c: c != source):
            for words in ([said], asked):
                try:
                    read = reader.only({held: words}).get(held) or []
                except RunError:    # not a value of this column
                    continue
                if read and all(v in kinds[held] for v in read):
                    column, values = held, list(read)
                    break
            if values:
                break
        if not values:
            outlined = list(dict.fromkeys(re.sub(r"[\s_#-]*\d+$", "", str(v)) for c in work.get("columns") or () if OUTSIDE in map(str, c.get("categories") or ())
                                          for v in c["categories"] if str(v) != OUTSIDE))
            agentsteps._refuse(f"Nothing in this data is called \"{said}\". Name a cell type ({', '.join(next(iter(kinds.values()), [])[:12])})"  # noqa: SLF001
                               + (f", regions outlined before ({', '.join(outlined[:4])})" if outlined else "") + " or markers with signs (PD-L1+).")
        masks.append(f"cells[{q(column)}].astype(str).isin({q(values)}).to_numpy()")
    if signs:
        _gated(document, work, [m for m, _s in signs])
        masks += [f"(positive({q(m)}) == {s == '+'}).to_numpy()" for m, s in signs]
    covers = len(values) > 1 and not any(sep in f" {said} " for sep in (",", " or ", " and "))    # "T cell": CD8, CD4 and Treg
    what = " ".join([*(m + s for m, s in signs), region or (re.sub(r"(?<=[a-z])s$", "", said) if covers else " or ".join(values)) or "cells"])
    return what, masks or ["np.ones(len(cells), dtype=bool)"], bool(region)


def _by_distance(notebook_id, document, work, names, found, source) -> dict | None:
    from plexora.plugins.scimap.server import agentsteps, units, views

    number, unit = float(found[1]), found[2].lower()
    edge = _EDGE.fullmatch(found[3].strip())
    what, masks, region = _those(notebook_id, document, work, names, (edge["of"] or edge["its"]) if edge else found[3], source)
    if edge and not region:
        agentsteps._refuse(f"\"{what}\" is a kind of cell, and only a region has an edge. Outline it first (`outline`), then "  # noqa: SLF001
                           "\"within 25 µm of the edge of\" the name of its result.")
    microns, per = not unit.startswith("p"), 1.0 if views.unit_of(work) == "µm" else units.per_px(work)
    if microns and not per:
        agentsteps._refuse("The pixel size of this data is not known, so nothing can be measured in µm: set it with "  # noqa: SLF001
                           "scimap_edit_data, or give the distance in px.")
    if not microns and per:
        number *= per    # a script is given its cells in µm where the size is known
    far = f"{found[1].rstrip('0').rstrip('.') if '.' in found[1] else found[1]} {'µm' if microns else 'px'}"
    column_made = f"Within {far} of {what}".replace("/", " ")
    yes, no = f"Within {far} of {what}", f"Farther from {what}"
    said = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    if edge:
        column_made = f"Within {far} of the edge of {what}".replace("/", " ")
        groups = [f"{side} {what}, {way}" for side in ("Inside", "Outside") for way in ("at the edge", "farther in" if side == "Inside" else "farther out")]
        code = ("from scipy.spatial import cKDTree\n"
                f"inside = {' & '.join(masks)}\n"
                "xy, label = cells[['x', 'y']].to_numpy(float), np.full(len(cells), None, dtype=object)\n"
                f"names = {json.dumps(groups, ensure_ascii=False)}\n"
                "for rows in cells.groupby('image', observed=True).indices.values():\n"
                "    for these, others, (near, far) in ((rows[inside[rows]], rows[~inside[rows]], names[:2]),\n"
                "                                       (rows[~inside[rows]], rows[inside[rows]], names[2:])):\n"
                "        if len(these):    # an image all inside, or all outside, has no edge\n"
                "            away = cKDTree(xy[others]).query(xy[these], workers=-1)[0] if len(others) else np.full(len(these), np.inf)\n"
                f"            label[these] = np.where(away <= {number:g}, near, far)\n"
                f"adata.obs[{said(column_made)}] = label")
        return {"column": column_made, "yes": [groups[0], groups[2]], "no": None, "others": [groups[1], groups[3]], "code": code, "title": f"Cells within {far} of the edge of {what}",
                "rule": f"at the edge: within {far} of the nearest cell on its other side"}
    code = ("from scipy.spatial import cKDTree\n"
            f"there = {' & '.join(masks)}\n"
            "xy, label = cells[['x', 'y']].to_numpy(float), np.full(len(cells), None, dtype=object)\n"
            "for rows in cells.groupby('image', observed=True).indices.values():\n"
            "    to = rows[there[rows]]\n"
            "    if not len(to):\n"
            "        continue    # nothing to be near in this image\n"
            "    away = cKDTree(xy[to]).query(xy[rows], k=2, workers=-1)[0]\n"
            "    away = np.where(there[rows], away[:, 1], away[:, 0])    # a cell is not its own neighbor\n"
            f"    label[rows] = np.where(away <= {number:g}, {said(yes)}, {said(no)})\n"
            + (f"    label[to] = {said('Inside ' + what)}\n" if region else "")
            + f"adata.obs[{said(column_made)}] = label")
    return {"column": column_made, "yes": yes, "no": None if region else no, "code": code, "title": f"Cells within {far} of {what}",
            "rule": f"near: a center within {far} of the center of the nearest " + ("cell inside" if region else "other one")
                    + (f"; {_rule(work)}" if "positive(" in code else "")}


def _level(work, marker) -> str:
    """The lines of a script that read a marker's values as every step does, logged, into `level`."""
    from plexora.plugins.scimap.server import agentsteps, tools

    try:
        matrix, made = tools.matrix_for(work, takes_log=False)
    except ValueError as exc:
        agentsteps._refuse(str(exc))  # noqa: SLF001
    layer = json.dumps((made[0]["kwargs"] if made else matrix).get("layer") or None).replace("null", "None")
    return (f"name, layer = {json.dumps(marker, ensure_ascii=False)}, {layer}\n"
            "held = adata.raw[:, name].X if layer == 'raw' and layer not in adata.layers and adata.raw is not None else "
            "(adata.layers[layer] if layer in adata.layers else adata.X)[:, list(adata.var_names).index(name)]\n"
            "level = np.asarray(held.todense() if hasattr(held, 'todense') else held, dtype=float).ravel()\n"
            + ("level = np.log1p(level)\n" if made else ""))


def _amount(notebook_id, document, work, names, phrase, source, near=None, parts=None) -> dict | None:
    """A number of each sample named in words, for `between`: "share of Ki67+ in Tumor", "T cell density", "share of T cell
    within 30 µm of Tumor", "mean PD-L1 in Macrophage". `near(phrase)` makes the column of a distance. `parts`: a column that
    splits every image; the number is then of each of its parts in each sample."""
    from plexora.plugins.scimap.server import agentsteps, naming, placewords, tools, units, views

    said, by = str(phrase).strip(), None
    two = re.fullmatch(r"(?P<one>.+?)\s+(?:minus|−)\s+(?P<other>.+)", said, re.I)
    if two:
        # "PD-L1 near T cells minus away from them": a gap inside each patient, to be compared between patients.
        sides = [_amount(notebook_id, document, work, names, two[g], source, near, parts) for g in ("one", "other")]
        if not all(sides):
            if any(sides):
                lost = two["other"] if sides[0] else two["one"]
                agentsteps._refuse(f"\"{lost}\" is no number of each patient: write both sides whole, \"mean PD-L1 in Macrophage within 25 µm of T cell "  # noqa: SLF001
                                   "minus mean PD-L1 in Macrophage farther than 25 µm from T cell\".")
            return None
        q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
        one, other = (s["column"] for s in sides)
        column = f"{one} minus {other}"
        code = "".join(f"{s['code']}\n{at} = adata.obs[{q(s['column'])}].astype(float)\n" for s, at in zip(sides, ("first", "second")))
        had = {str(c["name"]) for c in work.get("columns") or ()}
        code += "".join(f"del adata.obs[{q(c)}]\n" for c in dict.fromkeys((one, other)) if c not in had)
        return {**sides[0], "column": column, "title": column[:80], "code": f"{code}adata.obs[{q(column)}] = first - second",
                "rule": sides[0]["rule"] + ": the first minus the second"}
    late = re.fullmatch(r"(?P<of>.+?\s+(?P<how>ratio|distance))\s+(?P<place>(?:inside|outside|in|within|deep|at|near|farther|further|more|beyond|not)\b.+)", said, re.I)
    if late:    # "T cell to Macrophage ratio inside Tumor nest"
        pair = next((m for m in (p.fullmatch(late["of"]) for p in (_RATIO if late["how"].lower() == "ratio" else _AWAY)) if m), None)
        if pair and not re.match(r"(?:the\s+)?(?:ratio|distance)\b", said, re.I):
            said = f"{late['how']} {'of' if late['how'].lower() == 'ratio' else 'from'} {pair['of']} to {pair['over' if 'over' in pair.re.groupindex else 'to']} {late['place']}"
    zone = lambda words: placewords.zone(words, lambda name: _region(work, name)[0]) if near else None  # noqa: E731
    head = re.fullmatch(rf"(?:the\s+)?(?P<how>{_SHARE}|density)\s+(?:of\s+)?(?P<of>.+?){_PER}", said, re.I)
    there_in = zone(head["of"]) if head else None
    if there_in and there_in["which"]:
        # "share of T cell at the edge of Tumor nest": of the cells there, the T cells. "… that lie at the edge": of the T
        # cells, the ones there.
        by, which = near(placewords.words(there_in)), there_in["which"]
        said = f"{head['how']} of " + (f"{_NEARBY} in {which}" if re.search(r"\b(?:that|which|lie|lies|lying|sit|sits|sitting|are|is)\b", head["of"], re.I)
                                      and head["how"].lower() != "density" else f"{which} in {_NEARBY}")
    where = _NEAR_IN.search(said) if near and not by else None
    if where:
        said = f"{said[:where.start()]} {_NEARBY} {said[where.end():]}".strip()
    ratio = next((m for m in (p.fullmatch(said) for p in _RATIO) if m), None)
    apart = None if ratio else next((m for m in (p.fullmatch(said) for p in _AWAY) if m), None)
    found = ratio or apart or next((m for m in (p.fullmatch(said) for p in _AMOUNTS) if m), None)
    mean = None if found else next(((m, which) for m in (p.fullmatch(said) for p in _MEAN) if m
                                    and (which := naming.marker(m["of"], [str(v) for v in work.get("markers") or ()]))), None)
    found = mean[0] if mean else found
    if not found:
        return None
    if where:
        by = near(where[1])
    dense = not apart and not mean and bool(re.search(r"densit|per\s+mm", said, re.I))
    of, within = (found[g].strip() if g in found.re.groupindex and found[g] else "" for g in ("of", "within"))
    over, place = (ratio["over"] if ratio else apart["to"]).strip() if ratio or apart else None, None
    if over and _NEARBY not in of and not zone(of):
        # "ratio of T cell to Macrophage within 25 µm of Tumor": the T cells there to the macrophages there. A distance: from
        # the ones there, to any.
        lying = zone(over) if _NEARBY not in over else None
        if _NEARBY in over and over.replace(_NEARBY, "").strip():
            over, place = over.replace(_NEARBY, "").strip(), _NEARBY
        elif lying and lying["which"]:
            over, place = lying["which"], placewords.words(lying)
    if by and mean:    # "mean PD-L1 in Macrophage within 30 µm of T cell"
        within = within if _NEARBY in within else f"{within} {_NEARBY}".strip()
        of = of.replace(_NEARBY, "").strip()
    elif by and not dense and not over and not within and of.replace(_NEARBY, "").strip():
        of, within = _NEARBY, of.replace(_NEARBY, "").strip()    # of the T cells, those near a tumor cell

    def among_values(found):
        return f"cells[{json.dumps(found['column'], ensure_ascii=False)}].astype(str).isin({json.dumps(_listed(found['yes']), ensure_ascii=False)}).to_numpy()"

    def those(words):
        lying = zone(words) if _NEARBY not in words else None
        if lying:
            held_in = near(placewords.words(lying))
            called, held = _those(notebook_id, document, work, names, lying["which"], source)[:2] if lying["which"] else ("", [])
            return (f"{called} {placewords.words(lying)}".strip(), [*held, among_values(held_in)])
        if _NEARBY not in words:
            return _those(notebook_id, document, work, names, words, source)[:2]
        rest = words.replace(_NEARBY, "").strip()
        called, held = _those(notebook_id, document, work, names, rest, source)[:2] if rest else ("", [])
        near_by = placewords.words(there_in) if there_in else str(_listed(by["yes"])[0])
        return (f"{called} {near_by[0].lower()}{near_by[1:]}".strip(),
                [*held, among_values(by)])

    what, masks = (mean[1], ["np.ones(len(cells), dtype=bool)"]) if mean else those(of)
    over, below = those(over) if over else (None, None)
    if place:
        there, held_there = those(place)
        masks = [*masks, *held_there]
        if ratio:
            below, over = [*below, *held_there], f"{over}, {there}"
        else:
            what = f"{what} {there}"
    among, base = those(within) if within else ("all cells", None)
    placed = re.match(r"(?:within|inside|outside|farther)\b", among)
    if dense and within and _NEARBY not in within and not _region(work, within)[0]:
        agentsteps._refuse("A density is of all the tissue, or of a region outlined before: leave out what it is in.")  # noqa: SLF001
    if dense and not (views.unit_of(work) == "µm" or units.per_px(work)):
        agentsteps._refuse(f"The pixel size of this data is not known, so there are no cells per mm²: \"share of {of}\" "  # noqa: SLF001
                           "needs none, or set the size with scimap_edit_data.")
    unit = tools.replicate_for(document, work, tools.column_roles(document, work))
    if unit not in {c["name"] for c in work.get("columns") or ()}:
        unit = work.get("image_column") or "imageid"
    each = "image" if unit == (work.get("image_column") or "imageid") else unit
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    known = views.unit_of(work) == "µm" or units.per_px(work)
    typical = "median" if mean and str(found["how"]).lower() == "median" else "mean"
    column = (f"{what}, {typical} in {among}" if mean else f"{what} to the nearest {over}, median {'µm' if known else 'px'}" if apart else f"{what} for each {over}" if ratio else f"{what} per mm²" + ((f", {among}" if placed else f" of {among}") if within else "") if dense else f"{what}, % of {'cells ' if placed else ''}{among}").replace("/", " ")
    split = f" + '::' + cells[{q(parts)}].astype(str)" if parts else ""
    if parts:
        column = f"{column}, by {parts}".replace("/", " ")
        if dense and base:
            agentsteps._refuse("A density in a region is not split by another column: name the two places as regions, \"density of T cell "  # noqa: SLF001
                               "inside Tumor nest\" and \"… outside Tumor nest\".")
    code = f"each, there = cells[{q(each)}].astype(str){split}, {' & '.join(masks)}\n"
    if mean:
        code += (_level(work, mean[1]) + (f"among = {' & '.join(base)}\n" if base else "among = there\n")
                 + f"value = pd.Series(level[among], index=cells.index[among]).groupby(each[among]).{typical}()\n")
    elif apart:
        code = ("from scipy.spatial import cKDTree\n" + code + f"other = {' & '.join(below)}\n"
                "xy, away = cells[['x', 'y']].to_numpy(float), np.full(len(cells), np.nan)\n"
                "for rows in cells.groupby('image', observed=True).indices.values():\n"
                "    these, to = rows[there[rows]], rows[other[rows]]\n"
                f"    if len(these) < {_FEW} or len(to) < 2:\n"
                "        continue\n"
                "    near = cKDTree(xy[to]).query(xy[these], k=2, workers=-1)[0]\n"
                "    away[these] = np.where(other[these], near[:, 1], near[:, 0])    # a cell is not its own neighbor\n"
                "value = pd.Series(away, index=cells.index).groupby(each).median()\n")
    elif ratio:
        code += (f"other = {' & '.join(below)}\n"
                 "value = pd.Series(there, index=cells.index).groupby(each).sum() / pd.Series(other, index=cells.index).groupby(each).sum().replace(0, np.nan)\n")
    elif dense and base:
        code += (f"inside = {' & '.join(base)}\n"
                 "square = pd.Series(list(zip(cells['image'].astype(str), cells['x'] // 50, cells['y'] // 50)), index=cells.index)\n"
                 "part = pd.Series(inside, index=cells.index).groupby(square).mean()    # of each 50 µm square that holds a cell, the part inside\n"
                 "area = 0.0025 * part.groupby(each.groupby(square).first()).sum()    # mm²\n"
                 "value = pd.Series(there & inside, index=cells.index).groupby(each).sum() / area.where(area > 0)\n")
    elif dense:
        code += ("bins = pd.DataFrame({'each': each, 'image': cells['image'].astype(str), 'x': cells['x'] // 50, 'y': cells['y'] // 50})\n"
                 "held = bins.groupby(['image', 'x', 'y', 'each']).size()\n"
                 "part = held / held.groupby(level=[0, 1, 2]).transform('sum')    # a square two of them share counts for each by its cells\n"
                 "area = part.groupby(level=3).sum() * 0.0025    # mm²: the 50 µm squares that hold a cell\n"
                 "value = pd.Series(there, index=cells.index).groupby(each).sum() / area\n")
    else:
        code += ((f"among = {' & '.join(base)}\n" if base else "among = np.ones(len(cells), dtype=bool)\n")
                 + "value = 100 * pd.Series(there[among], index=cells.index[among]).groupby(each[among]).mean()\n")
    code += f"adata.obs[{q(column)}] = each.map(value).astype(float)"
    return {"column": column, "yes": None, "no": None, "code": code, "title": column, "number": True, "parts": parts,
            "rule": f"one number for each {'image' if each == 'image' else unit}" + (f" and each part of it in {parts}" if parts else "")
                    + (f": the {typical} of its cells' logged values" if mean else "") + (f"; {_rule(work)}" if "positive(" in code else "")}


def _each(notebook_id, column, parts=None) -> dict | None:
    """`{patient or image: number}` of a column that has one for each (and for each part of it), where they are few enough
    to be read."""
    import pandas as pd

    from plexora.plugins.scimap.server import agentsteps, notebooks, results, tools

    document = agentsteps._document(notebook_id)  # noqa: SLF001
    work = notebooks.work_of(document, document.get("data_current"))
    columns = {str(c["name"]) for c in work.get("columns") or ()}
    image = work.get("image_column") or "imageid"
    unit = tools.replicate_for(document, work, tools.column_roles(document, work))
    if column not in columns:
        return None
    of = pd.Series(results.obs_column(work["path"], unit if unit in columns else image)).astype(str).to_numpy()
    if parts:    # {patient: {place: number}}
        there = pd.Series(results.obs_column(work["path"], parts)).astype(object).astype(str).to_numpy()
        table = pd.DataFrame({"of": of, "part": there, "value": results.obs_column(work["path"], column)}).dropna().groupby(["of", "part"])["value"].first()
        return {u: {p: float(f"{v:.3g}") for (_u, p), v in rows.items()} for u, rows in table.groupby(level=0)} \
            if 1 < table.index.get_level_values(0).nunique() <= _READ else None
    held = pd.Series(results.obs_column(work["path"], column)).groupby(of).first().dropna()
    return {str(k): float(f"{v:.3g}") for k, v in held.sort_values(ascending=False).items()} if 1 < len(held) <= _READ else None


def of_each(notebook_id, phrases, source=None, by=None, on_step=None) -> dict:
    """`{columns, rows, named}`: one row a patient (an image, where none is known), its details, and a column for each of
    `phrases`: a number in words, or a column that already has one for each."""
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import agentsteps, everyimage, notebooks, results, tools

    held, named = [], []
    # Of all the cells of a patient, also while new steps start on one cell type.
    _only, base, current = _all_around(notebook_id, agentsteps._document(notebook_id), "distance", None)  # noqa: SLF001
    try:
        if base != current:
            agentsteps._start_on(notebook_id, base)  # noqa: SLF001
        for phrase in phrases:
            given, made = read(notebook_id, "compare", {"params": {"what": "measure", "measure": str(phrase), **({"source": source} if source else {})}},
                               by=by, on_step=on_step)
            held.append(str(given["params"]["measure"]))
            named += made
    finally:
        if base != current:
            agentsteps._start_on(notebook_id, current)  # noqa: SLF001
    document = agentsteps._document(notebook_id)  # noqa: SLF001
    work = notebooks.work_of(document, base)
    columns = {str(c["name"]) for c in work.get("columns") or ()}
    unknown = [c for c in held if c not in columns]
    if unknown:
        agentsteps._refuse(f"\"{unknown[0]}\" is no number of each patient. In words: \"density of Treg\", \"share of Ki67+ in Tumor\", "  # noqa: SLF001
                           "\"ratio of CD8 T cell to Treg\", \"distance from CD8 T cell to Treg\", \"share of T cell within 30 µm of Tumor\", "
                           "\"mean PD-L1 in Macrophage\".")
    image = work.get("image_column") or "imageid"
    unit = tools.replicate_for(document, work, tools.column_roles(document, work))
    unit = unit if unit in columns else image
    of = pd.Series(results.obs_column(work["path"], unit)).astype(object).astype(str)
    kept, each = [], sorted(v for v in of.unique() if v not in ("nan", "None", ""))
    for column in held:
        by_unit = pd.Series(results.obs_column(work["path"], column)).astype(object).groupby(of.to_numpy())
        if int(by_unit.nunique().max() or 0) > 1:
            agentsteps._refuse(f"{column} differs between the cells of one {unit}: it is no number of each.")  # noqa: SLF001
        kept.append(by_unit.first())
    number = lambda v: None if v is None or v != v else float(f"{float(v):.5g}") if isinstance(v, (int, float, np.number)) else str(v)  # noqa: E731
    table = [[e, *(number(k.get(e)) for k in kept)] for e in each]
    columns, table = everyimage.with_details(notebook_id, ["Image" if unit == image else unit, *held], table)
    return {"columns": columns, "rows": table, "named": named}


def _set(notebook_id, document, work, names, phrase, source) -> dict | None:
    if not isinstance(phrase, str) or not phrase.strip():
        return None
    near = _NEAR.fullmatch(phrase)
    if near:
        return _by_distance(notebook_id, document, work, names, near, source)
    signs = signed(re.sub(r"\s+cells?$", "", phrase.strip(), flags=re.I), names)
    return _by_signs(document, work, signs) if signs else None


def _of_samples(document, name) -> bool:
    from plexora.plugins.scimap.server import tools

    return any(str(name).casefold() == str(c).casefold() for row in tools._sample_rows(document).values() for c in row or {})  # noqa: SLF001


#: Where cells sit among the others: a cell type taken out by itself has no others left. For each, the setting that says
#: which cells the answer is about, where it has one.
AMONG_OTHERS = {"distance": None, "interaction": None, "neighborhoods": None, "proximity": None, "aggregates": None,
                "hotspots": "celltype"}


def _groups_asked(document, question, image=None) -> str | None:
    """The one sample column whose groups a question names ("between responders and non-responders", "Crohn's more than
    colitis"): two of its groups, or the column itself. None when none is, or several are."""
    from plexora.plugins.scimap.server import designcheck, tools

    words = lambda text: {re.sub(r"s$", "", w) for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", str(text).casefold().replace("\u2019", "'").replace("'s", ""))  # noqa: E731
                          if len(w) > 2}
    asked, found = words(question or ""), []
    for column, held in designcheck._columns(tools._sample_rows(document)).items():  # noqa: SLF001
        groups = [words(g) for g in dict.fromkeys(held.values())]
        if column == image or not 1 < len(groups) < max(3, len(held)):
            continue
        # Words two of its groups share ("disease" of Crohn's disease and Behcet's disease) name neither.
        own = [g - set().union(*(o for o in groups if o is not g)) for g in groups]
        if sum(bool(g & asked) for g in own) > 1 or words(column) - {"group", "sample", "image"} and words(column) <= asked:
            found.append(column)
    return found[0] if len(found) == 1 else None


def _said(*given) -> list:
    """Every text in the settings of a call, and every column it keeps cells by."""
    out = []
    for value in given:
        if isinstance(value, dict):
            out += [*(str(k) for k in value), *_said(*value.values())]
        elif isinstance(value, (list, tuple)):
            out += _said(*value)
        elif isinstance(value, str):
            out.append(value)
    return out


def _brought(notebook_id, document, work, base, tool, given, by, on_step) -> tuple:
    """`(given, made)` with a column that only a subset holds (the clusters of the macrophages) read among all the cells:
    a column of its own in which every other cell keeps its type. "Which kind of macrophage sits closest to the tumor" took
    over twenty calls (2026-12-30): the kinds were on the macrophages alone, and the tumor was not there. A step that asks
    nothing of the other cells runs on the subset as before (`agentsteps._set_apart`)."""
    from plexora.plugins.scimap.server import agentsteps, asked, naming, notebooks, tools

    columns = {str(c["name"]) for c in work.get("columns") or ()}
    said = [s for s in dict.fromkeys(_said(given.get("params"), given.get("views"), list(given.get("only") or ()))) if s]
    lost = [s for s in said if s not in columns]
    kinds = agentsteps.labelled(notebook_id)
    for held in reversed(notebooks.data_list(document)[1:]):
        if held["id"] == base or (held.get("source") or notebooks.MAIN) != base or not lost:
            continue
        there = {str(c["name"]): c for c in notebooks.work_of(document, held["id"]).get("columns") or ()}
        name = next((s for s in lost if s in there and there[s].get("kind") == "category" and not s.startswith("quality_")), None)
        around = [s for s in said if s in columns and s not in there or _NEAR.fullmatch(s)]
        if not name or not (tool in AMONG_OTHERS or around):
            continue
        roles = tools.column_roles(document, work)
        label = tools.default_choice("labels", tools.columns_for("labels", roles, work), roles, document, tool=tool)
        label = naming.one_of(label, list(kinds)) if label else None
        if not label:
            return given, []
        where = held.get("where") if isinstance(held.get("where"), dict) else {}
        of = next((v[0] for c, v in where.items() if c in kinds and isinstance(v, list) and len(v) == 1), None) or str(held["name"])
        values = [str(v) for v in there[name].get("categories") or ()]
        named = {v: v if re.search(r"[A-Za-z]{2}", v) and v not in kinds[label] else f"{of} {v}" for v in values}
        column = f"{name} with {label}".replace("/", " ")
        q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
        made = []
        if column not in columns:
            code = (f"part = subsets[{q(str(held['name']))}][{q(name)}].astype(object).dropna().astype(str)\n"
                    f"names = {q(named)}\n"
                    f"label = cells[{q(label)}].astype(object).copy()\n"
                    "label.iloc[label.index.get_indexer(part.index)] = part.map(lambda v: names.get(v, v)).to_numpy()\n"
                    f"adata.obs[{q(column)}] = label")
            step = agentsteps.analyze(notebook_id, "python", {"title": f"{name} among all the cells"[:80], "code": code}, clean=False,
                                      by=_input(by), on_step=on_step)
            if step["status"] != "done":
                agentsteps._refuse(f"\"{name}\" is on {held['name']} alone, and could not be read among the other cells: "  # noqa: SLF001
                                   f"{step.get('error') or step['status']}.")
            made = [{"cell_id": step["cell_id"], "column": column, "rule": f"{name} of {held['name']}; every other cell keeps its {label}",
                     "result": step.get("result")}]
        swap = {**{v: n for v, n in named.items() if v != n}, name: column}
        only = {column if c == name else c: _renamed(v, swap) if c == name else v for c, v in (given.get("only") or {}).items()} \
            if isinstance(given.get("only"), dict) else given.get("only")
        if tool in AMONG_OTHERS and isinstance(only, dict):
            only = {c: v for c, v in only.items() if where.get(c) != v} or None    # told apart by the new column already
        # "Which of them sits closest to the tumor": their rows with the tumor first.
        to = asked.named_in(given.get("question") or "", [k for k in kinds[label] if k != of]) if tool in ("distance", "interaction") else []
        about = [[v, t] for t in to[:2] for v in named.values()][:24]
        return {**given, "only": only, **({"after": made[0]["cell_id"]} if made else {}), **({"about": about} if about and not given.get("about") else {}),
                **{k: (_reworded if k == "hypotheses" else _renamed)(given[k], swap) for k in ("params", "hypotheses", "views") if given.get(k)}}, made
    return given, []


#: What "large" and "small" mean here: a default nobody chose, so it is said with every call that used it.
_SIZE_RULE = "large: more cells than the middle region of its image; small: fewer; the middle or only one is medium"


def _by_size(notebook_id, work, given, by, on_step) -> tuple:
    """`(given, made)` with the regions of each image told apart by their size where a call speaks of the large or the small
    ones: "do big tumor nests hold fewer T cells" is a comparison of two places in every image. It took three scripts and
    gave a correlation over all nests of all patients (2026-12-30)."""
    from plexora.plugins.scimap.server import agentsteps

    columns, renamed, made = {str(c["name"]) for c in work.get("columns") or ()}, {}, []
    held = {k: given[k] for k in ("params", "only", "between", "hypotheses", "views") if given.get(k)}
    for phrase in _texts(held):
        found = _SIZED.search(phrase) or _SIZE_OF.fullmatch(phrase)
        name = found and next((f for g in ("of", "its") if g in found.re.groupindex and (f := found[g])), None)
        words = (name or "").split()
        # The longest name that is a region: "small Tumor nest than in" names "Tumor nest".
        region = next((" ".join(words[:n]) for n in range(len(words), 0, -1) if _region(work, " ".join(words[:n]))[0]), None)
        if not region or found.re is _SIZED and _region(work, f"{found['size']} {region}")[0] and not str(_region(work, f"{found['size']} {region}")[0]).startswith(_SIZE):
            continue
        column, parts = _region(work, region)
        if column.startswith(_SIZE):    # told apart before
            continue
        called = re.sub(r"(?<=[a-z])s$", "", parts[0] if parts else next(v for c in work["columns"] if c["name"] == column for v in map(str, c["categories"]) if v != OUTSIDE))
        called = re.sub(r"[\s_#-]*\d+$", "", called)
        made_name = f"{_SIZE}{called}".replace("/", " ")
        if found.re is _SIZED:
            size = "Large" if found["size"][0].lower() in "lb" else "Small"
            renamed[phrase] = f"{phrase[:found.start()]}{size} {called}{phrase[found.start('of') + len(region):]}"
        else:
            renamed[phrase] = made_name
        if made_name in columns:
            # Told apart before: the definition is said again, once, where the word was used and not the column's own name.
            if renamed[phrase] != phrase and not any(m["column"] == made_name for m in made):
                made.append({"column": made_name, "rule": _SIZE_RULE})
            continue
        number, values = f"{column}_region", parts or [v for c in work["columns"] if c["name"] == column for v in map(str, c["categories"]) if v != OUTSIDE]
        if number not in columns and len(values) < 2:
            agentsteps._refuse(f"{column} does not tell one {called} from another, so there are no large and small ones.")  # noqa: SLF001
        q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
        code = (f"there = cells[{q(column)}].astype(str).isin({q(values)}).to_numpy()\n"
                f"each = cells[{q(number if number in columns else column)}].astype(str)\n"
                "label = np.full(len(cells), 'Outside', dtype=object)\n"
                "for rows in cells.groupby('image', observed=True).indices.values():\n"
                "    inside = rows[there[rows]]\n"
                "    if not len(inside):\n"
                "        continue\n"
                "    size = each.iloc[inside].value_counts()\n"
                "    middle = size.median()\n"
                f"    label[inside] = each.iloc[inside].map(lambda one: {q('Large ' + called)} if size[one] > middle else {q('Small ' + called)} if size[one] < middle else {q('Medium ' + called)}).to_numpy()\n"
                f"adata.obs[{q(made_name)}] = label")
        step = agentsteps.analyze(notebook_id, "python", {"title": f"Large and small: {called}"[:80], "code": code}, clean=False,
                                  after=given.get("after"), by=_input(by), on_step=on_step)
        if step["status"] != "done":
            agentsteps._refuse(f"The {called} regions could not be told apart by size: {step.get('error') or step['status']}.")  # noqa: SLF001
        columns.add(made_name)
        made.append({"cell_id": step["cell_id"], "column": made_name, "result": step.get("result"), "rule": _SIZE_RULE})
    if not renamed:
        return given, []
    after = next((m["cell_id"] for m in reversed(made) if m.get("cell_id")), None)
    return {**given, **{k: _reworded(v, renamed) for k, v in held.items()}, **({"after": after} if after else {})}, made


#: What people call the patches the aggregates step finds.
_PATCH = re.compile(r"\b(?:inside|outside|in|of|large|larger|big|bigger|small|smaller|deep in|edge of)\s+(?:the\s+|each\s+)?(?:(?:large|larger|big|bigger|small|smaller)\s+)?"
                    r"(?P<kind>(?:(?!\b(?:inside|outside|in|of|minus)\b)[^,;])+?)\s+(?P<noun>nest|patch|patche|aggregate|cluster|clump|island)s?\b", re.I)


def _patches(notebook_id, work, given, by, on_step) -> list:
    """The patches of one cell type that the aggregates step found, as regions any analysis takes, where a call names them:
    "T cells inside large Tumor nests". It holds each patch as a number and its type apart, and a script of the assistant's own
    looked for the nests again (2026-12-30)."""
    from plexora.plugins.scimap.server import agentsteps, naming

    columns = {str(c["name"]): c for c in work.get("columns") or ()}
    found = next(((c, [str(v) for v in columns[c].get("categories") or ()]) for c in reversed(list(columns)) if f"{c}_patch" in columns), None)
    texts = _texts({k: given[k] for k in ("params", "only", "between", "hypotheses", "views") if given.get(k)})
    if not found:
        # Asked about nests nobody has looked for: said before a step is made, with the step that finds them.
        held = [str(v) for c in work.get("columns") or () for v in c.get("categories") or ()]
        for said in filter(None, map(_PATCH.search, texts)):
            whole = f"{said['kind']} {said['noun']}"
            kind = next((k for v in agentsteps.labelled(notebook_id).values() if (k := naming.one_of(said["kind"], v))), None)
            if kind and not _region(work, whole)[0] and not naming.one_of(whole, held):
                agentsteps._refuse(f"No step has found the {kind} {said['noun']}s of this data yet. An `aggregates` step finds the patches of every "  # noqa: SLF001
                                   f"cell type, an `outline` step draws the regions of {kind}. Run one, then ask this again in the same words.")
        return []
    column, kinds = found
    q, made = lambda v: json.dumps(v, ensure_ascii=False), []  # noqa: E731
    for phrase in texts:
        said = _PATCH.search(phrase)
        kind = said and naming.one_of(said["kind"], kinds)
        if not kind or _region(work, f"{said['kind']} {said['noun']}")[0]:
            continue
        name = f"{kind} {said['noun'].lower().removesuffix('e') if said['noun'].lower() == 'patche' else said['noun'].lower()}".replace("/", " ")
        if name in columns or any(m["column"] == name for m in made):
            continue
        code = (f"there = (cells[{q(column)}].astype(str) == {q(kind)}).to_numpy()\n"
                f"adata.obs[{q(name + '_region')}] = np.where(there, cells[{q(column + '_patch')}].astype(str), 'Outside')\n"
                f"adata.obs[{q(name)}] = np.where(there, {q(name)}, 'Outside')")
        step = agentsteps.analyze(notebook_id, "python", {"title": f"Cells in a {name}"[:80], "code": code}, clean=False,
                                  after=given.get("after"), by=_input(by), on_step=on_step)
        if step["status"] != "done":
            agentsteps._refuse(f"The {name} regions could not be read from the aggregates: {step.get('error') or step['status']}.")  # noqa: SLF001
        made.append({"cell_id": step["cell_id"], "column": name, "result": step.get("result"), "rule": f"the {kind} patches of the aggregates step, {column}"})
    return made


def _input(by) -> dict:
    """Who made a step the analysis asked for reads: a measure, a column of places, labels carried over. Supporting work,
    so nothing lists it as a finding (`role`), and a step of its own on the page, not one of the folded "Checks"
    (`input`): it checks nothing."""
    return {**(by or {}), "role": "check", "input": True}


def _texts(value) -> list:
    """Every text of a call's settings, a dictionary's names among them."""
    if isinstance(value, dict):
        return [t for k, v in value.items() if k not in ("text", "code", "title", "label", "name") for t in (str(k), *_texts(v))]
    if isinstance(value, (list, tuple)):
        return [t for v in value for t in _texts(v)]
    return [value] if isinstance(value, str) else []


def _reworded(value, named):
    if isinstance(value, dict):
        return {named.get(k, k): v if k in ("text", "code", "title", "label", "name") else _reworded(v, named) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_reworded(v, named) for v in value]
    return named.get(value, value) if isinstance(value, str) else value


def _elsewhere(notebook_id, document, base, said) -> bool:
    """Whether a call names cells that a subset does not hold: "within 25 µm of Tumor" on the macrophages alone."""
    from plexora.plugins.scimap.server import agentsteps, asked, notebooks

    held = {str(c["name"]): set(map(str, c.get("categories") or ())) for c in notebooks.work_of(document, base).get("columns") or ()}
    gone = [v for c, values in agentsteps.labelled(notebook_id).items() if c in held for v in values if v not in held[c]]
    return bool(gone) and any(asked.named_in(s, gone) for s in said if s not in held)


def _all_around(notebook_id, document, tool, only, given=None) -> tuple:
    """`(only, the data to run on, the data new steps start on)`. New steps started on a subset of one cell type: a spatial
    step asks about those cells, and runs on the data they were taken from, where their neighbors are."""
    from plexora.plugins.scimap.server import agentsteps, notebooks, subsetstep

    current = base = document.get("data_current") or notebooks.MAIN
    if base != notebooks.MAIN and isinstance(only, dict):
        # A column of cells set apart beside these (`agentsteps._set_apart`): cut from the data both came from.
        here = {str(c["name"]) for c in notebooks.work_of(document, base).get("columns") or ()}
        for cell in document["cells"]:
            there = subsetstep.data_id(cell["id"]) if cell["tool"] == "subset" and (cell.get("params") or {}).get("where") == only else None
            if there and there != base and (cell.get("data_id") or notebooks.MAIN) != base and notebooks.data_object(document, there) \
                    and agentsteps._mentioned(notebooks.work_of(document, there), (given or {}).get("params")) - here:  # noqa: SLF001
                return only, cell.get("data_id") or notebooks.MAIN, current
    if base != notebooks.MAIN and tool not in AMONG_OTHERS and not _elsewhere(notebook_id, document, base, _said(
            {k: v for k, v in (given or {}).items() if k in ("params", "between")}, only if isinstance(only, dict) else None)):
        return only, base, current
    kinds, taken = agentsteps.labelled(notebook_id), {}
    while base != notebooks.MAIN:
        held = notebooks.data_object(document, base) or {}
        where = held.get("where")
        cut = {c: v for c, v in where.items() if (c in kinds or _NEAR.fullmatch(c) or c.endswith(" status")) and isinstance(v, list)
               and not c.startswith("quality_")} if isinstance(where, dict) else {}
        if not cut or set(cut) != set(where):
            break
        taken, base = {**cut, **taken}, held.get("source") or notebooks.MAIN
    return ({**taken, **(only or {})} if taken else only), base, current


def _one_kind(notebook_id, tool, params, only) -> bool:
    """Whether a composition is asked for on one kind of cells: its share of those is 100% in every image. How many of
    them there are is a share of all the cells."""
    from plexora.plugins.scimap.server import agentsteps

    if tool != "composition" or not isinstance(only, dict) or params.get("split_by"):
        return False
    kinds = agentsteps.labelled(notebook_id)
    named = [c for c in only if c in kinds and not str(c).startswith("quality_")]
    return len(named) == 1 and isinstance(only[named[0]], (list, tuple)) and len(only[named[0]]) == 1 \
        and params.get("source") in (None, "", named[0])


#: How the groups of a distance are called.
_PLACES = ("Within ", "Farther ", "Inside ", "Outside ")


def _among_others(notebook_id, document, work, tool, params, only, source, made, split=None) -> tuple:
    """`(params, only, what to add as a column, the cells it is about)` of a spatial step asked for on some cells only.
    "Where are the PD-1+ T cells" is about those cells among all the others. Run on them alone it had no other cell to
    be near to: distances said "no pair differs from chance", hotspots "no hot cells" (2026-12-30). So the cells keep
    their neighbors, and the ones asked about get a name of their own. Images and regions still choose where."""
    from plexora.plugins.scimap.server import agentsteps, naming, tools

    kinds = {**agentsteps.labelled(notebook_id), **({split: ()} if split else {})}
    by_word = set(made) - {split}
    picks = {c: [str(x) for x in v] for c, v in only.items() if (c in kinds or c in by_word) and isinstance(v, (list, tuple))
             and not str(c).startswith("quality_")
             and not (tool == "composition" and c in by_word and str(v[0]).startswith(_PLACES))}    # a share is of the cells there
    rest = {c: v for c, v in only.items() if c not in picks}
    if not picks:
        return params, only, None, None
    roles = tools.column_roles(document, work)
    source = source or tools.default_choice("labels", tools.columns_for("labels", roles, work), roles, document, tool=tool)
    source = naming.one_of(source, list(kinds)) if source else next((c for c in picks if c in kinds), None)
    setting = AMONG_OTHERS.get(tool)
    if set(picks) == {source}:
        about = naming.Reader(notebook_id).only({source: picks[source]})[source]
        return ({**params, "source": source, **({setting: about} if setting and not params.get(setting) else {})}, rest or None, None, about)
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    # What a cell is called: its signs, its type as the finest column asked about names it, what it is near.
    named = [c for c in picks if c not in by_word]
    typed = next((c for c in named if c != source), source)
    front = " ".join(v for c, v in ((c, picks[c][0]) for c in picks if c in by_word) if not v.startswith(_PLACES))
    back = " ".join(v[0].lower() + v[1:] for c, v in ((c, picks[c][0]) for c in picks if c in by_word) if v.startswith(_PLACES))
    reader = naming.Reader(notebook_id)
    masks = [f"cells[{q(c)}].astype(str).isin({q(reader.only({c: v})[c] if c in named else v)}).to_numpy()" for c, v in picks.items()]
    column = " ".join(x for x in (source, "with" if front or not back else "", front, "" if front or back else ", ".join(picks[typed])[:40], back) if x).replace("/", " ")
    say = " + ".join(x for x in (q(front + " ") if front else "", f"cells[{q(typed)}].astype(str)", q(" " + back) if back else "") if x)
    code = (f"these = {' & '.join(masks)}\n"
            f"label = cells[{q(source)}].astype(object).copy()\n"
            + (f"rest = label.isin({q(reader.only({source: picks[source]})[source])}).to_numpy() & ~these\n"
               "label[rest] = 'Other ' + label[rest].astype(str)\n" if source in picks else "")
            + f"label[these] = ({say})[these]\nadata.obs[{q(column)}] = label")
    kept = reader.only({typed: picks[typed]})[typed] if typed in picks else []
    about = [" ".join(x for x in (front, v, back) if x) for v in kept]
    found = {"column": column, "yes": None, "no": None, "code": code, "title": f"Cell types: {', '.join(about) or front or back}"[:80],
             "rule": f"the cells asked about have a name of their own, the others keep theirs from {source}"}
    return {**params, "source": column, **({setting: about} if setting and about and not params.get(setting) else {})}, rest or None, found, about


def _types_by_signs(notebook_id, document, work, tool, names, source, said) -> tuple:
    """`(the column to make, {what was said: the name in it})` of cell types named with a marker's sign where a step compares
    them: "CD163+ macrophages" and "CD163- macrophages", in one grouping, each other type as it is (2026-12-30: a script)."""
    from plexora.plugins.scimap.server import agentsteps, naming, tools

    apart = {v: _apart(v, names) for v in said if isinstance(v, str)}
    apart = {v: a for v, a in apart.items() if a[0] and a[1]}
    if not apart:
        return None, {}
    kinds = agentsteps.labelled(notebook_id)
    roles = tools.column_roles(document, work)
    source = source or tools.default_choice("labels", tools.columns_for("labels", roles, work), roles, document, tool=tool)
    source = naming.one_of(source, list(kinds)) if source else None
    reader, by_type, called, parts = naming.Reader(notebook_id), {}, {}, {}
    for phrase, (signs, rest) in apart.items():
        if not source or naming.one_of(phrase, kinds[source]):
            continue    # the data's own name for them
        try:
            read = reader.only({source: [rest]})[source]
        except RunError:
            continue
        kind = read[0] if len(read) == 1 else re.sub(r"(?<=[a-z])s$", "", rest)    # "PD-1+ T cell": of CD8, CD4 and Treg
        parts[kind] = read
        by_type.setdefault(kind, set()).update(m for m, _s in signs)
        called[phrase] = (kind, dict(signs))
    if not called:
        return None, {}
    by_type = {k: sorted(ms, key=names.panel.index) for k, ms in by_type.items()}
    # Every sign of a type is in its name: "PD-1+ T cell" of a grouping by PD-1 and CD8 is not one group.
    named = {p: f"{' '.join(m + s[m] for m in by_type[k])} {k}" for p, (k, s) in called.items() if set(s) == set(by_type[k])}
    if len(named) != len(called):
        return None, {}
    _gated(document, work, sorted({m for ms in by_type.values() for m in ms}))
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    column = f"{source}, " + ", ".join(f"{k} by {' '.join(ms)}" for k, ms in by_type.items())
    code = (f"kinds = cells[{q(source)}].astype(object)\nlabel = kinds.copy()\nparts = {q(parts)}\n"
            f"for kind, markers in {json.dumps(by_type, ensure_ascii=False)}.items():\n"
            "    said = kind\n"
            "    for marker in reversed(markers):\n"
            "        said = positive(marker).map({True: marker + '+ ', False: marker + '- '}).astype(object) + said\n"
            "    these = kinds.isin(parts[kind]) & said.notna()\n"
            "    label[these] = said[these]\n"
            f"adata.obs[{q(column.replace('/', ' '))}] = label")
    return ({"column": column.replace("/", " "), "yes": None, "no": None, "code": code, "title": f"Cell types: {', '.join(f'{k} by ' + ' '.join(ms) for k, ms in by_type.items())}"[:80],
             "of": {source: {k: [" ".join(m + s for m, s in zip(ms, signs)) for signs in itertools.product("+-", repeat=len(ms))] for k, ms in by_type.items()}},
             "rule": _rule(work) + "; the other types as they were"}, named)


def _split_types(notebook_id, work, names, said) -> tuple:
    """`(the grouping, the types with their signs)` where the labels asked for are a type split by a marker: "Tumor by Ki67",
    "celltypes, Tumor split by Ki67", "Ki67+ Tumor and Ki67- Tumor"; `(said, [])` for anything else."""
    from plexora.plugins.scimap.server import agentsteps, naming

    kinds = agentsteps.labelled(notebook_id)
    text = " and ".join(map(str, said)) if isinstance(said, (list, tuple)) else said
    if not isinstance(text, str) or not text.strip() or text.casefold() in {str(c["name"]).casefold() for c in work.get("columns") or ()}:
        return said, []
    # The grouping it is a split of may be named before it or behind it.
    of = next((c for c in sorted(kinds, key=len, reverse=True) if re.search(rf"(?<!\w){re.escape(c)}(?!\w)", text, re.I)), None)
    if of:
        text = re.sub(rf"\s*(?:,|:|\b(?:split\s+)?(?:of|from|in|with)\b)?\s*(?<!\w){re.escape(of)}(?!\w)\s*(?:,|:|\b(?:with|where)\b)?\s*", " ", text, flags=re.I).strip()
    pieces = [p.strip() for p in re.split(r"\s*[/,;|]\s*|\s+(?:and|vs\.?|versus|against)\s+", re.sub(r"\s+split$", "", text)) if p.strip()]
    if pieces and all(all(_apart(p, names)) for p in pieces):
        return of, pieces
    by = re.fullmatch(r"(?P<type>.+?)\s+(?:(?:split|divided|told\s+apart|separated)\s+)?by\s+(?P<markers>.+?)(?:\s+(?:status|positivity|gate))?", text, re.I)
    if not by:
        return said, []
    markers = [m if m in names.panel else names.resolve(m)[0] for m in re.split(r"\s*,\s*|\s+and\s+", re.sub(r"[+\-\u2212/]+$", "", by["markers"]).strip())]
    if not markers or any(m not in names.panel for m in markers) or not any(naming.one_of(by["type"], list(held)) for c, held in kinds.items() if of in (None, c)):
        return said, []
    return of, [f"{' '.join(m + '+' for m in markers)} {by['type']}"]


def _in_or_out(work, phrase, column_of) -> dict | None:
    """The column, and the values in it, of "inside Tumor nest", "deep in Tumor nest", "outside it, within 40 µm of its edge"."""
    from plexora.plugins.scimap.server import placewords

    if not isinstance(phrase, str) or _NEAR.fullmatch(phrase):
        return None
    said = placewords.zone(phrase, lambda name: _region(work, name)[0])
    if not said:
        bare = {str(c["name"]).casefold(): str(c["name"]) for c in work.get("columns") or () if set(map(str, c.get("categories") or ())) == {OUTSIDE}}
        empty = bare and placewords.zone(phrase, lambda name: bare.get(str(name).casefold()))
        if empty and not empty["which"]:
            raise RunError("invalid_input", f"No {empty['region']} was drawn: every cell of \"{bare.get(str(empty['region']).casefold(), empty['region'])}\" is outside. "
                                            "Outline it again with a smaller `min_cells`, or name another region.")
    if not said or said["which"]:
        return None
    if said["edge"]:
        found = column_of(f"within {said['far']} of the edge of {said['region']}", whichever=True)
        (in_near, out_near), (in_far, out_far) = found["yes"], found["others"]
        near = said["edge"] == "near"
        yes = [z for z, side in ((in_near if near else in_far, "in"), (out_near if near else out_far, "out")) if said["side"] in (None, side)]
        return {**found, "yes": yes[0] if len(yes) == 1 else yes, "no": None, "others": [z for z in (in_near, in_far, out_near, out_far) if z not in yes]}
    column, parts = _region(work, said["region"])
    held = [str(v) for v in next(c.get("categories") or () for c in work["columns"] if c["name"] == column)]
    inside = parts or [v for v in held if v != OUTSIDE]
    rest = sorted((v for v in held if v not in inside), key=lambda v: (v == OUTSIDE, v.startswith("Medium ")) if column.startswith(_SIZE) else False)    # the small ones, against the large
    yes, no = (inside, rest) if said["side"] == "in" else (rest, inside)
    return {"column": column, "yes": yes[0] if len(yes) == 1 else yes, "no": no[0] if len(no) == 1 else None, "others": no}


def _types_by_place(notebook_id, document, work, tool, source, said, column_of) -> tuple:
    """`(the column to make, {what was said: the name in it})` of a cell type compared with itself in two places: "Treg at the edge
    of Tumor nest" and "Treg deep in Tumor nest", "Macrophage within 25 µm of Tumor" and the ones farther from it."""
    from plexora.plugins.scimap.server import agentsteps, naming, tools

    kinds = agentsteps.labelled(notebook_id)
    every = {v for held in kinds.values() for v in held}
    apart = {v: p for v in said if isinstance(v, str) and v not in every and (p := _placing(work, v)) and p[0]}
    roles = tools.column_roles(document, work)
    source = source or tools.default_choice("labels", tools.columns_for("labels", roles, work), roles, document, tool=tool)
    source = naming.one_of(source, list(kinds)) if source else None
    if not apart or not source:
        return None, {}
    reader, rows, named = naming.Reader(notebook_id), [], {}
    for phrase, (which, place, near) in apart.items():
        try:
            read = reader.only({source: [which]})[source]
        except RunError:
            continue
        found = column_of(place, whichever=True)
        there = _listed(found["yes"] if near else found["no"] or found.get("others")) if found else []
        if not there:
            continue
        kind = read[0] if len(read) == 1 else re.sub(r"(?<=[a-z])s$", "", which)
        named[phrase] = f"{kind} {there[0][0].lower()}{there[0][1:]}" if len(there) == 1 else f"{kind} {place if near else 'not ' + place}"
        rows.append([read, found["column"], there, named[phrase], kind])
    if not named:
        return None, {}
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    column = f"{source}, {' and '.join(dict.fromkeys(named.values()))}"[:140].replace("/", " ")
    code = (f"kinds = cells[{q(source)}].astype(str)\nlabel = cells[{q(source)}].astype(object).copy()\n"
            f"for types, column, there, name, kind in {q(rows)}:\n"
            "    these = kinds.isin(types) & cells[column].astype(str).isin(there)\n"
            "    label[these] = name\n"
            "    label[kinds.isin(types) & label.isin(types)] = 'Other ' + kind    # of that type, in none of the places named\n"
            f"adata.obs[{q(column)}] = label")
    return ({"column": column, "yes": None, "no": None, "code": code, "title": f"Cell types: {' and '.join(dict.fromkeys(named.values()))}"[:80],
             "of": {source: {}}, "rule": "one type told apart by where it is; the others as they were"}, named)


def _types_together(notebook_id, document, work, tool, source, said) -> tuple:
    """`(the column to make, {what was said: the name in it})` of cell types named by what they have in common: "T cell",
    in a grouping by CD8 T cell, CD4 T cell and Treg, is one type of a grouping that says T cell for the three."""
    from plexora.plugins.scimap.server import agentsteps, naming, tools

    kinds, reader = agentsteps.labelled(notebook_id), naming.Reader(notebook_id)
    source = source or tools.default_choice("labels", tools.columns_for("labels", reader.roles, work), reader.roles, document, tool=tool)
    source = naming.one_of(source, list(kinds)) if source else None
    if not source or reader.roles.get(source) != "labels":
        return None, {}
    under = {v: reader.each(v, source) for v in said}
    whole = {v: each for v, each in under.items() if len(each) > 1}
    parts = [p for each in whole.values() for p in each]
    if not whole:
        return None, {}
    if len(set(parts)) < len(parts) or any(len(e) == 1 and e[0] in parts for e in under.values()):
        kind, each = max(whole.items(), key=lambda kv: len(kv[1]))
        agentsteps._refuse(f"{kind} is {', '.join(each)} in this data, and one of them is asked for beside it: a cell is one type in a "  # noqa: SLF001
                           "step. Ask about the whole and its parts in two calls, or name only the parts.")
    called = {v: re.sub(r"(?<=[a-z])s$", "", v) for v in whole}
    into = {p: called[v] for v, each in whole.items() for p in each}
    column = f"{source}, {', '.join(called.values())} as one"
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    return ({"column": column.replace("/", " "), "yes": None, "no": None,
             "title": f"Cell types: {', '.join(called.values())} as one"[:80],
             "code": f"one = {q(into)}\nadata.obs[{q(column.replace('/', ' '))}] = cells[{q(source)}].astype(object).map(lambda kind: one.get(kind, kind))",
             "of": {source: {}}, "rule": "; ".join(f"{called[v]}: {', '.join(each)}" for v, each in whole.items())}, called)


def _in_views(views) -> list:
    """The words among the settings of the plots asked for."""
    return [str(v) for one in (views if isinstance(views, (list, tuple)) else ()) if isinstance(one, dict) and isinstance(one.get("settings") or {}, dict)
            for held in (one.get("settings") or {}).values() if isinstance(held, (list, tuple, str)) for v in _listed(held)]


def places(work, column) -> str | None:
    """How the regions a step just drew are named in any analysis from here on, for whoever reads its result."""
    held = next((c.get("categories") or () for c in work.get("columns") or () if c["name"] == column), ())
    if any(c["name"] == f"{column}_patch" for c in work.get("columns") or ()):
        one = next((str(v) for v in held if str(v) == "Tumor"), None) or next((str(v) for v in held if str(v) != "non-significant"), None)
        return one and (f"Its patches are places any other analysis takes, no script: \"inside {one} patch\", \"outside {one} patch\", \"inside large {one} patch\" "
                        f"against \"inside small {one} patch\", in `only`, `between`, or as `by` of a compare step with its `measure`: each image against itself.")
    names = list(dict.fromkeys(re.sub(r"[\s_#-]*\d+$", "", str(v)) for v in held if str(v) != OUTSIDE)) if OUTSIDE in map(str, held) else []
    if not names:
        return None
    one = names[0]
    return (f"No column is needed for where cells are: in `only`, `between`, a hypothesis' `row` and `than` or a plot, write \"inside {one}\", "
            f"\"deep in {one}\", \"<cell type> at the edge of {one}\" (25 µm, or \"within 40 µm of the edge of {one}\"), \"outside {one}\", "
            f"\"inside large {one}\" against \"inside small {one}\". Whether two places differ, each image against itself: compare, `measure` "
            f"\"share of T cell\", `by` \"inside {one}\" or \"inside large {one}\". One "
            "cell type in two places is one distance step: `row` in the one, `than` in the other.")


def _side(value, phrase) -> str:
    """"true" for the cells a phrase names and "false" for the others, however the side was said: "not near T cell",
    "farther than 15 µm from T cell", "the rest"."""
    said = str(value).strip().lower()
    if re.fullmatch(r"(?:the\s+|all\s+)?(?:rest|others?|other\s+cells|everything\s+else|elsewhere)", said):
        return "false"

    def of(text):
        """The place, and whether it is in it."""
        text = str(text).strip()
        held = _placed(text)
        if held:
            return held[1].casefold(), held[2]
        bare = re.sub(r"(?i)^not\s+", "", text)
        return bare.casefold(), bare == text

    (here, near), (there, there_near) = of(phrase), of(value)
    return said if here != there else "true" if near == there_near else "false"


def _listed(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _renamed(value, named):
    if isinstance(value, dict):
        return {k: _renamed(v, named) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_renamed(v, named) for v in value]
    return named.get(value, value) if isinstance(value, str) else value


def read(notebook_id, tool, given, by=None, on_step=None) -> tuple:
    from plexora.plugins.scimap.server import agentsteps, notebooks, phenostep, tools

    if tool in _NOT_FOR or given.get("cell_id") and not given.get("only") and not given.get("params") and not given.get("views"):
        return given, []
    document = agentsteps._document(notebook_id)  # noqa: SLF001
    if given.get("cell_id") and not given.get("only") and not given.get("params"):
        # A plot of a finished step, for "Ki67+ Tumor": the step has to tell those cells apart first. Any other plot is only drawn.
        held = notebooks._find(document, given["cell_id"])  # noqa: SLF001
        of, theirs = notebooks.work_for(document, held), (held.get("params") or {}).get("source")
        words = phenostep.Names(of) if of.get("exists") else None
        if not words or tool not in AMONG_OTHERS or not any(all(_apart(v, words)) for v in _in_views(given["views"])):
            return given, []
        given = {**given, "params": {"source": theirs} if theirs else {}}
    if isinstance(given.get("only"), str):
        given = {**given, "only": {given["only"]: True}}
    all_around, base, current = _all_around(notebook_id, document, tool, given.get("only"), given) if not given.get("cell_id") \
        else (given.get("only"), document.get("data_current") or notebooks.MAIN, None)
    if current and base != current:
        given = {**given, "only": all_around, "started_on": current}
        agentsteps._start_on(notebook_id, base)  # noqa: SLF001 -- `capabilities` puts it back
    work = notebooks.work_of(document, base)
    if not work.get("exists"):
        return given, []
    if not given.get("cell_id"):
        given, joined = _brought(notebook_id, document, work, base, tool, given, by, on_step)
        if joined:
            given, more = read(notebook_id, tool, given, by, on_step)
            return given, [*joined, *more]
    found = _patches(notebook_id, work, given, by, on_step)
    if found:
        given, more = read(notebook_id, tool, given if given.get("cell_id") else {**given, "after": found[-1]["cell_id"]}, by, on_step)
        return given, [*found, *more]
    sized, told = _by_size(notebook_id, work, given, by, on_step)
    if told:
        given, more = read(notebook_id, tool, sized, by, on_step)
        return given, [*told, *more]
    given = sized
    outlined = (given.get("params") or {}).get("celltype") if tool == "outline" else None
    if outlined and all(p := [_placed(v) for v in _listed(outlined)]) and all(q[0] for q in p) and len({q[1:] for q in p}) == 1:
        # Outline "Tumor farther than 40 µm from T cell": those cells, of that type.
        given = {**given, "params": {**given["params"], "celltype": [q[0] for q in p]},
                 "only": {**(given.get("only") or {}), p[0][1]: p[0][2]}}
    apart = _only_apart(notebook_id, work, given.get("only"))
    given = given if apart == given.get("only") else {**given, "only": apart}
    phrased, named_types, among = [], None, tool in AMONG_OTHERS    # the grouping `_types_by_signs` made
    columns = {str(c["name"]).casefold() for c in work.get("columns") or ()}
    whole = {str(c["name"]) for c in work.get("columns") or () if OUTSIDE in map(str, c.get("categories") or ())}
    names, params, only = phenostep.Names(work), dict(given.get("params") or {}), given.get("only")
    source, made = params.get("source"), []
    # Above the step that reads them.
    order = [c["id"] for c in document["cells"]]
    place = order[max(0, order.index(given["cell_id"]) - 1)] if given.get("cell_id") in order else given.get("after")

    def column_of(phrase, amounts=False, whichever=False, parts=None):
        in_or_out = _in_or_out(work, phrase, column_of) if not isinstance(phrase, str) or phrase.casefold() not in columns else None
        if in_or_out:
            return in_or_out
        far = _placed(phrase)
        if far and not far[0] and not far[2]:    # "farther than 40 µm from T cell" is the same column, its other side
            found = column_of(far[1], whichever=True)
            others = found and (found["no"] or found.get("others"))
            return {**found, "yes": others, **({"no": found["yes"]} if found["no"] else {"others": found["yes"]})} if others else found
        if not isinstance(phrase, str) or phrase.casefold() in columns and not whichever:
            return None
        found = _set(notebook_id, document, work, names, phrase, source) \
            or (_amount(notebook_id, document, work, names, phrase, source, lambda words: column_of(words, whichever=True), parts) if amounts and not _of_samples(document, phrase) else None)
        return kept_as(found) if found else None

    def kept_as(found):
        nonlocal place
        if found["column"] in whole:    # a column that is there, with the values that were meant
            return found
        phrased.append(found["column"])
        if found["column"].casefold() not in columns:
            step = agentsteps.analyze(notebook_id, "python", {"title": found["title"], "code": found["code"]}, clean=False,
                                      after=place, by={**_input(by), **({"measure": True} if found.get("number") else {})}, on_step=on_step)
            if step["status"] != "done":
                agentsteps._refuse(f"\"{found['title']}\" could not be read from the cells: {step.get('error') or step['status']}.")  # noqa: SLF001
            made.append({"cell_id": step["cell_id"], "column": found["column"], "rule": found["rule"], "result": step.get("result")})
            place = step["cell_id"]
            columns.add(found["column"].casefold())
        if found.get("number"):
            # "In which patients is it common": the number of each, with the result it is used in.
            each = _each(notebook_id, found["column"], found.get("parts"))
            if each and made and made[-1]["column"] == found["column"]:
                made[-1] = {k: v for k, v in made[-1].items() if k != "result"} | {"each": each}
            elif each:
                made.append({"column": found["column"], "each": each})
        return found

    fields = (tools.TOOLS.get(tool) or {}).get("fields") or ()
    params, whole_of = _every_type(notebook_id, tool, params)
    if whole_of:
        given = {**given, "read_as": {**(given.get("read_as") or {}), **whole_of}}
        source = params.get("source")
    if any(f["name"] == "measure" and f["kind"] == "column" for f in fields) and any(f["name"] == "what" for f in fields):
        # "Is the share of T cells near a tumor higher in responders": the number of each sample is what is compared.
        kinds = {c[0] for f in fields if f["name"] == "what" for c in f.get("choices") or ()}
        parts = None
        if isinstance(params.get("by"), str) and not _of_samples(document, params["by"]):
            # "The CD8 to Treg ratio near the tumor against far from it": the number of each part of every image.
            place = column_of(params["by"], whichever=True)
            here = next((c["name"] for c in work.get("columns") or () if str(c["name"]).casefold() == params["by"].casefold()), None)
            parts = params["by"] = place["column"] if place else here or params["by"]
            if place and not params.get("groups"):
                params["groups"] = [_listed(place["yes"])[0], *_listed(place["no"] or place.get("others"))[:1]] if len(_listed(place["yes"])) == 1 \
                    else [*_listed(place["yes"]), *_listed(place.get("others") or place["no"])]
        for name in ("measure", "feature", "value", "what"):
            phrase = params.get(name)
            found = column_of(phrase, amounts=True, parts=parts) if isinstance(phrase, str) and phrase not in kinds else None
            if found and found.get("number"):
                params = {k: v for k, v in params.items() if k not in ("feature", "value", "source")}
                params.update(what="measure", measure=found["column"])
                if given.get("hypotheses"):
                    # Its row is the number, and its groups the places, as the result writes them.
                    called = {str(phrase).casefold(): found["column"].removesuffix(f", by {str(parts).replace('/', ' ')}") if parts else found["column"]}
                    sides = {str(v).casefold(): str(v) for v in params.get("groups") or ()}
                    given = {**given, "hypotheses": [{**h, **{k: [called.get(str(v).casefold(), v) for v in _listed(h[k])] for k in ("row", "than") if h.get(k)},
                                                      **({"group": sides.get(str(h["group"]).casefold(), h["group"])} if h.get("group") and sides else {})}
                                                     if isinstance(h, dict) else h for h in given["hypotheses"]]}
                break
    if tool == "composition" and isinstance(params.get("measure"), str) and params["measure"] not in ("share", "density"):
        # "share of PD-1+ in CD8 T cell" as what is measured: its number of each patient, beside the composition.
        if column_of(params["measure"], amounts=True):
            params.pop("measure")
    parted = params.get("split_by")
    if tool == "composition" and parted and isinstance(only, dict) and not _of_samples(document, parted) \
            and str(parted).casefold() not in (str(work.get("image_column") or "imageid").casefold(), "image"):
        kinds = agentsteps.labelled(notebook_id)
        alone = [c for c, v in only.items() if c in kinds and len(_listed(v)) == 1 and not isinstance(v, (bool, dict))]
        if alone and source in (None, "", *alone):
            # Of the T cells, how many near a tumor: that is what is counted. The type itself is 100% on both sides.
            source = params["source"] = parted
            params.pop("split_by")
    if any(f["name"] == "source" for f in fields):
        of, split = _split_types(notebook_id, work, names, source)
        if split:
            source, params = of, {k: v for k, v in params.items() if k != "source"} | ({"source": of} if of else {})
        rows = [r for h in given.get("hypotheses") or () for k in ("row", "than") for r in h.get(k) or ()]
        said = [v for vs in (only or {}).values() if isinstance(vs, (list, tuple)) for v in vs] if isinstance(only, dict) else []
        if tool == "composition" and not source and rows:
            # "Are more of them Ki67+": what is counted is the sign the hypothesis names.
            asked = next((r for r in rows if signed(str(r), names)), None)
            if asked:
                source = params["source"] = asked
        among = among or _one_kind(notebook_id, tool, params, only)
        shown = _in_views(given.get("views"))
        every = [signed(str(c), names) for c, v in only.items() if v is True or v in ([True], ["true"], "true")] if isinstance(only, dict) else []
        if among and said and every and all(every) and len(every) == len(only) - 1:
            # {"celltypes": ["T cell"], "PD-1+": true}: the PD-1+ T cells, beside the PD-1- ones.
            (column, values), = [(c, v) for c, v in only.items() if isinstance(v, (list, tuple)) and v not in ([True], ["true"])]
            front = " ".join(m + s for some in every for m, s in some)
            said = [f"{front} {v}" for v in values]
            only = {column: list(said)}
        if not among and len({str(_apart(v, names)[0]) for v in said}) < 2:
            said = []    # one kind of cells: `only` names them below
        said = [*said, *split]
        if among or tool == "gradients":
            said += [*(v for v in shown if all(_apart(v, names))), *rows, *(v for f in fields if f["kind"] in ("category", "categories")
                              for v in (params.get(f["name"]) if isinstance(params.get(f["name"]), (list, tuple)) else [params.get(f["name"])]))]
        found, named = _types_by_signs(notebook_id, document, work, tool, names, source, list(dict.fromkeys(map(str, said)))) \
            if said else (None, {})
        if not found and tool != "composition":
            placed = [*said, *shown, *rows, *(v for f in fields if f["kind"] in ("category", "categories") and f.get("of") == "source"
                                              for v in _listed(params.get(f["name"])) if v)]
            found, named = _types_by_place(notebook_id, document, work, tool, source, list(dict.fromkeys(map(str, placed))), column_of) \
                if placed else (None, {})
        if found:
            source = named_types = kept_as(found)["column"]
            params = {**_renamed(params, named), "source": source}
            if isinstance(only, dict):
                only = {source if set(map(str, v if isinstance(v, (list, tuple)) else ())) & set(named) else c: _renamed(v, named)
                        for c, v in only.items()}
                whole = [c for c, v in only.items() if c in found["of"] and isinstance(v, (list, tuple))]
                if whole:    # "Macrophage" beside "CD163+ Macrophage": every part of it
                    parts = {k: [f"{s} {k}" for s in found["of"][whole[0]][k]] for k in found["of"][whole[0]]}
                    only[source] = [p for v in only.pop(whole[0]) for p in parts.get(str(v), [v])]
            given = {**given, **{k: _renamed(given[k], named) for k in ("hypotheses", "views") if given.get(k)}}
        several = next((f for f in fields if f["kind"] == "categories" and f.get("of") == "source" and int(f.get("need") or 0) > 1), None)
        if several and not params.get(several["name"]):
            # "T cells, macrophages and B cells meet": the hypothesis names the cell types the step asks for.
            params.update(next(({several["name"]: list(h["row"])} for h in given.get("hypotheses") or () if len(h.get("row") or ()) > 1), {}))
        if not found and tool != "expression":
            # "T cell" where the data says CD8 T cell, CD4 T cell and Treg: one type here, as it was asked.
            asked = [*rows, *shown, *(v for f in fields if f["kind"] in ("category", "categories") and f.get("of") == "source"
                                      for v in _listed(params.get(f["name"])) if v)]
            if among and isinstance(only, dict):
                said = [v for vs in only.values() if isinstance(vs, (list, tuple)) for v in vs]
                asked += said if len(said) > 1 else []
            found, named = _types_together(notebook_id, document, work, tool, source, list(dict.fromkeys(map(str, asked)))) \
                if asked else (None, {})
            if found:
                was = next(iter(found["of"]))
                source = named_types = kept_as(found)["column"]
                params = {**_renamed(params, named), "source": source}
                if isinstance(only, dict):
                    only = {source if c == was or set(map(str, _listed(v))) & set(named) else c: _renamed(v, named) for c, v in only.items()}
                given = {**given, **{k: _renamed(given[k], named) for k in ("hypotheses", "views") if given.get(k)}}
    if tool == "function" and isinstance(params.get("arguments"), dict):
        # A function's column, named the same way: {"variable": "share of Neutrophil"}.
        given_to = dict(params["arguments"])
        for name, value in given_to.items():
            found = column_of(value, amounts=name == "variable") if name in _COLUMNS_OF_A_FUNCTION else None
            given_to[name] = found["column"] if found else value
        params["arguments"] = given_to
    for f in fields:
        phrase = params.get(f["name"])
        # True or False of a column made before for these very words is that phrase again.
        again = isinstance(phrase, str) and any(str(params.get(o["name"])).lower() in (*_YES, *_NO) for o in fields if o.get("of") == f["name"])
        found = column_of(phrase, whichever=again or f["name"] != "measure" and isinstance(phrase, str) and bool(_NEAR.fullmatch(phrase))) if f["kind"] == "column" else None
        if found:
            params[f["name"]] = found["column"]
            for of in (o for o in fields if found["yes"] and o.get("of") == f["name"] and o["kind"] in ("category", "categories")):
                # "target": "True": the cells the phrase names; "False": the others.
                sign = _side(params.get(of["name"]), phrase)
                if sign in _YES or str(params.get(of["name"])).casefold() == str(phrase).casefold():
                    params[of["name"]] = True
                elif sign in _NO and found["no"]:
                    params[of["name"]] = _listed(found["no"]) if of["kind"] == "categories" else found["no"]
                    continue
                # "Outline the CD20+ cells": the column says every sign, and these are the ones meant.
                if params.get(of["name"]) is True or of.get("need") and not params.get(of["name"]):
                    params[of["name"]] = _listed(found["yes"]) if of["kind"] == "categories" or isinstance(found["yes"], list) else found["yes"]
            if f["name"] == "split_by" and found["no"] and not params.get("against") and len(work.get("images") or ()) > 2:
                params["against"] = found["no"]    # two parts of every image: held against each other, image by image
            if tool == "expression" and f["name"] == "source" and found["no"] and len(work.get("images") or ()) > 2:
                # Two parts of every image, tested inside each. One side given, the other is the rest.
                kinds = agentsteps.labelled(notebook_id)
                for side in ("target", "reference"):
                    of = next((c for c, held in kinds.items() if c != found["column"] and params.get(side) and set(map(str, _listed(params[side]))) <= set(held)), None)
                    if of and not (isinstance(only, dict) and of in only) and (only is None or isinstance(only, dict)):
                        only = {**(only or {}), of: _listed(params.pop(side))}    # "the tumor cells, near T cells": which cells, not which side
                one = next((_listed(params[k])[0] for k in ("target", "reference") if params.get(k)), None)
                if not one:
                    params.update(target=found["yes"], reference=found["no"])
                elif not (params.get("target") and params.get("reference")):
                    side = "target" if params.get("target") else "reference"
                    if str(one).casefold() not in {str(v).casefold() for v in (True, found["yes"], found["no"])}:
                        agentsteps._refuse(f"{one!r} is neither side of \"{phrase}\": give {found['yes']!r} or {found['no']!r}, or leave it out.")  # noqa: SLF001
                    params[side] = found["no"] if str(one).casefold() == str(found["no"]).casefold() else found["yes"]
                    params["reference" if side == "target" else "target"] = found["yes"] if params[side] == found["no"] else found["no"]
    if isinstance(only, dict):
        kept = {}
        for column, values in only.items():
            if column == named_types:
                kept[column] = values
                continue
            # True of a column made before for these very words is that phrase again.
            found = column_of(column, whichever=isinstance(values, bool))
            if not found:
                # {"celltypes": ["PD-L1+ macrophages"]}: that type, and of it the positive cells.
                apart = [_apart(v, names) for v in values] if isinstance(values, (list, tuple)) and str(column).casefold() in columns else []
                held = {str(v).casefold() for v in next((c.get("categories") or () for c in work["columns"] if str(c["name"]).casefold() == str(column).casefold()), ())}
                if apart and apart[0][0] and all(a[0] == apart[0][0] for a in apart) and not any(str(v).casefold() in held for v in values):
                    found = column_of(" ".join(m + s for m, s in apart[0][0]))
                    kept.update({found["column"]: _listed(found["yes"])} if found else {})
                    if all(a[1] for a in apart):
                        kept[column] = [a[1] for a in apart]
                else:
                    kept[column] = values
                continue
            if found.get("others") and not found["no"]:
                found = {**found, "no": found["others"]}
            no = values is False or str(values[0] if isinstance(values, (list, tuple)) and values else values).lower() in ("no", "false", "-")
            if no and not found["no"]:
                agentsteps._refuse(f"\"{column}\" with No leaves several groups: name the ones to keep.")  # noqa: SLF001
            kept[found["column"]] = _listed(found["no"] if no else found["yes"])
        only = kept
    about = None
    if tool == "gradients" and isinstance(only, dict) and params.get("reference") and not params.get("labels"):
        # The cells read on one side, the ones the distance is measured to on the other: both have to be in the data.
        typed = next((c for c in only if (c == named_types or c in agentsteps.labelled(notebook_id)) and isinstance(only[c], (list, tuple))
                      and params.get("source") in (None, "", c)), None)
        if typed and not set(map(str, _listed(params["reference"]))) <= set(map(str, only[typed])):
            params.update(source=typed, labels=typed)
            about, only = [str(v) for v in only[typed]], {c: v for c, v in only.items() if c != typed} or None
    views, shown = given.get("views"), {c: _listed(v) for c, v in only.items()} if isinstance(only, dict) else {}
    if among and only:
        params, only, named, about = _among_others(notebook_id, document, work, tool, params, only, source, [*phrased, *(
            c for c in only if _NEAR.fullmatch(c) or c.endswith(" status"))], split=named_types)
        if named:
            kept_as(named)
        kept_out = [v for c, v in shown.items() if c not in (only or {}) and c in agentsteps.labelled(notebook_id)]
        if tool == "composition" and kept_out and views:
            # Counted among all the cells, and still the ones the map is to show ("only the macrophages, on the tissue").
            views = [v if v.get("view") not in ("tissue", "overlay") or {"groups", "only", "highlight"} & set(v.get("settings") or {})
                     else {**v, "settings": {**(v.get("settings") or {}), "groups": [str(k) for k in kept_out[0]]}}
                     for v in (v if isinstance(v, dict) else {"view": v} for v in views)]
    between = given.get("between")
    groups = between if isinstance(between, str) else between.get("by") if isinstance(between, dict) else None
    if isinstance(groups, str) and not _of_samples(document, groups) and groups.casefold() not in columns:
        # The groups are the ones the hypothesis names: "share of T cell" is what it says differs between them.
        named = [str(h["group"]).casefold() for h in given.get("hypotheses") or () if isinstance(h, dict) and h.get("group")]
        held = tools._sample_rows(document).values()  # noqa: SLF001
        grouped = next((c for r in held for c in r or {} if named and all(
            any(str((other or {}).get(c)).casefold() == n for other in held) for n in named)), None) \
            or _groups_asked(document, given.get("question"), work.get("image_column"))
        if grouped and _amount(notebook_id, document, work, names, groups, source, lambda words: {"column": "", "yes": "x"}):
            between = {**(between if isinstance(between, dict) else {}), "by": grouped}
    if isinstance(between, str) or isinstance(between, dict) and isinstance(between.get("by"), str):
        found = column_of(between if isinstance(between, str) else between["by"], amounts=True)
        if found and found["column"].startswith(_SIZE) and isinstance(found["yes"], str):
            # The large ones against the small ones: the medium are neither.
            other = _listed(found["others"])[0]
            between = {"reference": other, "groups": [found["yes"], other], **(between if isinstance(between, dict) else {})}
        if found:
            between = {**({"reference": found["no"]} if found["no"] else {}), **(between if isinstance(between, dict) else {}),
                       "by": found["column"]}
    if isinstance(between, dict) and isinstance((between.get("settings") or {}).get("measure"), str):
        between = {**{k: v for k, v in between.items() if k != "settings"}, **between["settings"]}
    if isinstance(between, dict) and isinstance(between.get("measure"), str):
        # Compared by the number of each sample it names: "share of Treg in T cell", and not every type's share of all cells.
        found = column_of(between["measure"], amounts=True)
        if found and found.get("number"):
            between = {**between, "what": "measure", "measure": found["column"]}
    if (about or among and named_types) and any(isinstance(v, dict) for v in given.get("views") or ()):
        # The plot was asked for these pairs: their rows first.
        held = [v.get("settings") or {} for v in given["views"] if isinstance(v, dict)]
        pairs = [[a, b] for s in held for a in _listed(s.get("from") or s.get("pair_from") or []) for b in _listed(s.get("to") or s.get("pair_to") or [])]
        about = pairs[:12] or about
    if not made and not named_types and params == (given.get("params") or {}) and only == given.get("only") and between == given.get("between") and not about:
        return given, []
    return {**given, "params": params, "only": only, "between": between, **({"views": views} if views else {}), **({"about": about} if about else {}),
            **({"after": place} if made and not given.get("cell_id") else {})}, made


def grouping(notebook_id, phrase, by=None, on_step=None) -> dict:
    """`{column, group}` of cells named in words that no column holds yet, made as an analysis on them would make it: by
    signs or a distance, a cell type with signs ("CD4+ T cell"), or one that covers several. Empty when it says none."""
    words, made = read(notebook_id, "expression", {"only": {phrase: True}}, by=by, on_step=on_step)
    if phrase not in words["only"]:
        column, value = next(iter(words["only"].items()))
        return {"column": column, "group": str(_listed(value)[0])}
    words, made = read(notebook_id, "interaction", {"hypotheses": [{"text": "", "row": [phrase]}]}, by=by, on_step=on_step)
    source = (words.get("params") or {}).get("source")
    return {"column": source, "group": words["hypotheses"][0]["row"][0]} if source else {}


__all__ = ["grouping", "read", "says_cells", "signed"]
