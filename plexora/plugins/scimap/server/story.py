"""What the notebook found, in words a biologist reads: the Findings page's highlights and its few lines on top.

Written here from the steps' own results, never by a model: it costs nothing, a person working by hand gets it too,
and it cannot say what no step computed. A step that tested pairs of cell types or groups gives one highlight per
row that stands out (`questions.tested_rows`); any other step gives its headline, tidied.

    line(tool, body)          one step's result in a line or two, for the plot sidebar's Found so far
    highlights(notebook_id)   one record per thing found, strongest first within its theme
    in_short(highlights)      the page's first lines, from the highlights
    digest(...)               the same in a few lines of text: all a model is shown when it writes ideas (ideas.py)
"""

from __future__ import annotations

import math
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
#: The steps that set groups of samples against each other: a difference there may be the groups' batches.
COMPARES = ("compare", "mixed_model", "fold_change", "association", "survival")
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
    if row.get("of") == "chance" and row.get("chance"):
        # Set against chance inside each image: its p picks out nothing (unrelated types often pass), so a
        # pair leads by how far from chance it was seen.
        return q is not None and not small
    return q is not None and q <= ALPHA and not small


#: What a highlight keeps of the row it was read from: what the Research page words its size and its evidence from.
_ROW = ("label", "names", "effect", "lo", "hi", "scale", "of", "against", "p", "q", "n", "smallest", "unit", "agree",
        "way", "test", "groups", "place", "size", "tests", "measure", "held_equal", "chance", "together", "tested_unit",
        "medians")


def _kept(row) -> dict:
    return {k: row[k] for k in _ROW if row.get(k) is not None}


def _pair(row, unit) -> dict:
    """A pair of cell types against chance, as a title, a line and a number."""
    a, b = row["names"]
    more = row["effect"] > 0
    if a == b:
        title = f"{_cap(_cells(a))} are {'often' if more else 'seldom'} next to each other"
    else:
        # What was seen, never a relation: "sit together" read as attraction.
        title = f"{_cap(_cells(a))} and {_cells(b)} are {'often' if more else 'seldom'} next to each other"
    where = _agreed(row, unit)
    return {"title": title, "detail": f"Neighbors {_as_often(row['effect'])}{', ' + where if where else ''}.",
            "stat": {"value": _times(row["effect"]), "label": "chance"}, "way": "up" if more else "down",
            "pair": {"a": a, "b": b, "effect": row["effect"]}, "row": _kept(row)}


def _between(row) -> dict | None:
    """One thing higher or lower in a group than in the other."""
    of, against = row.get("of"), row.get("against")
    if not of or row.get("scale") not in ("log2", "difference", "points", "separation"):
        return None
    more = row["effect"] > 0
    name = _tidy(row["label"])
    than = f" than in {against}" if against and against != of else ""
    if row["scale"] == "separation":
        # An Association's own number: how well the two groups come apart, 0.5 to 1, told for the higher side.
        size = f"Separation {abs(row['effect']) + .5:.2f}"
    elif row["scale"] == "log2":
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
            "detail": (size if row["scale"] == "separation" else f"{size} {'higher' if more else 'lower'}")
            + (f", across {n} {row.get('unit', 'sample')}s." if n else "."),
            "stat": {"value": size.split()[1] if row["scale"] == "separation" else _times(row["effect"]) if row["scale"] == "log2" else ("+" if more else "\u2212") + size.split()[0],
                     "label": f"in {of}"}, "way": "up" if more else "down",
            "groups": {"of": of, "against": against, "about": name if not beside and typed(name) else None},
            "row": _kept(row)}


def _seen(found) -> dict:
    """A zone, patches or hotspots set against chance inside each image: the step's own line, which says what was
    seen (`headlines.seen_against`), as a title and the rest."""
    line = (found.get("chance") or {}).get("line")
    if line:
        return {"title": _tidy(line), "detail": _tidy(found["strong"] + found["rest"]), "way": None, "stat": None}
    rest = _tidy(found["rest"]).strip(",;:. ")
    return {"title": _cap(_tidy(found["strong"])), "detail": _cap(rest) + ("." if rest else ""),
            "way": None, "stat": None}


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


def _nearest(row, unit) -> dict:
    """How far one cell type is from another, against chance: closer is together, as a pair of neighbors is."""
    a, b = row["names"]
    near = row["effect"] < 0
    below, of = row["agree"][0], row["agree"][1]
    with_it = below if near else of - below
    way = "closer" if near else "farther"
    many = f"{unit}s"
    where = "" if not of or of < 2 else f", {way} in all {of} {many}" if with_it == of else f", {way} in {with_it} of {of} {many}"
    return {"title": f"{_cap(_cells(a))} sit {'close to' if near else 'far from'} {_cells(b)}",
            "detail": f"{_times(row['effect'])} the distance expected by chance{where}.",
            "stat": {"value": _times(row["effect"]), "label": "chance"}, "way": "up" if near else "down",
            "pair": {"a": a, "b": b, "effect": -row["effect"]}, "row": _kept({**row, "of": "chance", "way": "distance"})}


def _distances(body) -> list:
    """The distances against chance, as `questions.tested_rows` gives a pair's neighbors; a type to its own cells and
    the types with few cells left out, as the step's own headline leaves them."""
    kinds = body.get("kinds") or {}
    contract = body.get("contract") if isinstance(body.get("contract"), dict) else {}
    across = contract.get("across_images") or {}
    out = []
    for r in body.get("null") or []:
        a, b = str(r.get("from")), str(r.get("to"))
        if a == b or r.get("log_ratio") is None or not all((kinds.get(k) or {}).get("large", True) for k in (a, b)):
            continue
        out.append({"names": [a, b], "label": f"{a} to {b}", "effect": r["log_ratio"], "q": r.get("p_adjusted"),
                    "p": r.get("p"), "scale": "log2", "of": "chance", "agree": [r.get("below") or 0, r.get("n_images") or 0],
                    # Closer than chance is together, as more neighbors than chance is.
                    "chance": contract.get("chance_model"), "together": r["log_ratio"] < 0,
                    "n": r.get("n_replicates") or across.get("n"), "tested_unit": across.get("unit"),
                    "test": across.get("test") if r.get("p") is not None else None})
    return out


def _described(tool, body) -> dict | None:
    """What a step that only describes shows, where its headline is a count of things."""
    kinds, pooled = body.get("categories") or [], body.get("pooled_pcts") or []
    contract = body.get("contract") if isinstance(body.get("contract"), dict) else {}
    ratio, reference = contract.get("lead_ratio"), contract.get("reference") or []
    if contract.get("not_tested") and contract.get("lead") and len(reference) == 1 \
            and isinstance(ratio, (int, float)) and ratio > 0:
        # Groups set side by side with no test between them: the largest ratio, as a difference somebody saw.
        said = _between({"label": str(contract["lead"]), "effect": math.log2(ratio), "scale": "log2",
                         "of": str(contract.get("lead_sample")), "against": str(reference[0]),
                         "measure": str(contract.get("effect") or "") or None})
        return {**said, "detail": f"{said['detail']} Not tested."}
    if tool == "composition" and kinds and len(kinds) == len(pooled) and not body.get("split"):
        share, most = max((p, str(k)) for p, k in zip(pooled, kinds) if typed(k)) if any(map(typed, kinds)) else (0, "")
        if not most or re.search(r"_\d+$", most):
            return None
        images = len(body.get("images") or [])
        return {"title": f"{_cap(_cells(most))} are the most common: {share:.0f}% of cells",
                "detail": f"{len(kinds)} cell types in {images} image{'' if images == 1 else 's'}.", "way": None,
                "stat": {"value": f"{share:.0f}%", "label": "of cells"}}
    rows = (body.get("niches") or {}).get("rows") or []
    if tool == "neighborhoods" and len(rows) > 1:
        top = max(rows, key=lambda r: r.get("share") or 0)
        named = f", {re.sub(r' [(][0-9]+[)]$', '', str(top['name']))}," if top.get("top") and top.get("name") not in (None, top["id"]) else ""
        alike = max((len(s) for s in body.get("near_duplicates") or []), default=0)
        detail = f"The largest{named} holds {100 * (top.get('share') or 0):.0f}% of cells."
        if alike > 1:
            detail += (" All" if alike >= len(rows) else f" {alike} of them") + " hold nearly the same mix: likely one compartment."
        return {"title": f"{len(rows)} neighborhoods", "detail": detail, "way": None,
                "stat": {"value": str(len(rows)), "label": "neighborhoods"}}
    return None


def _nothing_clear(found) -> dict:
    """A comparison in which nothing passed. Its largest difference is not a finding, so it does not lead."""
    groups = found.get("groups") or ()
    between = f" between {groups[0]} and {groups[1]}" if len(groups) == 2 else ""
    # The step's own headline may say so already ("No difference between the groups passes"): its largest is then
    # named after it.
    most = _tidy(found["strong"])
    if most.startswith("No "):
        named = re.search(r"The largest: (.+?)(?: \(|[.;] |\.?$)", _tidy(found.get("rest") or ""))
        most = named.group(1) if named else ""
    chance = found.get("chance") or {}
    title = f"No clear difference{between}" if not chance else \
        "No pair of cell types is closer or farther apart than chance" if chance.get("way") == "distance" else \
        "No pair of cell types stands out from chance"
    return {"title": title, "detail": f"The largest: {most}." if most else "", "way": None, "stat": None}


def _as_asked(claim, found) -> dict:
    """What a step answered by the one test written down for it, when its table, corrected for every row, shows none."""
    return {"title": str(claim["text"]).rstrip("."), "detail": f"Asked before the run. {_tidy(found['strong'])}.",
            "way": None, "stat": None}


def _said(tool, body, trend) -> list:
    """The rows of one step's result that stand out, each as a title, a line and a number; at most `PER_STEP`."""
    from plexora.plugins.scimap.server import headlines, questions

    if tool == "distance":
        rows, kept, seen = _distances(body), [], set()
        for row in sorted(rows, key=lambda r: -abs(r["effect"])):
            same = frozenset(row["names"])
            if same not in seen and _stands_out(row, trend):
                seen.add(same)
                kept.append(_nearest(row, "image"))
        # The closest first: which cells are near each other is what the step was run for.
        return sorted(kept, key=lambda s: s["way"] != "up")[:PER_STEP]
    try:
        rows = questions.tested_rows(tool, body)
    except (KeyError, TypeError, ValueError, IndexError):
        rows = []
    unit = str((rows[0].get("unit") if rows else None) or "image").replace("_", " ")
    kept, seen = [], set()
    rows = [{**r, "tests": len(rows)} for r in rows]
    for row in sorted(rows, key=lambda r: -abs(r.get("effect") or 0)):
        if not _stands_out(row, trend):
            continue
        names = row.get("names")
        if names and len(names) == 2 and row.get("of") == "chance":
            same = frozenset(names)
            if same in seen:
                continue
            seen.add(same)
            kept.append((not headlines.two_types(*names), _pair(row, unit)))
        elif (said := _between(row)) is not None:
            kept.append((False, said))
    # Two different cell types say more than one type beside itself, and who sits together more than who keeps apart
    # (a nest keeps every other type out): those first, the one furthest apart last.
    said = [s for _, s in sorted(kept, key=lambda k: (k[0], bool(k[1].get("pair")) and k[1]["way"] != "up"))]
    apart = next((s for s in said if s.get("pair") and s["way"] != "up"), None)
    if apart is None or apart in said[:PER_STEP]:
        return said[:PER_STEP]
    return [*said[:PER_STEP - 1], apart]


def line(tool, body, caution=None) -> str | None:
    """What one step found, in a line or two; None where its own headline says it as well. `caution` is what the design
    of the samples leaves open (`designcheck.could_be`)."""
    from plexora.plugins.scimap.server import agentsteps, questions

    contract = body.get("contract") if isinstance(body.get("contract"), dict) else {}
    few = bool(agentsteps._few(body))  # noqa: SLF001
    kept = _said(tool, body, few)
    if kept:
        said = kept[0]
    elif (contract.get("tested") or questions._tests_alone(tool)) and contract.get("passing") == 0 and not few:  # noqa: SLF001
        said = _nothing_clear({**(body.get("headline") or {}), "groups": contract.get("groups")})
        caution = None
    else:
        said = _described(tool, body)
    return " ".join(filter(None, [said["title"] + ".", said["detail"], caution])) if said else None


def highlights(notebook_id, shown=None, found=None) -> list:
    """What the finished steps found, one record per thing worth reading:
    `{id, cell_id, number, step, tool, theme, title, detail, stat, way, strength, over, outdated, by, pair,
    questions, hypotheses}`."""
    from plexora.plugins.scimap.server import designcheck, notebooks, questions, store, tools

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
        kept = _said(cell["tool"], body, f["strength"] == "trend")
        # The column the groups are of: Compare groups' own, Association's outcome, Survival's groups.
        given = (run.get("effective") or {}).get("inputs") or {}
        by = given.get(tools._COMPARED_BY.get(cell["tool"], "by")) or given.get("by")  # noqa: SLF001
        caution = designcheck.could_be(shown["notebook"], by) if kept and cell["tool"] in COMPARES else None
        if caution:
            kept = [{**said, "detail": f"{said['detail']} {caution}", "caution": caution} for said in kept]
        mine = []
        # Nothing passed, or (pairs against chance) none that did is large enough to lead with.
        seen = (f.get("chance") or {}).get("seen")
        unclear = ("clear" in f or bool(f.get("chance"))) and not kept and not seen
        if unclear:
            settled = next((c for c in f["hypotheses"] if c.get("tone") == "good"), None)
            kept, unclear = [_as_asked(settled, f) if settled else _nothing_clear(f)], not settled
        for i, said in enumerate(kept or [(_seen(f) if seen else None) or _described(cell["tool"], body) or _headline(f)]):
            if f.get("on"):    # computed on part of the cells: said with it, so two steps on different cells are not read as one
                said = {**said, "detail": " ".join(filter(None, (said.get("detail"), f["on"])))}
            mine.append({"id": f"{f['cell_id']}:{i}", "cell_id": f["cell_id"], "number": f["number"], "step": f["name"],
                         "tool": cell["tool"], "theme": _THEME.get(cell["tool"], "other"), "pair": None, "groups": None,
                         **said,
                         **({"clear": False} if unclear else {}),
                         **{k: f[k] for k in ("strength", "over", "outdated", "by", "questions")},
                         **({"chance": f["chance"]} if f.get("chance") else {}),
                         **({"on": f["on"]} if f.get("on") else {}), "hypotheses": []})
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
    cautions = [h["caution"] for h in best if h.get("caution")]
    # The page's word for what a leading finding was asked to show, where that word does not hold or something was
    # noticed beside it: the lines above are the steps' own, and never say more than the page does.
    less = [c for h in best for c in h.get("hypotheses") or () if c.get("tone") != "good" or c.get("mark")]
    if less:
        # With a rival that does not hold, the hypothesis it stood against is said first, whatever its word: "the same in
        # both groups: against" alone does not say what was found.
        told = [c for h in best if any(c in less for c in h.get("hypotheses") or ())
                for c in sorted(h["hypotheses"], key=lambda c: c.get("role") == "rival")
                if c in less or c.get("role") == "main"]
        note = " ".join(dict.fromkeys(
            f"{c['text'].rstrip('.')}: {c['page'].lower()}" + (f", {c['mark']['word'].lower()}. {c['mark']['text']}" if c.get("mark") else ".")
            for c in told[:2]))
    elif cautions:
        note = cautions[0]
    elif trends and not any(h["strength"] == "tested" for h in found):
        over = f" over {trends[0]['over']}" if trends[0]["over"] else ""
        note = f"No test ran: {len(trends)} of {len(found)} {'are trends' if len(found) > 1 else 'is a trend'}{over}."
    elif all(h["strength"] == "described" for h in found):
        note = f"No test ran: {len(found)} described."
    return {"text": text, "note": note, "by": "steps"}


def numbers(text) -> set:
    """The figures in a text, as written: what a summary may repeat and nothing else."""
    return {n.rstrip(".,").replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", str(text or ""))}


#: What a digest holds at most, however large the notebook: its size is what a round of ideas costs.
DIGEST = {"found": 14, "asked": 6, "types": 30, "markers": 60}


def digest(notebook_id, shown, found, asked=None, tools=None, words=None) -> str:
    """The notebook in a few lines: its data and samples, what it found (each line an id: `found` is read in the
    order given), what was asked, and what could be run. Bounded (`DIGEST`): a cohort of hundreds of samples and a
    notebook of four images cost the same to think about.

    What was asked is listed with its hypotheses and their verdicts, never with an answer's prose: an answer is a
    reading of the findings, and a reading handed back as a finding would be read twice.

    `words`: each finding's line as the page says it, by its id, its size in words picked by code (`cards.said`)."""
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
                     f"{h['title']}. {h['detail']}"
                     + (f" In words: {words[h['id']]}" if (words or {}).get(h["id"]) else ""))
    for q in ((asked or {}).get("questions") or [])[-DIGEST["asked"]:]:
        said = "; ".join(f"{x['text']} ({x['word'].lower()}" + (f"; noticed: {x['mark']['text']}" if x.get("mark") else "") + ")"
                         for x in q["hypotheses"])
        lines.append(f"ASKED: {q['text']}" + (f" -- hypotheses: {said}" if said else ""))
    if tools:
        lines.append("CAN RUN HERE (id: what it answers):")
        lines += [f"{t['id']}: {t['ask']}" for t in tools]
    return "\n".join(lines)
