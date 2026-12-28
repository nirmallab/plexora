"""What the notebook found, in words a biologist reads: the Findings page's highlights and its few lines on top.

Written here from the steps' own results, never by a model: it costs nothing, a person working by hand gets it too,
and it cannot say what no step computed. A step that tested pairs of cell types or groups gives one highlight per
row that stands out (`questions.tested_rows`); any other step gives its headline, tidied.

    highlights(notebook_id)   one record per thing found, strongest first within its theme
    in_short(highlights)      the page's first lines, from the highlights
    digest(...)               the same in a few lines of text: all a model is shown when it writes ideas (ideas.py)
"""

from __future__ import annotations

import re

#: The page's sections, in order: a theme and the question it answers.
THEMES = (("neighbors", "Who sits next to whom?"), ("layout", "How is the tissue laid out?"),
          ("groups", "What differs between groups?"), ("cells", "Which cells are there?"),
          ("markers", "What do the cells express?"), ("other", "Also found"))
_THEME = {"interaction": "neighbors", "proximity": "neighbors", "distance": "neighbors", "polarization": "neighbors",
          "neighborhoods": "layout", "aggregates": "layout", "hotspots": "layout", "gradients": "layout",
          "boundary": "layout", "region_enrichment": "layout", "svg": "layout",
          "compare": "groups", "mixed_model": "groups", "fold_change": "groups", "association": "groups",
          "survival": "groups",
          "celltypes": "cells", "cluster": "cells", "name_groups": "cells", "composition": "cells", "umap": "cells",
          "expression": "markers", "markers": "markers", "region_expression": "markers"}
#: Labels that name no cell type: never the subject of a highlight, never searched for.
NOT_A_TYPE = ("unknown", "other", "others", "unassigned", "undefined", "none", "nan", "na", "rest", "likely", "mixed")
#: A row of too few samples stands out when every image goes its way and it is at least this far from none (log2).
TREND_FLOOR = 0.3
#: A tested row stands out below this corrected p, when it is also this far from none (log2: about 1.15 times).
#: Across hundreds of samples a difference of a few percent is certain and still says little.
ALPHA = 0.05
TESTED_FLOOR = 0.2
#: Highlights one step gives at most.
PER_STEP = 3
_FRACTIONS = ((0.5, "half"), (0.33, "a third"), (0.25, "a quarter"), (0.2, "a fifth"), (0.1, "a tenth"))


def typed(name) -> bool:
    """Whether a label names a cell type a sentence can be about."""
    text = str(name or "").strip().casefold()
    return bool(text) and text not in NOT_A_TYPE and not text.isdigit()


def _cells(name) -> str:
    from plexora.plugins.scimap.server import headlines

    return headlines.cells_of(headlines.feature_name(name)).replace("_", " ")


def _cap(text) -> str:
    return text[:1].upper() + text[1:]


def _times(log2) -> str:
    from plexora.plugins.scimap.server import headlines

    return headlines.times(log2).replace("x", "\u00d7")


def _as_often(log2) -> str:
    """A ratio to chance in words: "about a third as often as chance", "3.3 times as often as chance"."""
    x = 2.0 ** log2
    if x < 1:
        near = min(_FRACTIONS, key=lambda f: abs(f[0] - x))
        return f"about {near[1]} as often as chance" if abs(near[0] - x) <= 0.04 else f"{x:.2g} times as often as chance"
    return f"{x:.2g} times as often as chance" if x < 10 else f"{x:,.0f} times as often as chance"


def _agreed(row, unit) -> str:
    """In how many of the images a pair went the way of its effect."""
    above, of = row.get("agree") or (None, None)
    if not of or above is None:
        return ""
    with_it = above if row["effect"] > 0 else of - above
    many = unit if of == 1 else unit + "s"
    return f"in all {of} {many}" if with_it == of else f"in {with_it} of {of} {many}"


def _tidy(text) -> str:
    """A step's headline as a sentence: no cell counts in brackets, a real times sign, no leading punctuation."""
    text = re.sub(r"\s*\([\d,]+ cells?\)", "", str(text or ""))
    text = re.sub(r"(\d)x\b", "\\1\u00d7", text).replace("_", " ")
    return re.sub(r"\s+", " ", text).strip(" ,:;")


def _stands_out(row, trend) -> bool:
    if row.get("effect") is None or not all(typed(n) for n in row.get("names") or [row.get("label")]):
        return False
    if trend:
        above, of = row.get("agree") or (None, None)
        return bool(of) and above in (0, of) and abs(row["effect"]) >= TREND_FLOOR
    q = row.get("q") if row.get("q") is not None else row.get("p")
    small = row.get("scale") == "log2" and abs(row["effect"]) < TESTED_FLOOR
    return q is not None and q <= ALPHA and not small


def _pair(row, unit) -> dict:
    """A pair of cell types against chance, as a title, a line and a number."""
    a, b = row["names"]
    more = row["effect"] > 0
    if a == b:
        title = f"{_cap(_cells(a))} {'gather with their own kind' if more else 'are spread apart from each other'}"
    else:
        title = f"{_cap(_cells(a))} and {_cells(b)} {'sit together' if more else 'keep apart'}"
    where = _agreed(row, unit)
    return {"title": title, "detail": f"Neighbors {_as_often(row['effect'])}{', ' + where if where else ''}.",
            "stat": {"value": _times(row["effect"]), "label": "chance"}, "way": "up" if more else "down",
            "pair": {"a": a, "b": b, "effect": row["effect"]}}


def _between(row) -> dict | None:
    """One thing higher or lower in a group than in the other."""
    of, against = row.get("of"), row.get("against")
    if not of or row.get("scale") not in ("log2", "difference", "points"):
        return None
    more = row["effect"] > 0
    name = _tidy(row["label"])
    than = f" than in {against}" if against and against != of else ""
    if row["scale"] == "log2":
        size = _times(abs(row["effect"]))
    else:
        size = f"{abs(row['effect']):.2g}" + (" points" if row["scale"] == "points" else "")
    n = row.get("n")
    a, beside, b = name.partition(" next to ")
    if beside and typed(a) and typed(b):
        # A pair of neighbors compared between groups reads as the pair does elsewhere on the page.
        title = f"{_cap(_cells(a))} sit beside {_cells(b)} {'more' if more else 'less'} in {of}{than}"
    else:
        title = f"{_cap(name)} is {'higher' if more else 'lower'} in {of}{than}"
    # The number is the ratio itself, as a pair's is to chance: "0.45x in responder" cannot be read as a rise.
    return {"title": title,
            "detail": f"{size} {'higher' if more else 'lower'}" + (f", across {n} {row.get('unit', 'sample')}s." if n else "."),
            "stat": {"value": _times(row["effect"]) if row["scale"] == "log2" else ("+" if more else "\u2212") + size.split()[0],
                     "label": f"in {of}"}, "way": "up" if more else "down",
            "groups": {"of": of, "against": against, "about": name if not beside and typed(name) else None}}


def _headline(found) -> dict:
    """A step with no rows to read: its own headline, the number in it set apart."""
    strong, rest = _tidy(found["strong"]), _tidy(found["rest"])
    first, _, more = rest.partition(". ")
    led = re.match(r"^([\d.,]+%?)\s+(\S.*)$", strong)
    joined = f"{strong} {first}".strip() if first and not first[:1].isupper() else strong
    out = {"title": _cap(joined or first), "detail": _cap(more if joined != strong or not first else rest), "way": None,
           "stat": {"value": led.group(1), "label": led.group(2)} if led and len(led.group(2)) <= 24 else None}
    if out["detail"] and not out["detail"].endswith("."):
        out["detail"] += "."
    return out


def _nothing_clear(found) -> dict:
    """A comparison in which nothing passed. Its largest difference is not a finding, so it does not lead."""
    groups = found.get("groups") or ()
    between = f" between {groups[0]} and {groups[1]}" if len(groups) == 2 else ""
    return {"title": f"No clear difference{between}", "detail": f"The largest: {_tidy(found['strong'])}.", "way": None,
            "stat": None}


def _as_asked(claim, found) -> dict:
    """What a step answered by the one test written down for it, when its table, corrected for every row, shows none."""
    return {"title": str(claim["text"]).rstrip("."), "detail": f"Asked before the run. {_tidy(found['strong'])}.",
            "way": None, "stat": None}


def highlights(notebook_id, shown=None, found=None) -> list:
    """What the finished steps found, one record per thing worth reading:
    `{id, cell_id, number, step, tool, theme, title, detail, stat, way, strength, over, outdated, by, pair,
    questions, hypotheses}`."""
    from plexora.plugins.scimap.server import notebooks, questions, store

    shown = shown or notebooks.view(notebook_id)
    found = questions.findings(notebook_id, shown) if found is None else found
    cells = {c["id"]: c for c in shown["notebook"]["cells"]}
    out = []
    for f in found:
        cell = cells.get(f["cell_id"])
        if cell is None:
            continue
        run = notebooks._shown_run(cell) or {}  # noqa: SLF001
        body = store.get_result(notebook_id, run.get("run_id") or "") or {}
        try:
            rows = questions.tested_rows(cell["tool"], body)
        except (KeyError, TypeError, ValueError, IndexError):
            rows = []
        unit = str((rows[0].get("unit") if rows else None) or "image").replace("_", " ")
        kept, seen = [], set()
        for row in sorted(rows, key=lambda r: -abs(r.get("effect") or 0)):
            if not _stands_out(row, f["strength"] == "trend"):
                continue
            names = row.get("names")
            if names and len(names) == 2 and row.get("of") == "chance":
                same = frozenset(names)
                if same in seen:
                    continue
                seen.add(same)
                kept.append((len(same) == 1, _pair(row, unit)))
            elif (said := _between(row)) is not None:
                kept.append((False, said))
        # Two different cell types say more than one type beside itself: those first.
        kept = [said for _, said in sorted(kept, key=lambda k: k[0])][:PER_STEP]
        mine = []
        unclear = "clear" in f and not kept
        if unclear:
            settled = next((c for c in f["hypotheses"] if c.get("tone") == "good"), None)
            kept, unclear = [_as_asked(settled, f) if settled else _nothing_clear(f)], not settled
        for i, said in enumerate(kept or [_headline(f)]):
            mine.append({"id": f"{f['cell_id']}:{i}", "cell_id": f["cell_id"], "number": f["number"], "step": f["name"],
                         "tool": cell["tool"], "theme": _THEME.get(cell["tool"], "other"), "pair": None, "groups": None,
                         **said,
                         **({"clear": False} if unclear else {}),
                         **{k: f[k] for k in ("strength", "over", "outdated", "by", "questions")}, "hypotheses": []})
        # A hypothesis stands under the highlight that names its cell types, else under the step's first.
        for claim in f["hypotheses"]:
            text = claim["text"].casefold()
            about = next((h for h in mine if h["pair"] and all(str(h["pair"][k]).casefold() in text for k in "ab")),
                         mine[0])
            about["hypotheses"].append(claim)
        out += mine
    return out


_ORDER = {"tested": 0, "trend": 1, "described": 2}


def leading(found, most) -> list:
    """The `most` highlights that carry furthest: tested before trends before descriptions, a difference between
    sample groups before a pattern in the tissue, two cell types before one. A notebook of many steps is read, and
    sent to a model, through these."""
    return sorted(found, key=lambda h: (_ORDER[h["strength"]] if h.get("clear", True) else 1.5, not h.get("groups"), h["pair"] is None,
                                        bool(h["pair"]) and h["pair"]["a"] == h["pair"]["b"]))[:most]


def in_short(found) -> dict | None:
    """The page's first lines: the three things that carry furthest, and how far they carry."""
    if not found:
        return None
    best = leading(found, 3)
    text = " ".join(h["title"].rstrip(".") + "." for h in best)
    trends = [h for h in found if h["strength"] == "trend"]
    note = None
    if trends and not any(h["strength"] == "tested" for h in found):
        note = f"Trends only: {trends[0]['over'] or 'these samples'} are too few to test."
    elif all(h["strength"] == "described" for h in found):
        note = "Described, not tested."
    return {"text": text, "note": note, "by": "steps"}


def numbers(text) -> set:
    """The figures in a text, as written: what a summary may repeat and nothing else."""
    return {n.rstrip(".,").replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", str(text or ""))}


#: What a digest holds at most, however large the notebook: its size is what a round of ideas costs.
DIGEST = {"found": 14, "asked": 6, "types": 30, "markers": 60}


def digest(notebook_id, shown, found, asked=None, tools=None) -> str:
    """The notebook in a few lines: its data and samples, what it found (each line an id: `found` is read in the
    order given), what was asked, and what could be run. Bounded (`DIGEST`): a cohort of hundreds of samples and a
    notebook of four images cost the same to think about.

    What was asked is listed with its hypotheses and their verdicts, never with an answer's prose: an answer is a
    reading of the findings, and a reading handed back as a finding would be read twice."""
    from plexora.plugins.scimap.server import agentsteps

    work = shown.get("working") or {}
    markers = [str(m) for m in (work.get("markers") or [])]
    images = len(work.get("images") or [])
    lines = ["DATA: " + "; ".join(filter(None, [
        f"{images:,} images" if images else None,
        f"{work.get('n_cells'):,} cells" if isinstance(work.get("n_cells"), int) else None,
        f"{len(markers)} markers: {', '.join(markers[:DIGEST['markers']])}" if markers else None]))]
    held = agentsteps._design(notebook_id)  # noqa: SLF001
    if held:
        lines.append("SAMPLE GROUPS: " + "; ".join(held))
    types = sorted({n for h in found if h["pair"] for n in (h["pair"]["a"], h["pair"]["b"])})
    if types:
        lines.append("CELL TYPES IN THE FINDINGS: " + ", ".join(types[:DIGEST["types"]]))
    lines.append("FOUND:")
    for i, h in enumerate(found[:DIGEST["found"]], 1):
        lines.append(f"F{i} [{h['strength']}{'' if h.get('clear', True) else ', nothing passed'}{', ' + h['over'] if h['over'] else ''}; step {h['number']}, {h['step']}] "
                     f"{h['title']}. {h['detail']}")
    for q in ((asked or {}).get("questions") or [])[-DIGEST["asked"]:]:
        said = "; ".join(f"{x['text']} ({x['word'].lower()})" for x in q["hypotheses"])
        lines.append(f"ASKED: {q['text']}" + (f" -- hypotheses: {said}" if said else ""))
    if tools:
        lines.append("CAN RUN HERE (id: what it answers):")
        lines += [f"{t['id']}: {t['ask']}" for t in tools]
    return "\n".join(lines)
