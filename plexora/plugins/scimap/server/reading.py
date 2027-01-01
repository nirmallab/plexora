"""How to read this: reading help for each view, and one interpretation line per step (proposal C7).

The words live in `guides/reading/<family>.yaml`, one file per view family
(`views.FAMILY`), seeded from the biologist review's drafts. Each view has a
question, patterns ("you see" -> "may mean" / "or"), what it cannot
conclude, common mistakes and what to look at next. What a plot shows is
labelled Observed; a reading of it is labelled Hypothesis. The page shows it
in the plot sidebar, beside the plot and never over it (PR-7,
BEGINNER-R4-13).

`line()` is the one interpretation line on a step's result: the family's
`line`, filled with the result's own count of groups where it names one. It
is always a hypothesis. Words such as `{feature}` are the lexicon's, filled
for the data's mode.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

import yaml

READING_DIR = Path(__file__).resolve().parent.parent / "guides" / "reading"

#: Which fields describe the plot and which read it.
OBSERVED = ("question", "see", "cannot_conclude", "mistakes", "next")
HYPOTHESIS = ("may_mean", "or")


@lru_cache(maxsize=None)
def load(family) -> dict:
    """The family's reading file, or {} when there is none."""
    if not family or "/" in str(family) or "\\" in str(family):
        return {}
    path = READING_DIR / f"{family}.yaml"
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    return data if isinstance(data, dict) else {}


#: Families whose step is there only with a SCIMAP Pro that has its function (outlinestep.py).
WITH_FUNCTION = {"outline"}


def families() -> list[str]:
    from plexora.plugins.scimap.server import views

    return sorted(p.stem for p in READING_DIR.glob("*.yaml")
                  if p.stem not in WITH_FUNCTION or p.stem in views.CATALOGUE) if READING_DIR.is_dir() else []


def family_of(tool_id) -> str | None:
    from plexora.plugins.scimap.server import views

    return views.FAMILY.get(tool_id)


#: Units an entry may hold its own words for (`px:`): what it says on pixel coordinates replaces the
#: same fields (BIOLOGIST-R5-03: no µm sentence on px data).
UNITS = ("px", "µm")


def tool_entry(family, tool_id) -> dict:
    """A tool's own words within its family (`tools.<tool>`: its `line`, and `patterns` put first on the views
    named in `first_on`), or {} (WP36: Cell types from gates reads the groups views with its own line)."""
    found = (load(family).get("tools") or {}).get(tool_id) if tool_id else None
    return found if isinstance(found, dict) else {}


#: The Similarity view's options (owner, 2026-12-06), by `(compare, basis)`: each has its own entry under the
#: view's `options` in composition.yaml. Either Compare by marker profile reads the one profile entry.
SIMILARITY_OPTIONS = {("samples", "shares"): "samples", ("kinds", "shares"): "kinds",
                      ("samples", "markers"): "profile", ("kinds", "markers"): "profile"}


def with_options(entry, option=None) -> dict:
    """A view entry with `options` (one per choice of a view's control): the chosen option's words over the
    view's own, or with none chosen every option's patterns, each led by its title, under the view's own
    question and note. `options` stays, so a page can show one option alone. An entry without options as it is."""
    options = entry.get("options")
    if not isinstance(options, dict) or not options:
        return entry
    base = {k: v for k, v in entry.items() if k != "options"}
    if option in options and isinstance(options[option], dict):
        return {**base, **{k: v for k, v in options[option].items() if k != "title"}}
    patterns = []
    for found in options.values():
        title = str((found or {}).get("title") or "").strip()
        for p in (found or {}).get("patterns") or []:
            see = str(p.get("see") or "")
            if see[1:2].islower():
                see = see[:1].lower() + see[1:]  # "Images by composition: images cluster by condition."
            patterns.append({**p, "see": f"{title}: {see}" if title and see else p.get("see")})
    return {**base, "patterns": patterns, "options": options}


def for_view(family, view_id, mode=None, unit=None, tool=None, option=None) -> dict | None:
    """One view's reading help with the words filled for `mode`, or None. On
    data whose coordinates are in `unit` ("px" or "µm"), the entry's own
    words for that unit replace the general ones. `tool`'s own patterns go
    first on the views it names. `option` picks one of a view's `options`
    (`SIMILARITY_OPTIONS`); without it every option shows, each titled."""
    from plexora.plugins.scimap.server import lexicon

    entry = (load(family).get("views") or {}).get(view_id)
    if not isinstance(entry, dict):
        return None
    entry = with_options(entry, option)
    own = entry.get(unit) if unit in UNITS else None
    entry = {k: v for k, v in entry.items() if k not in UNITS}
    if isinstance(own, dict):
        entry.update(own)
    extra = tool_entry(family, tool)
    if view_id in (extra.get("first_on") or ()) and extra.get("patterns"):
        entry["patterns"] = [*extra["patterns"], *(entry.get("patterns") or [])]
    return lexicon.fill_all(entry, mode)


def decorate(catalogue, tool_id, mode=None, unit=None):
    """`catalogue` (views.catalogue) with each view's `how_to_read` and the
    catalogue's `family`. A new dict: the cached body is never changed."""
    if not isinstance(catalogue, dict):
        return catalogue
    family = family_of(tool_id)
    views = []
    for view in catalogue.get("views") or []:
        found = for_view(family, view.get("id"), mode, unit, tool=tool_id)
        views.append({**view, "how_to_read": found} if found else dict(view))
    return {**catalogue, "views": views, "family": family}


def line(tool_id, body, mode=None) -> dict | None:
    """The step's one interpretation line, `{kind: "hypothesis", text}`, or
    None. A line that names the number of groups needs the result's groups."""
    from plexora.plugins.scimap.server import lexicon

    family = family_of(tool_id)
    template = tool_entry(family, tool_id).get("line") or load(family).get("line")
    if not isinstance(template, str) or not template.strip():
        return None
    if "{n}" in template:
        groups = [g for g in (body or {}).get("groups") or [] if isinstance(g, dict)]
        if len(groups) < 2:
            return None
        template = template.replace("{n}", str(len(groups)))
    return {"kind": "hypothesis", "text": lexicon.fill(template, mode)}


def look_next(tool_id, mode=None) -> str | None:
    """The step's next experiment (BIOLOGIST-12), the family's `look_next`,
    filled for `mode`: what the guided analysis's last card lists under
    Look next. None when the family has none."""
    from plexora.plugins.scimap.server import lexicon

    text = load(family_of(tool_id)).get("look_next")
    if not isinstance(text, str) or not text.strip():
        return None
    return lexicon.fill(" ".join(text.split()), mode)


def check(family=None) -> list[str]:
    """Problems in the reading files: an unknown view, a missing question, an
    empty pattern, a view of the catalogue without help. [] when sound."""
    from plexora.plugins.scimap.server import views

    problems = []
    for fam in [family] if family else families():
        data = load(fam)
        offered = {v.id for v in views.CATALOGUE.get(fam, ())}
        if data.get("family") != fam:
            problems.append(f"{fam}: family is {data.get('family')!r}")
        # `line: null`, written out: a family whose results are too unlike each other for one reading.
        if not ("line" in data and data["line"] is None) and not str(data.get("line") or "").startswith("Could mean"):
            problems.append(f"{fam}: no 'Could mean' line")
        if not isinstance(data.get("look_next"), str) or not data["look_next"].strip():
            problems.append(f"{fam}: no look_next")
        for view_id, entry in (data.get("views") or {}).items():
            if view_id not in offered:
                problems.append(f"{fam}/{view_id}: not a view of this family")
            if not (entry or {}).get("question"):
                problems.append(f"{fam}/{view_id}: no question")
            for i, p in enumerate((entry or {}).get("patterns") or []):
                if not (p.get("see") and p.get("may_mean")):
                    problems.append(f"{fam}/{view_id}: pattern {i} lacks see or may_mean")
            for name, option in ((entry or {}).get("options") or {}).items():
                if fam == "composition" and view_id == "similarity" and name not in SIMILARITY_OPTIONS.values():
                    problems.append(f"{fam}/{view_id}/{name}: not an option of this view")
                if not (option or {}).get("title") or not (option or {}).get("question"):
                    problems.append(f"{fam}/{view_id}/{name}: no title or question")
                if not (option or {}).get("patterns"):
                    problems.append(f"{fam}/{view_id}/{name}: no patterns")
                for i, p in enumerate((option or {}).get("patterns") or []):
                    if not (p.get("see") and p.get("may_mean")):
                        problems.append(f"{fam}/{view_id}/{name}: pattern {i} lacks see or may_mean")
            if fam == "composition" and view_id == "similarity":
                missing = set(SIMILARITY_OPTIONS.values()) - set((entry or {}).get("options") or {})
                problems += [f"{fam}/{view_id}/{name}: no reading help" for name in sorted(missing)]
        for view_id in offered - set(data.get("views") or {}):
            problems.append(f"{fam}/{view_id}: no reading help")
        for tool_id, extra in (data.get("tools") or {}).items():
            if extra.get("line") and not str(extra["line"]).startswith("Could mean"):
                problems.append(f"{fam}/{tool_id}: its line is not a 'Could mean' line")
            for view_id in extra.get("first_on") or ():
                if view_id not in offered:
                    problems.append(f"{fam}/{tool_id}: {view_id} is not a view of this family")
            for i, p in enumerate(extra.get("patterns") or []):
                if not (p.get("see") and p.get("may_mean")):
                    problems.append(f"{fam}/{tool_id}: pattern {i} lacks see or may_mean")
    return problems


# -- In your result (WP19) ------------------------------------------------------
#
# Three to five short sentences read from the numbers behind the plot on screen,
# by fixed templates (no AI): the group, the marker and the number, in plain
# words. Each is tagged `computed` (what the numbers say) or `hypothesis` (what
# it could mean). They follow the view, the image and the top-N choice: `opts`
# are the panel's settings and `entry["shows"]` what the drawn figure holds.
# The technical name of a measure goes in `tip`, never in the sentence
# (JARGON). WP10's rules hold: p only when the test can reach alpha, the unit,
# proximity is not signalling, hand-drawn groups describe only, tiny groups are
# called out. `target` names what the sentence is about on the plot (raw
# labels): `{group, marker, pair, image}`; hovering a sentence highlights it.

#: Words never written in a sentence (they may sit in its tip).
JARGON = ("z-score", "zscore", "log ratio", "log2", "log fold", "logfc", "auroc", "adjusted rand", " ari ",
          "moran", "geary", "silhouette", "pseudocount", "hodges", "permutation", "p-value", "pval")
#: At most this many sentences.
MOST = 5
#: Fewer cells than this in a group: too few to read on their own (headlines.KIND_FLOOR's cells).
TINY = 50
#: A ratio to chance under 1.1x either way is not named as closer or farther (log2 1.1).
CLEAR = math.log2(1.1)
_NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")
_CLUSTERS = re.compile(r"leiden|louvain|kmeans|phenograph|cluster", re.I)
_DOMAINS = re.compile(r"neighbou?rhood|domain|^nbh|_nbh", re.I)


def _said(kind, text, tip=None, **target) -> dict:
    out = {"kind": kind, "text": " ".join(str(text).split())}
    if tip:
        out["tip"] = " ".join(str(tip).split())
    found = {k: v for k, v in target.items() if v not in (None, "", [])}
    if found:
        out["target"] = found
    return out


def _fact(text, tip=None, **target) -> dict:
    return _said("computed", text, tip, **target)


def _could(text, tip=None, **target) -> dict:
    return _said("hypothesis", text, tip, **target)


def _cap(text) -> str:
    """Capitalised when it starts with a plain word ("cluster 3"), never a label as written ("tonsil_LSP1")."""
    first = text.split(" ", 1)[0] if text else ""
    return text[:1].upper() + text[1:] if first.isalpha() and first.islower() else text


def _int(n) -> str:
    try:
        return f"{int(round(float(n))):,}"
    except (TypeError, ValueError):
        return str(n)


def _pct(v) -> str:
    """A percent as a person reads it: 31%, 4.2%, <0.1%."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "–"
    if v != v:
        return "–"
    if 0 < v < 0.1:
        return "<0.1%"
    return f"{v:.0f}%" if v >= 10 else f"{v:.1f}%"


def _val(v) -> str:
    """A mean or a distance with the digits that matter."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "–"
    a = abs(v)
    return f"{v:,.0f}" if a >= 100 else f"{v:.1f}" if a >= 10 else f"{v:.2f}"


def _mult(ratio) -> str:
    """A ratio (>= 1) as "1.8x"; under 1.1 with two decimals, so 1.04 does not read "1.0x more"."""
    if ratio < 1.1:
        return f"{ratio:.2f}x"
    return f"{ratio:.1f}x" if ratio < 10 else f"{ratio:,.0f}x"


def _passes(hits, n, alpha=0.05) -> str:
    """How many of the tests pass, as the headline says it; with none, the words before "an adjusted p below 0.05"."""
    from plexora.plugins.scimap.server import headlines

    return (headlines.some_pass(hits, n, alpha=alpha) if hits else headlines.none_pass(n)).strip()


def _times(log2) -> str:
    """A log2 ratio as a plain multiple, as the headline says it (`headlines.times`): "1.3x", "0.77x". A ratio
    under 1 is said this way, never as "1.3x less" (which reads as a negative count)."""
    from plexora.plugins.scimap.server import headlines

    return headlines.times(log2)


def _fold(log2) -> tuple[str, str]:
    """A log2 ratio as ("1.8x", "more") or ("2.5x", "less")."""
    return (_mult(2.0 ** log2), "more") if log2 >= 0 else (_mult(2.0 ** -log2), "less")


def _finite(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _bare(name) -> str:
    """A plot label without its "(n=...)" suffix."""
    return re.sub(r"\s*\(n\s*=\s*[\d,]+\)\s*$", "", str(name))


def _group_word(tool_id, column=None) -> str:
    if tool_id in ("neighborhoods",) or (column and _DOMAINS.search(str(column))):
        return "neighborhood"
    if tool_id == "cluster" or (column and _CLUSTERS.search(str(column))):
        return "cluster"
    return "group"


def _namer(tool_id, column=None):
    word = _group_word(tool_id, column)
    if word == "group" and column:
        from plexora.plugins.scimap.server import headlines

        if headlines._name_base(column):  # noqa: SLF001 -- a step's own column: "cell type 3", "aggregates 2"
            word = headlines.column_word(column)

    def name(g):
        g = str(g)
        return f"{word} {g}" if _NUMERIC.match(g) else g
    return name


def _labels_namer(tool_id, body):
    """`_namer` for the cell labels a spatial or statistics result is about (`results.summarize` keeps their
    column as `label_column`), so its sentences say "cluster 7", never a bare "7"."""
    body = body or {}
    column = body.get("label_column") or body.get("column") or (body.get("label_basis") or {}).get("column")
    return _namer(tool_id if tool_id in ("cluster", "neighborhoods") else "", column)


def _and(items) -> str:
    items = [str(i) for i in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1] if items else ""


def _words(mode):
    from plexora.plugins.scimap.server import lexicon

    return lexicon.words(mode)


def _shown(opts, entry, key) -> list:
    """What the panel shows of `key` (groups, markers, images), or [] for all."""
    found = (opts or {}).get(key)
    if not found:
        found = ((entry or {}).get("shows") or {}).get(key)
    if isinstance(found, str):
        found = [found]
    return [str(v) for v in found or []]


def _image_of(opts, entry) -> str | None:
    """The one image the panel shows, or None."""
    one = (opts or {}).get("image")
    if one:
        return str(one)
    many = _shown(opts, entry, "images")
    return many[0] if len(many) == 1 else None


def _unit(body, mode) -> dict | None:
    """The unit in words (WP10): hand-drawn groups describe; cells are never replicates."""
    unit = (body or {}).get("unit") or {}
    w = _words(mode)
    if unit.get("hand") or ((body or {}).get("contract") or {}).get("drawn_by_hand"):
        return _fact("Groups drawn by hand: this describes them and tests nothing.",
                     tip=unit.get("text"))
    n = unit.get("n_images")
    if unit.get("describes") and n:
        sample = w["sample"] + ("s" if n != 1 else "")
        return _fact(f"This describes {_int(n)} {sample}; it is not a test across {w['sample']}s.",
                     tip=unit.get("text"))
    return None


def _tiny(groups, name, w) -> dict | None:
    small = [g for g in groups or [] if isinstance(g, dict) and int(g.get("count") or 0) < TINY]
    if not small:
        return None
    if len(small) == 1:
        g = small[0]
        n = int(g.get("count") or 0)
        return _fact(f"{_cap(name(g['id']))} has only {_int(n)} {w['unit'] if n == 1 else w['units']}: too few "
                     "to read on its own.", group=str(g["id"]))
    names = _and([name(g["id"]) for g in small[:3]] + ([f"{len(small) - 3} more"] if len(small) > 3 else []))
    return _fact(f"{len(small)} groups hold fewer than {TINY} {w['units']} each ({names}): read them with care.")


def _fit(facts, caveats=(), could=None) -> list[dict]:
    """At most MOST sentences: the facts first (at least two kept), then the caveats, then what it could mean."""
    facts = [f for f in facts if f]
    caveats = [c for c in caveats if c]
    tail = [could] if could else []
    room = MOST - len(tail)
    keep_facts = facts[:max(2, room - len(caveats))]
    out = keep_facts + caveats[:max(0, room - len(keep_facts))] + tail
    return out[:MOST]


# -- per family ------------------------------------------------------------------


def _groups_frame(body, opts, entry):
    """(group ids, counts, markers, means, scaled) restricted to what the plot shows."""
    groups = [g for g in body.get("groups") or [] if isinstance(g, dict)]
    heat = body.get("heat") or {}
    markers = [str(m) for m in heat.get("markers") or []]
    means = heat.get("means") or []
    scaled = heat.get("scaled") or means
    ids = [str(g["id"]) for g in groups]
    want_g = set(_shown(opts, entry, "groups"))
    want_m = set(_shown(opts, entry, "markers"))
    rows = [i for i, g in enumerate(ids) if (not want_g or g in want_g) and i < len(means)]
    cols = [j for j, m in enumerate(markers) if not want_m or m in want_m]
    return groups, ids, markers, means, scaled, rows, cols


def _highest(body, opts, entry, name, w, most=3) -> list[dict]:
    """"CD20 is highest in cluster 3: 2.41 on average, against 0.62 in the other groups." For the markers that
    set one group apart the most, each in a different group where it can be."""
    groups, ids, markers, means, scaled, rows, cols = _groups_frame(body, opts, entry)
    if len(rows) < 2 or not cols:
        return []
    counts = {i: max(1, int(groups[i].get("count") or 0)) for i in rows}
    found = []
    for j in cols:
        vals = [(i, _finite(means[i][j]), _finite(scaled[i][j])) for i in rows]
        vals = [v for v in vals if v[1] is not None and v[2] is not None]
        if len(vals) < 2:
            continue
        best = max(vals, key=lambda v: v[2])
        rest = [v for v in vals if v[0] != best[0]]
        rest_mean = sum(v[1] * counts[v[0]] for v in rest) / sum(counts[v[0]] for v in rest)
        spread = best[2] - sorted(v[2] for v in vals)[len(vals) // 2]
        found.append((spread, j, best[0], best[1], rest_mean))
    found.sort(key=lambda f: -f[0])
    picked, used = [], set()
    for f in found:
        if f[2] not in used:
            picked.append(f)
            used.add(f[2])
        if len(picked) == most:
            break
    for f in found:
        if len(picked) >= most:
            break
        if f not in picked:
            picked.append(f)
    heat = body.get("heat") or {}
    # The layer read, in the plot note's words ("the log layer (log1p values)"), never "the layer X".
    reads = heat.get("reads") or ("the main matrix" if (heat.get("layer") or "X") == "X" else f"the {heat['layer']} layer")
    tip = (f"Mean of {reads} in each group; the heatmap colors are each {w['feature']}'s means scaled "
           "across groups (z-score of the group mean).")
    return [_fact(f"{markers[j]} is highest in {name(ids[i])}: {_val(m)} on average, against {_val(r)} in the "
                  f"other groups.", tip=tip, group=ids[i], marker=markers[j])
            for _, j, i, m, r in picked]


def _sizes(body, opts, entry, name, w) -> list[dict]:
    groups = [g for g in body.get("groups") or [] if isinstance(g, dict)]
    want = set(_shown(opts, entry, "groups"))
    groups = [g for g in groups if not want or str(g["id"]) in want]
    if not groups:
        return []
    big = max(groups, key=lambda g: g.get("count") or 0)
    small = min(groups, key=lambda g: g.get("count") or 0)
    out = [_fact(f"{_cap(name(big['id']))} is the largest: {_int(big['count'])} {w['units']} "
                 f"({_pct(big.get('pct'))}).", group=str(big["id"]))]
    if small is not big:
        out.append(_fact(f"{_cap(name(small['id']))} is the smallest: {_int(small['count'])} "
                         f"{w['unit'] if small['count'] == 1 else w['units']} ({_pct(small.get('pct'))}).",
                         group=str(small["id"])))
    if len(groups) >= 4:
        top = sorted(groups, key=lambda g: -(g.get("count") or 0))[:3]
        share = sum(float(g.get("pct") or 0) for g in top)
        out.append(_fact(f"The 3 largest of {len(groups)} groups hold {_pct(share)} of the {w['units']}."))
    return out


def _gate_rows(entry, name, w) -> list[dict]:
    """The % above each gate table: the group with the most cells above each marker's gate."""
    table = (entry or {}).get("table") or {}
    columns = [c.get("key") for c in table.get("columns") or []]
    rows = table.get("rows") or []
    if len(columns) < 3 or not rows:
        return []
    by = {}
    for row in rows:
        for k, marker in enumerate(columns[2:], start=2):
            v = _finite(row[k]) if k < len(row) else None
            if v is not None:
                by.setdefault(marker, {}).setdefault(str(row[1]), []).append(v)
    best = []
    for marker, groups in by.items():
        means = {g: sum(v) / len(v) for g, v in groups.items()}
        g = max(means, key=means.get)
        best.append((means[g], marker, g))
    best.sort(reverse=True)
    return [_fact(f"{_pct(v)} of {name(g)}'s {w['units']} are above the {m} gate, the most of any group.",
                  group=g, marker=m) for v, m, g in best[:3]]


def _groups(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    name = _namer(tool_id, body.get("column"))
    groups = body.get("groups") or []
    if view_id == "above_gate":
        facts = _gate_rows(entry, name, w)
    elif view_id in ("sizes", "tissue"):
        facts = _sizes(body, opts, entry, name, w)
    else:
        facts = _highest(body, opts, entry, name, w) or _sizes(body, opts, entry, name, w)
    if view_id == "tissue" and _image_of(opts, entry):
        facts.insert(1, _fact(f"The map shows {_image_of(opts, entry)}; the counts are over every {w['sample']}.",
                           image=_image_of(opts, entry)))
    lead = next((f["target"] for f in facts if (f.get("target") or {}).get("group")), {})
    g, m = lead.get("group"), lead.get("marker")
    if tool_id == "celltypes":
        could = _could(f"If {m} is what defines {name(g)}, the label and the data agree here; a label is only as "
                       "sure as the gates it rests on.", group=g, marker=m) if g and m else \
            _could("A label is only as sure as the gates it rests on; check a few cells of each type in the viewer.")
    elif tool_id == "expression":
        could = _could(f"{_cap(name(g))} may differ from the rest in {m}; a mean can also move with a few very "
                       "bright cells.", group=g, marker=m) if g and m else None
    elif g and m:
        could = _could(f"{_cap(name(g))} may be a cell type marked by {m}; check those {w['units']} on the tissue "
                       "before naming it.", group=g, marker=m)
    elif g:
        could = _could(f"A large group such as {name(g)} may be a common cell type here; group sizes also follow "
                       "where the tissue was cut.", group=g)
    else:
        could = None
    return _fit(facts, [_tiny(groups, name, w), _unit(body, mode)], could)


#: Below this (either sign), a correlation between two features is too weak to name a pair by.
WEAK_CORRELATION = 0.2


def _correlation(entry, w) -> list[dict]:
    """The correlation view: the most and least correlated pair of features in the drawn matrix."""
    fig = (entry or {}).get("figure") or {}
    trace = next((t for t in fig.get("data") or [] if t.get("type") == "heatmap"), None)
    if not trace:
        return []
    from plexora.plugins.scimap.server import figures

    try:
        z = figures._decode(trace.get("z"))  # noqa: SLF001
        xs, ys = [_bare(x) for x in trace.get("x") or []], [_bare(y) for y in trace.get("y") or []]
        cells = [(float(z[i][j]), ys[i], xs[j]) for i in range(len(ys)) for j in range(len(xs))
                 if ys[i] != xs[j] and _finite(z[i][j]) is not None]
    except Exception:  # noqa: BLE001 -- a figure we cannot read says nothing, never fails the page
        return []
    if not cells:
        return []
    hi, lo = max(cells), min(cells)
    if hi[0] < WEAK_CORRELATION and lo[0] > -WEAK_CORRELATION:
        # Nothing to single out: saying a pair "rises and falls together the most" at 0.01 reads as a finding.
        return [_fact(f"No two {w.get('features') or 'markers'} rise and fall together: every correlation is "
                      f"between {lo[0]:.2f} and {hi[0]:.2f}.")]
    out = [_fact(f"{hi[1]} and {hi[2]} rise and fall together the most (correlation {hi[0]:.2f}).",
                 pair=[hi[1], hi[2]])]
    if lo[0] < 0:
        out.append(_fact(f"{lo[1]} and {lo[2]} go most in opposite directions ({lo[0]:.2f}).", pair=[lo[1], lo[2]]))
    return out


def _expression(tool_id, view_id, body, opts, entry, mode):
    if view_id in ("volcano", "table", "contrast", "patients") and body.get("compared"):
        # Two values compared (sp.roiPseudobulkDE): read as Expression between ROIs reads its table.
        return _regions("region_expression", view_id, body, opts, entry, mode)
    if (entry or {}).get("sampled"):
        return _sample_means(entry, _words(mode))
    if view_id == "correlation":
        w = _words(mode)
        facts = _correlation(entry, w)
        if facts:
            pair = (facts[0].get("target") or {}).get("pair")
            could = _could(f"{pair[0]} and {pair[1]} may mark the same {w['units']}; a shared background or "
                           "spillover moves them together too.", pair=pair) if pair else None
            return _fit(facts, [_unit(body, mode)], could)
    return _groups(tool_id, view_id, body, opts, entry, mode)


def _embedding(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    color = body.get("color")
    facts = []
    if body.get("n_total"):
        from plexora.plugins.scimap.server import headlines

        # The column in words ("clusters"), never its key ("leiden_r0p6_harmony_imageid").
        facts.append(_fact(f"{_int(body['n_total'])} {w['units']} are drawn" +
                           (f", colored by {headlines.column_title(color)}." if color else ".")))
    groups = body.get("color_groups") or []
    if groups:
        name = _namer("", color)
        facts += _sizes({"groups": groups}, opts, entry, name, w)[:2]
    facts.append(_fact(f"{_cap(w['units'])} close together on the plot have similar {w['features']}; the "
                       "distance between far islands means little."))
    # Nothing here measures which group forms an island: the line names none (it named the largest group, "such
    # as cluster 8", as if that one stood apart).
    could = _could("Islands on the plot may be distinct cell types; Find markers says what sets them apart.")
    return _fit(facts, [], could)


def _graph(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    if (entry or {}).get("explained"):
        return _explained(entry["explained"], w)
    facts = []
    if body.get("n_comps"):
        genes = str(body.get("genes") or "every gene").replace("every gene", "every " + w["feature"]).replace(
            "genes", w["features"])
        facts.append(_fact(f"{_int(body['n_comps'])} components summarize {genes}"
                           f", from the {body.get('layer') or 'X'} layer.",
                           tip="Principal component analysis (PCA)."))
    if body.get("k"):
        facts.append(_fact(f"Each {w['unit']} is linked to its {_int(body['k'])} nearest neighbors in them; "
                           "Clustering and UMAP read these links."))
    facts.append(_fact(f"The plot shows the first two components: {w['units']} far apart there differ most."))
    could = _could(f"Groups that overlap here may still differ in later components; Clustering looks at all of "
                   "them.")
    return _fit(facts, [], could)


def _explained(f, w):
    """What each component explains: where it levels off, and one that is only how much was read of a cell."""
    facts = [_fact(f"{_int(f['n'])} components hold {f['kept']:.1f}% of the variance: {f['first']:.1f}% in the first, "
                   f"{f['last']:.2f}% in the last.",
                   tip=f"Most of the rest is chance: each {w['unit']} holds few counts of each {w['feature']}.")]
    could, found = None, f.get("follows")
    if found and abs(found["r"]) >= 0.7:
        facts.append(_fact(f"Component {found['component']} follows the counts per {w['unit']}: {abs(found['r']):.2f} on a "
                           "scale from 0 to 1.", tip="Rank correlation."))
        could = _could(f"{_cap(w['units'])} may be set apart by how much was read of them. Try another total in Normalize.")
    return _fit(facts, [_fact("Keep enough that the bars have levelled off; a few more change little.")], could)


def _batch(tool_id, view_id, body, opts, entry, mode):
    """Batch correction: the mixing before and after, from SCIMAP Pro's tables, and cell types when labelled."""
    from plexora.plugins.scimap.server import headlines

    w = _words(mode)
    rows = {r.get("metric"): r for r in body.get("metrics") or ()}
    facts = []
    mixing, against, own = (rows.get(k) or {} for k in ("iLISI", "batchMixing", "ownLabel"))
    if against.get("before") is not None and against.get("after") is not None:
        many = headlines._replicate_word(body.get("batch"), w["sample"])[1]  # noqa: SLF001
        facts.append(_fact(f"The {many} mixed {100 * against['before']:.0f}% as well as shuffled {many} would before the "
                           f"correction, and {100 * against['after']:.0f}% after.", tip="batchMixing, pp.batchMetrics."))
        mixing = {}
    if mixing.get("before") is not None and mixing.get("after") is not None:
        # The batches in the headline's word ("images" for the image column), not "batches" beside "of 4 images".
        many = headlines._replicate_word(body.get("batch"), w["sample"])[1]  # noqa: SLF001
        facts.append(_fact(f"Each {w['unit']}'s neighbors came from {mixing['before']:.2f} {many} before the "
                           f"correction and {mixing['after']:.2f} after, of {_int(body.get('n_batches') or 0)}.",
                           tip="iLISI, pp.batchMetrics."))
    apart = {} if own.get("before") is not None else rows.get("labelSilhouette") or {}
    if own.get("before") is not None and own.get("after") is not None:
        facts.append(_fact(f"{100 * own['before']:.0f}% of a {w['unit']}'s neighbors were of its own type before, and "
                           f"{100 * own['after']:.0f}% after.", tip="ownLabel, pp.batchMetrics."))
        lost = body.get("lost") or {}
        if lost.get("own"):
            facts.append(_fact(f"{headlines.feature_name(lost['name'])} lost the most: {100 * lost['own'][0]:.0f}% to "
                               f"{100 * lost['own'][1]:.0f}%."))
    if apart.get("before") is not None and apart.get("after") is not None:
        facts.append(_fact(f"Cell types were {apart['before']:.2f} apart before and "
                           f"{apart['after']:.2f} after (1 is fully apart).",
                           tip=f"Label silhouette of {body.get('labels')}." if body.get("labels") else "Label silhouette."))
    if body.get("rep"):
        facts.append(_fact(f"Clustering and UMAP can use {headlines.corrected_words(body.get('method'))}; the marker values "
                           "are unchanged."))
    could = _could(f"{w['sample'].capitalize()}s that still sit apart may differ by biology; a condition that "
                   "differs between batches is removed with them.")
    return _fit(facts, [], could)


def _normalized(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    facts = []
    if body.get("target_sum"):
        facts.append(_fact(f"Each {w['unit']}'s counts were scaled to {_int(body['target_sum'])} and logged, from "
                           f"{body.get('source') or 'X'} into the layer {body.get('layer') or 'log'}."))
    held, carried = (entry or {}).get("counted"), (entry or {}).get("carried")
    if held:
        facts.append(_fact(f"The middle {w['unit']} held {_int(held['middle'])} counts; half of them held "
                           f"{_int(held['p25'])} to {_int(held['p75'])}."))
        if held["n"] > 1:
            facts.append(_fact(f"{held['most'][0]} was read deepest ({_int(held['most'][1])} in its middle {w['unit']}), "
                               f"{held['least'][0]} least ({_int(held['least'][1])})."))
    elif carried:
        most, least = max(carried, key=lambda g: g[1]), min(carried, key=lambda g: g[1])
        facts.append(_fact(f"{most[0]} is in {_pct(most[1])} of {w['units']}" +
                           (f", {least[0]} in {_pct(least[1])}." if least[0] != most[0] else ".")))
    else:
        facts.append(_fact(f"The histograms show each {w['feature']}'s values after this, one {w['unit']} at a time."))
    could = _could(f"Scaling cannot add what was not read: {w['units']} with very few counts stay noisy.")
    return _fit(facts, [], could)


def _composition_rows(body, opts, entry):
    cats = [str(c) for c in body.get("categories") or []]
    images = [str(i) for i in body.get("images") or []]
    pcts = body.get("pcts") or []
    counts = body.get("counts") or []
    want_g = set(_shown(opts, entry, "groups"))
    want_i = set(_shown(opts, entry, "images"))
    one = (opts or {}).get("image")
    if one:
        want_i = {str(one)}
    keep_i = [k for k, i in enumerate(images) if (not want_i or i in want_i) and k < len(pcts)]
    keep_c = [k for k, c in enumerate(cats) if not want_g or c in want_g]
    return cats, images, pcts, counts, keep_i, keep_c


def _composition(tool_id, view_id, body, opts, entry, mode):
    if body.get("regions") is not None and view_id in ("contrast", "patients", "regions", "enrichment", "table"):
        return _regions_across(view_id, body, opts, entry, mode)
    if view_id == "enrichment":
        # Split by ROIs, neighborhoods or aggregates: sp.roiEnrichment's table, read as Cell types by ROI reads it.
        return _regions("region_enrichment", "bars", body.get("enrichment") or {}, opts, entry, mode)
    w = _words(mode)
    if (entry or {}).get("sampled"):
        return _dense(entry, w, mode)
    similar = (entry or {}).get("similar") or {}
    if view_id == "similarity" and similar and (similar.get("compare") != "samples" or similar.get("basis") != "shares"
                                                or similar.get("pooled")):
        # Similarity of kinds, by marker profile, or of pooled samples: read from the drawn matrix. Images by
        # composition reads the shares below, as before.
        return _similarity(body, entry, similar, w)
    if body.get("split"):
        # Split by another column: its values stand where the images stand; the image pickers narrow the plot's
        # images, not these rows.
        body = {**body, "images": list(body.get("rows") or []), "image_groups": {}}
        opts = {k: v for k, v in (opts or {}).items() if k not in ("images", "image")}
        entry = {k: v for k, v in (entry or {}).items() if k != "shows"}
        w = {**w, "sample": body.get("split_noun") or "group"}
    elif (entry or {}).get("pooled") and body.get("counts"):
        body, w = _pooled(body, entry["pooled"]), {**w, "sample": entry["pooled"]["by"]}
        opts = {k: v for k, v in (opts or {}).items() if k not in ("images", "image")}
    if view_id in ("stacked", "grouped", "pies"):
        # Bars and pies share out the kinds shown: with some left out, so do the sentences.
        body, some = _shown_only(body, set(_shown(opts, entry, "groups")))
        w = {**w, "units": f"{w['units']} shown"} if some else w
    name = _namer(tool_id, body.get("column"))
    cats, images, pcts, counts, keep_i, keep_c = _composition_rows(body, opts, entry)
    facts = []
    if not keep_i or not keep_c:
        return []
    sample = w["sample"]
    if len(keep_i) == 1:
        i = keep_i[0]
        where = f" in {images[i]}"
        share = {k: float(pcts[i][k] or 0) for k in keep_c}
        cells = {k: int(counts[i][k] or 0) for k in keep_c} if counts else {}
    else:
        where = ""
        total = [sum(int(counts[i][k] or 0) for i in keep_i) for k in range(len(cats))] if counts else None
        pooled = body.get("pooled_pcts") or []
        if total and sum(total):
            share = {k: 100.0 * total[k] / sum(total[c] for c in range(len(cats))) for k in keep_c}
            cells = {k: total[k] for k in keep_c}
        else:
            share = {k: float(pooled[k]) for k in keep_c if k < len(pooled)}
            cells = {}
    if share:
        big = max(share, key=share.get)
        facts.append(_fact(f"{_cap(name(cats[big]))} is the largest share{where}: {_pct(share[big])} of the "
                           f"{w['units']}" + (f" ({_int(cells[big])})." if big in cells else "."), group=cats[big]))
    if view_id == "similarity" and len(keep_i) >= 3:
        facts += _similar_images(images, pcts, keep_i, keep_c, w, body.get("image_groups") or {}, body.get("by"))
    elif len(keep_i) >= 2:
        spread = []
        for k in keep_c:
            vals = [(float(pcts[i][k] or 0), images[i]) for i in keep_i]
            lo, hi = min(vals), max(vals)
            spread.append((hi[0] - lo[0], k, lo, hi))
        gap, k, lo, hi = max(spread)
        if gap >= 1:
            facts.append(_fact(f"{_cap(name(cats[k]))} varies most between {sample}s: {_pct(lo[0])} in {lo[1]} to "
                               f"{_pct(hi[0])} in {hi[1]}.", group=cats[k], image=hi[1]))
        else:
            facts.append(_fact(f"Every share stays within 1 point from one {sample} to the next."))
        groups = body.get("image_groups") or {}
        by = _condition_gap(cats, images, pcts, keep_i, keep_c, groups)
        if by:
            k, (g1, v1), (g2, v2) = by
            facts.append(_fact(f"{_cap(name(cats[k]))}: {_pct(v1)} of {w['units']} on average in {g1} {sample}s, "
                               f"{_pct(v2)} in {g2}.", tip="Mean of the per-image shares in each group.",
                               group=cats[k]))
    if share and len(share) >= 3:
        small = min(share, key=share.get)
        facts.append(_fact(f"{_cap(name(cats[small]))} is the smallest: {_pct(share[small])}.", group=cats[small]))
    n = len(keep_i)
    caveat = _fact(f"This describes {n} {sample}{'s' if n != 1 else ''}; Compare groups tests a difference.") \
        if n > 1 else _unit(body, mode)
    lead = next((f["target"].get("group") for f in facts[1:] if (f.get("target") or {}).get("group")), None) \
        or (facts[0]["target"].get("group") if facts else None)
    if n == 1 and facts:
        big = facts[0]["target"].get("group")
        could = _could(f"{_cap(name(big))} may be the main cell type of this tissue; one {sample} cannot say how "
                       "typical that is.", group=big)
    else:
        could = _could(f"A change in {name(lead)}'s share may follow the biology, or where each section was cut.",
                       group=lead) if lead else None
    return _fit(facts, [caveat], could)


def _shown_only(body, wanted) -> tuple:
    """`(the composition over the kinds chosen, whether any is left out)`."""
    cats, counts = [str(c) for c in body.get("categories") or []], body.get("counts")
    keep = [k for k, c in enumerate(cats) if c in wanted]
    if not counts or not keep or len(keep) == len(cats):
        return body, False
    rows = [[int(r[k] or 0) for k in keep] for r in counts]
    return {**body, "categories": [cats[k] for k in keep], "counts": rows, "pooled_pcts": None,
            "pcts": [[100.0 * v / max(1, sum(r)) for v in r] for r in rows]}, True


def _pooled(body, pooled) -> dict:
    """A composition's counts with the images of one patient added up."""
    of, rows = pooled["of"], {}
    for image, row in zip(body.get("images") or [], body["counts"]):
        name = str(of.get(str(image), image))
        rows[name] = [int(a or 0) + int(b or 0) for a, b in zip(rows.get(name) or [0] * len(row), row)]
    return {**body, "images": list(rows), "counts": list(rows.values()), "image_groups": {},
            "pcts": [[100.0 * v / max(1, sum(r)) for v in r] for r in rows.values()]}


def _dense(entry, w, mode) -> list:
    """Cells per mm²: read from the bars drawn, so grouped or per patient it says what the plot shows."""
    f = entry["sampled"]
    word, facts = w["sample"] if f["word"] == "image" else f["word"], []
    if f.get("one"):
        facts.append(_fact(f"{_cap(f['one'])} is densest in {f['most'][0]}: {_int(f['most'][1])} per mm². It is thinnest "
                           f"in {f['least'][0]}: {_int(f['least'][1])}.", group=f["one"]))
    elif f.get("most"):
        facts.append(_fact(f"{f['most'][0]} is the most crowded: {_int(f['most'][1])} {w['units']} per mm². "
                           f"{f['least'][0]} is the least: {_int(f['least'][1])}."))
    against = f.get("against")
    if against:
        (a, sa, da), (b, sb, db), kind = against["less"], against["more"], against["kind"]
        facts.append(_fact(f"{_cap(kind)} is a smaller share of {a} than of {b} ({_pct(sa)} against {_pct(sb)}), "
                           f"with more {w['units']} per mm² ({_int(da)} against {_int(db)}).",
                           tip="The two samples where share and density disagree the most.", group=kind))
    could = _could(f"{_cap(against['kind'])} may be no rarer there: the other {w['units']} are more.", group=against["kind"]) \
        if against else None
    return _fit(facts, [_fact(f"This describes {f['n']} {word}s; Compare groups tests a difference.")], could)


def _sample_means(entry, w) -> list:
    """Marker expression's By image: the ends of the marker the images stand by, and an image bright in everything."""
    f, facts = entry["sampled"], []
    cells = f.get("within") or f"all {w['units']}"
    if f.get("lead"):
        m, hi, vhi, lo, vlo = f["lead"]
        facts.append(_fact(f"{m} in {cells} is highest in {hi} ({vhi:.2f} on average), lowest in {lo} ({vlo:.2f}).",
                           marker=m, group=f.get("within")))
    could = None
    if f.get("bright"):
        image, n = f["bright"]
        facts.append(_fact(f"{image} is above the average {w['sample']} in {n} of {f['markers']} markers."))
        could = _could(f"{image} may be stained brighter overall, rather than differ in each marker.")
    return _fit(facts, [_fact(f"This describes {f['n']} {w['sample']}s; Compare groups tests a difference.")], could)


def _similar_images(images, pcts, keep_i, keep_c, w, groups=None, by=None):
    def corr(a, b):
        n = len(a)
        ma, mb = sum(a) / n, sum(b) / n
        sa = math.sqrt(sum((x - ma) ** 2 for x in a))
        sb = math.sqrt(sum((y - mb) ** 2 for y in b))
        return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else None

    pairs = []
    for x in range(len(keep_i)):
        for y in range(x + 1, len(keep_i)):
            i, j = keep_i[x], keep_i[y]
            r = corr([float(pcts[i][k] or 0) for k in keep_c], [float(pcts[j][k] or 0) for k in keep_c])
            if r is not None:
                pairs.append((r, images[i], images[j]))
    if not pairs:
        return []
    hi, lo = max(pairs), min(pairs)
    if hi[0] - lo[0] < 0.02:
        return [_fact(f"Every {w['sample']} has nearly the same mix.",
                      tip=f"Smallest correlation between two {w['sample']}s' shares: {lo[0]:.3f}.")]
    out = [_fact(f"{hi[1]} and {hi[2]} have the most similar mix (correlation {hi[0]:.2f}).", pair=[hi[1], hi[2]])]
    # Whether alike samples share a group: it was guessed from one cell type's shares (2026-12-30).
    known = {v: str((groups or {})[v]) for p in pairs for v in p[1:] if (groups or {}).get(v)}
    size = {g: list(known.values()).count(g) for g in known.values()}
    if by and len(size) > 1 and max(size.values()) > 1:
        nearest = {v: max((r, b if a == v else a) for r, a, b in pairs if v in (a, b) and a in known and b in known)[1] for v in known}
        same, chance = sum(known[v] == known[o] for v, o in nearest.items()), sum(size[g] - 1 for g in known.values()) / (len(known) - 1)
        out.insert(0, _fact(f"The most similar {w['sample']} is of the same {by} for {same} of {len(known)} {w['sample']}s; by chance it would be about {chance:.0f}."))
    if lo is not hi:
        out.append(_fact(f"{lo[1]} and {lo[2]} differ the most ({lo[0]:.2f}).", pair=[lo[1], lo[2]]))
    return out


def _matrix_pairs(entry) -> list:
    """`[(r, a, b)]`: each pair of the drawn correlation matrix once, by its raw labels; [] when there is none."""
    fig = (entry or {}).get("figure") or {}
    trace = next((t for t in fig.get("data") or [] if t.get("type") == "heatmap"), None)
    if not trace:
        return []
    from plexora.plugins.scimap.server import figures

    try:
        z = figures._decode(trace.get("z"))  # noqa: SLF001
        xs, ys = [_bare(x) for x in trace.get("x") or []], [_bare(y) for y in trace.get("y") or []]
        seen, out = set(), []
        for i in range(len(ys)):
            for j in range(len(xs)):
                pair = frozenset((ys[i], xs[j]))
                if ys[i] == xs[j] or pair in seen or _finite(z[i][j]) is None:
                    continue
                seen.add(pair)
                out.append((float(z[i][j]), ys[i], xs[j]))
        return out
    except Exception:  # noqa: BLE001 -- a figure we cannot read says nothing, never fails the page
        return []


def _similarity(body, entry, s, w) -> list[dict]:
    """Similarity of kinds (by where they occur, or by marker profile), of samples by marker profile, or of
    pooled samples by composition: the closest and the farthest pair of the drawn matrix, and what the
    correlation cannot carry: shares that add to 100%, and few samples (owner, 2026-12-06)."""
    from plexora.plugins.scimap.server import headlines

    pairs = _matrix_pairs(entry)
    if not pairs:
        return []
    kinds = s.get("compare") == "kinds"
    unit, n = str(s.get("unit") or w["sample"]), int(s.get("n") or 0)
    units = headlines.plural(2, unit)
    if kinds:
        name = _namer("composition", body.get("column"))
    else:
        def name(v):
            return v if not s.get("pooled") else headlines.feature_name(v, s.get("sample"))
    hi, lo = max(pairs), min(pairs)
    profile = s.get("basis") == "markers"
    facts, caveats = [], []
    if hi[0] - lo[0] < 0.02:
        facts.append(_fact(f"Every pair is nearly as alike as the next (correlation {lo[0]:.2f} to {hi[0]:.2f})."))
    elif kinds and not profile:
        facts.append(_fact(f"{_cap(name(hi[1]))} and {name(hi[2])} rise and fall together the most across {units} "
                           f"(correlation {hi[0]:.2f}).", pair=[hi[1], hi[2]]))
        if lo[0] < 0:
            facts.append(_fact(f"{_cap(name(lo[1]))} and {name(lo[2])} go most in opposite directions ({lo[0]:.2f}).",
                               pair=[lo[1], lo[2]]))
    else:
        what = f"{w['feature']} profile" if profile else "mix"
        facts.append(_fact(f"{_cap(name(hi[1]))} and {name(hi[2])} have the most similar {what} (correlation "
                           f"{hi[0]:.2f}).", pair=[hi[1], hi[2]]))
        facts.append(_fact(f"{_cap(name(lo[1]))} and {name(lo[2])} differ the most ({lo[0]:.2f}).", pair=[lo[1], lo[2]]))
    if profile:
        across = (s.get("across") or {}).get("n")
        facts.append(_fact(f"Each profile is a group's mean of each of {_int(across)} {w['features']}, set against "
                           "the other groups.", tip="z-score of the group mean per " + w["feature"] +
                           (f"; reads {s['reads']}." if s.get("reads") else ".")))
    if kinds and not profile:
        caveats.append(_fact("Shares add to 100%, so one kind rising pushes the others down: some negative "
                             "correlations come from that alone."))
        if n <= 4:
            caveats.append(_fact(f"Only {n} {headlines.plural(n, unit)}: a correlation across so few moves a lot "
                                 f"with one {unit}."))
    elif s.get("pooled"):
        caveats.append(_fact(f"Each {unit}'s cells are pooled, so a large image weighs more than a small one."))
    caveats.append(_fact(f"This describes {n} {headlines.plural(n, unit)}; nothing here is a test."))
    if kinds and profile:
        could = _could("Two kinds with nearly the same profile may be one cell type split in two; Find markers says "
                       "what sets them apart.", pair=[hi[1], hi[2]])
    elif kinds:
        could = _could(f"{_cap(name(hi[1]))} and {name(hi[2])} may share a niche or respond to the same cause; "
                       f"or both follow how the {units} differ (region, patient, batch).", pair=[hi[1], hi[2]])
    elif profile:
        could = _could(f"{units.capitalize()} alike in profile may share a condition, or a batch: a staining "
                       f"difference moves every {w['feature']} together.")
    else:
        could = _could(f"{units.capitalize()} with a similar mix may share a condition, or only a region of tissue.")
    return _fit(facts, caveats, could)


def _condition_gap(cats, images, pcts, keep_i, keep_c, groups):
    names = []
    for i in keep_i:
        g = groups.get(images[i])
        if g and g not in names:
            names.append(g)
    if len(names) != 2:
        return None
    best = None
    for k in keep_c:
        means = []
        for g in names:
            vals = [float(pcts[i][k] or 0) for i in keep_i if groups.get(images[i]) == g]
            means.append(sum(vals) / len(vals) if vals else 0.0)
        gap = abs(means[0] - means[1])
        if best is None or gap > best[0]:
            hi = 0 if means[0] >= means[1] else 1
            best = (gap, k, (names[hi], means[hi]), (names[1 - hi], means[1 - hi]))
    return best[1:] if best and best[0] > 0 else None


def _compare(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    sample = w["sample"]
    if body.get("described"):
        facts = _composition("composition", "grouped", body, opts, entry, mode)
        facts = [f for f in facts if f["kind"] == "computed" and "Compare groups" not in f["text"]]
        groups = body.get("image_groups") or {}
        per = {}
        for g in groups.values():
            per[g] = per.get(g, 0) + 1
        caveat = _fact(f"Fewer than 3 {sample}s per group (" + ", ".join(f"{n} {g}" for g, n in per.items())
                       + "): shown side by side, with no test and no p.")
        lead = next((f["target"].get("group") for f in facts if (f.get("target") or {}).get("group")), None)
        name = _namer("composition", body.get("column"))
        could = _could(f"{_cap(name(lead))} may differ between the groups; with this few {sample}s, more are needed "
                       "to tell.", group=lead) if lead else None
        return _fit(facts, [caveat], could)
    contract = body.get("contract") or {}
    table = body.get("table") or {}
    keys = [c.get("key") for c in table.get("columns") or []]
    rows = [dict(zip(keys, r)) for r in table.get("rows") or []]
    said = contract.get("group_words") or {}  # numbered groups with their column: "dead = 1"
    groups = [said.get(str(g), str(g)) for g in contract.get("groups") or body.get("groups") or []]
    ref = said.get(str(contract.get("reference") or ""), str(contract.get("reference") or "")) or \
        (groups[0] if groups else "")
    other = [g for g in groups if g != ref]
    vs = f"{other[0]} vs {ref}" if len(other) == 1 else f"vs {ref}" if ref else ""
    effect = str(contract.get("effect") or "")
    facts = []
    want = set(_shown(opts, entry, "groups"))
    rows = [r for r in rows if not want or str(r.get("type")) in want]
    nofold = [r for r in rows if str(r.get("note") or "").startswith("No fold")]
    folds = [r for r in rows if r not in nofold and _finite(r.get("effect")) is not None]
    name = _labels_namer(tool_id, body)
    for r in nofold[:1]:
        facts.append(_fact(f"{_cap(name(r['type']))}: {str(r['note'])[len('No fold: '):]}.", group=str(r["type"])))
    for r in () if contract.get("quiet") else folds[:3 - len(facts)]:  # nothing passed: no row is a fact of the groups
        e = _finite(r["effect"])
        arm = other[0] if len(other) == 1 else r.get("group")  # three or more groups: the row's own
        where = f" in {arm} vs {ref}" if arm else f" {vs}" if vs else ""
        if effect == "log2ShareRatio":
            # One wording either way: "0.62x the share in A vs B", never "1.6x less of the share A vs B".
            text = f"{_cap(name(r['type']))}: {_times(e)} the share{where}."
            tip = f"Ratio of the median shares (log2 {e:.2f})."
        else:
            from plexora.plugins.scimap.server import headlines, resultpairs

            read = body.get("spatial") or {}
            said_as = resultpairs.effect(e, read, read.get("unit") or "px",
                                         None if (opts or {}).get("length_unit") == "px" else read.get("um_per_px"))
            text = f"{_cap(name(r['type']))}: {said_as or headlines.lower_higher(e)}{where}."
            tip = "Median difference between the groups (Hodges-Lehmann shift)." if effect != "adjustedDifference" else \
                "Difference between two samples alike in what was held equal (a linear model)."
        facts.append(_fact(text, tip=tip, group=str(r["type"])))
    alpha = _finite(contract.get("alpha")) or 0.05
    n_tests = int(contract.get("n_tests") or len(rows) or 0)
    per = [int(v) for v in contract.get("per_group") or []]
    if contract.get("drawn_by_hand"):
        p = _fact("These groups were drawn by hand: no p is read.")
    elif not contract.get("can_reach_alpha", True):
        least = contract.get("smallest_group") or (min(per) if per else None)
        p = _fact(f"With {least} {sample}s per group, no test can reach p below {alpha:g}: this describes, and does "
                  "not show the groups are alike." if least else
                  f"This design cannot reach p below {alpha:g}: it describes.",
                  tip=f"Smallest p the test can give: {contract.get('min_p')}.")
    elif contract.get("passing"):
        p = _fact(_passes(contract["passing"], n_tests, alpha=alpha),
                  tip="p adjusted for testing every row (Benjamini-Hochberg).")
    else:
        p = _fact((f"None of {n_tests} passes" if n_tests > 1 else "It does not pass")
                  + f" an adjusted p below {alpha:g}; that does not show they are alike.")
    unit = None
    if per and len(per) == len(groups):
        # The replicate counted ("Each donor counted once"), as the unit line says it, not always the image.
        who = (body.get("unit") or {}).get("unit") or sample
        unit = _fact(f"{per[0]} {who}s, each compared with itself.") if contract.get("paired") else _fact(f"Each {who} counted once: " + ", ".join(f"{n} with {g}" if said else f"{n} {g}"
                                                             for n, g in zip(per, groups)) + ".",
                     tip=((body.get("unit") or {}).get("text")))
    lead = facts[0]["target"]["group"] if facts else None
    tail = ("; a change in one share also moves the others." if effect == "log2ShareRatio" else
            "; the two places may also differ in which cells they hold." if contract.get("paired") else
            "; the groups may also differ in batch or tissue region.")
    # A guess about the first row only where a row passed: with none, the p line already says what is not known.
    could = (_could(f"{_cap(name(lead))} may truly differ between the groups{tail}", group=lead)
             if lead and contract.get("passing") and not contract.get("drawn_by_hand") else None)
    return _fit(facts, [p, unit], could)


def _stat_rows(body) -> list:
    table = body.get("table") or {}
    keys = [c.get("key") for c in table.get("columns") or []]
    return [dict(zip(keys, r)) for r in table.get("rows") or []]


def _association(tool_id, view_id, body, opts, entry, mode):
    """Association with outcome: the best separations, which way, on how many samples, and what p may say."""
    contract = body.get("contract") or {}
    held = [str(c) for c in contract.get("adjusted") or ()]
    rows = [r for r in _stat_rows(body) if _finite(r.get("effect" if held else "auc")) is not None]
    want = _clean_pick(opts)
    if want:
        rows = [r for r in rows if str(r.get("feature")) == want] or rows
    from plexora.plugins.scimap.server import headlines

    facts = []
    name = _labels_namer(tool_id, body)
    for r in rows[:2]:
        higher = str(r.get("higher") or "")
        if held:
            higher = (contract.get("group_words") or {}).get(higher, higher)
            lo, hi = _finite(r.get("lo")), _finite(r.get("hi"))
            text = (f"{_cap(name(r['feature']))}: no difference between the outcomes" if higher in ("", "neither") else
                    f"{_cap(name(r['feature']))} is higher in {higher}") + f", adjusted for {headlines._and(held)}"  # noqa: SLF001
            if body.get("effect_scale") == "ratio":
                # A share: the ratio of the two outcomes' shares, told from the side it is higher in (the table holds log2).
                e, a, b = abs(r["effect"]), lo, hi
                a, b = (-b, -a) if r["effect"] < 0 and a is not None and b is not None else (a, b)
                text += f": {2 ** e:.2g}x the share" + (f" ({2 ** a:.2g}x to {2 ** b:.2g}x)" if a is not None and b is not None else "") + "."
            else:
                unit = " points" if body.get("effect_scale") == "points" else ""
                text += f": difference {r['effect']:g}{unit}" + (f" ({lo:g} to {hi:g})" if lo is not None and hi is not None else "") + "."
            facts.append(_fact(text, tip="Between two samples alike in what was adjusted for (a linear model).",
                               group=str(r["feature"])))
            continue
        if higher in ("", "neither"):
            text = f"{_cap(name(r['feature']))}: the same median in both outcomes."
        else:
            sep, lo, hi = headlines.separation({"auc": r.get("auc"), "auc_low": r.get("lo"),
                                                "auc_high": r.get("hi"), "higherIn": higher},
                                               contract.get("responder"))
            more = contract.get("more")
            higher = (contract.get("group_words") or {}).get(higher, higher)
            text = f"{_cap(name(r['feature']))}{f': {more}' if more else ' is higher'} in {higher}" \
                + (f", separation {sep:.2f}" if more else f": separation {sep:.2f}")
            if lo is not None and hi is not None:
                text += f" (95% interval {lo:.2f} to {hi:.2f})"
            text += "."
        facts.append(_fact(text, tip="The chance a sample of the group it is higher in sits above one of the other; "
                                     "0.5 is chance.", group=str(r["feature"])))
    per = contract.get("per_group") or []
    groups = contract.get("groups") or []
    unit = _fact("Each sample counted once: " + ", ".join(f"{n} {g}" for n, g in zip(per, groups)) + ".",
                 tip=(body.get("unit") or {}).get("text")) if per and len(per) == len(groups) else None
    if contract.get("drawn_by_hand"):
        p = _fact("These groups were drawn by hand: no p is read.")
    elif contract.get("can_reach_alpha") is False:
        floor = _finite(contract.get("min_p"))
        p = _fact("With groups this small no p can go below 0.05"
                  + (f" (the smallest possible is {floor:.2g})" if floor is not None else "")
                  + f": read the {'differences' if held else 'separations'}, not the p-values.")
    elif contract.get("passing"):
        p = _fact(_passes(contract["passing"], contract.get("n_tests") or 0))
    else:
        p = _fact(f"{_passes(0, contract.get('n_tests') or len(rows))} an adjusted p below 0.05; that does not "
                  "show they do not matter.")
    if held and p and "adjusted p" in p.get("text", ""):
        p = {**p, "text": p["text"].replace("an adjusted p below", "a corrected p below")}
    lead = rows[0] if rows else None
    could = _could(f"{_cap(name(lead['feature']))} may track the outcome; on a small cohort a {'difference' if held else 'separation'} this size is often "
                   "chance, so confirm it in new samples.", group=str(lead["feature"])) if lead else None
    return _fit(facts, [p, unit], could)


def _survival_groups(contract, body):
    """Survival of sample groups: the group most and the group least often with the event, and the one test."""
    groups = [g for g in contract["groups"] if g.get("n")]
    ranked = sorted(groups, key=lambda g: -g["events"] / g["n"])
    facts = [_fact(f"{_cap(str(g['group']))}: {g['events']} of {g['n']} had the event"
                   + (f", half of them by {g['median']:g}." if g.get("median") is not None else
                      "; the curve never falls to half."),
                   tip="Read from the group's curve: the time at which it falls to 50%.", group=str(g["group"]))
             for g in (ranked[:1] + ranked[-1:] if len(ranked) > 1 else ranked)]
    unit = _fact(f"Each sample counted once: {contract['n']} with {contract['events']} events.",
                 tip=(body.get("unit") or {}).get("text")) if contract.get("n") is not None else None
    p = _fact("These groups were drawn by hand: no p is read." if contract.get("drawn_by_hand") else
              "The curves differ by more than chance would give (p below 0.05)." if contract.get("passing") else
              "The curves differ by no more than chance could give; that does not show the groups are alike.")
    could = _could("The groups may differ in other ways too, such as age or stage: Adjusted for in a second Survival "
                   "step compares patients alike in them.")
    return _fit(facts, [p, unit], could)


def _survival(tool_id, view_id, body, opts, entry, mode):
    """Survival: the strongest hazard ratios, the samples and events behind them, and what p may say."""
    contract = body.get("contract") or {}
    if contract.get("groups"):
        return _survival_groups(contract, body)
    rows = [r for r in _stat_rows(body) if _finite(r.get("hr")) is not None]
    want = _clean_pick(opts)
    if want:
        rows = [r for r in rows if str(r.get("feature")) == want] or rows
    facts = []
    name = _labels_namer(tool_id, body)
    from plexora.plugins.scimap.server import headlines

    # The order the headline reads them in (lowest adjusted p, then the ratio furthest from 1), not the table's.
    def order(r):
        p = _finite(r.get("padj"))
        hr = _finite(r.get("hr")) or 1.0
        return (p if p is not None else 1.0, -abs(math.log(hr)) if hr > 0 else 0.0)
    rows = sorted(rows, key=order)
    for r in rows[:2]:
        if _finite(r.get("hr10")) is not None:
            ratio, per = float(r["hr10"]), " per 10 points of share"
        else:
            step = str(contract.get("per") or "")
            ratio, per = float(r["hr"]), (f" per {step}" if step and step != "1 unit" else "")
        word = "more" if ratio > 1 else "less"
        facts.append(_fact(f"{_cap(name(r['feature']))}: hazard ratio {headlines.hazard_text(ratio)}{per}, {word} "
                           "risk of the event with more of it.",
                           tip="Cox fit, one row per sample: above 1, more of the feature goes with the event "
                               "sooner.", group=str(r["feature"])))
    n, events = contract.get("n"), contract.get("events")
    unit = _fact(f"Each sample counted once: {n} with {events} events.", tip=(body.get("unit") or {}).get("text")) \
        if n is not None and events is not None else None
    if contract.get("drawn_by_hand"):
        p = _fact("These groups were drawn by hand: no p is read.")
    elif contract.get("passing"):
        p = _fact(_passes(contract["passing"], contract.get("n_tests") or 0))
    else:
        p = _fact(f"{_passes(0, contract.get('n_tests') or len(rows))} an adjusted p below 0.05; that does not "
                  "show they do not matter.")
    lead = rows[0] if rows else None
    could = _could(f"{_cap(name(lead['feature']))} may go with outcome; with fewer than about 20 events this is a lead to test "
                   "in a new cohort.", group=str(lead["feature"])) if lead else None
    return _fit(facts, [p, unit], could)


def _clean_pick(opts):
    value = (opts or {}).get("feature")
    return str(value) if value not in (None, "", []) else None


def _quality(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    facts = []
    n, flagged = body.get("n_cells"), body.get("flagged")
    if n:
        facts.append(_fact(f"{_int(flagged)} of {_int(n)} {w['units']} are flagged "
                           f"({_pct(100.0 * float(flagged or 0) / max(float(n), 1.0))})."))
    reasons = body.get("reasons") or []
    if reasons:
        r = reasons[0]
        facts.append(_fact(f"The most common reason is {str(r.get('label') or r.get('value')).lower()}: "
                           f"{_int(r.get('n'))} {w['units']}."))
    table = body.get("table") or {}
    rows = table.get("rows") or []
    if len(rows) > 1:
        worst = max(rows, key=lambda r: _finite(r[-1]) or 0)
        facts.append(_fact(f"{worst[0]} has the most flagged: {_pct(worst[-1])} of its {w['units']}.",
                           image=str(worst[0]), group=str(worst[0])))
    failed = body.get("images_failed") or []
    caveat = _fact(f"{_and(failed[:3])} failed the image check as a whole.", image=failed[0]) if failed else None
    could = _could(f"Flagged {w['units']} may be debris, folds or poor segmentation; nothing is deleted until you "
                   "leave them out.")
    return _fit(facts, [caveat], could)


def _pairs_of(body, image):
    """The interaction pairs, from one image's matrices when the panel shows one image."""
    pairs = [p for p in body.get("pairs") or [] if isinstance(p, dict)]
    mats = (body.get("matrices") or {}).get(image) if image else None
    if not isinstance(mats, dict):
        return pairs, len(body.get("images") or []) or 1
    cats = [str(c) for c in body.get("categories") or []]
    from plexora.plugins.scimap.server import headlines

    out = []
    for p in pairs:
        try:
            i, j = cats.index(str(p["from"])), cats.index(str(p["to"]))
        except ValueError:
            continue
        r = _finite((mats.get("log_ratio") or [[None]])[i][j])
        if r is None:
            continue
        o, e = (mats.get("observed") or [[None] * len(cats)] * len(cats))[i][j], \
            (mats.get("expected") or [[None] * len(cats)] * len(cats))[i][j]
        out.append({"from": p["from"], "to": p["to"], "log_ratio": r, "observed": o, "expected": e, "n_images": 1,
                    "above": int(r > 0), "absent": int(o == 0), "floored": bool(e is not None and e < headlines.COUNT_FLOOR)})
    return out, 1


def _large(body):
    kinds = body.get("kinds") or {}
    return {k for k, v in kinds.items() if (v or {}).get("large")} if kinds else None


def _small_kinds(body, w, used, name=str) -> dict | None:
    kinds = body.get("kinds") or {}
    floor = (body.get("kind_floor") or {}).get("cells") or TINY
    small = [k for k, v in kinds.items() if not (v or {}).get("large") and k in used]
    if not small:
        return None
    names = _cap(_and([name(k) for k in small[:3]] + ([f"{len(small) - 3} more"] if len(small) > 3 else [])))
    return _fact(f"{names} {'has' if len(small) == 1 else 'have'} under {_int(floor)} {w['units']} in a typical "
                 f"{w['sample']}: left out of these sentences, still in the plot.")


def _places(tool_id, view_id, body, opts, w):
    """The views of the tissue two types share, or of the edge a type gathers along (`tissueshare.facts`)."""
    from plexora.plugins.scimap.server import tissueshare

    facts, caveats, could = tissueshare.facts(body, tool_id, view_id, opts, sample=w["sample"],
                                              column=body.get("label_column"))
    return _fit([_fact(t) for t in facts], [_fact(t) for t in caveats], _could(could) if could else None)


def _interaction(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    if str(view_id).startswith("areas") and body.get("share_of"):
        return _places(tool_id, view_id, body, opts, w)
    sample = w["sample"]
    name = _labels_namer(tool_id, body)
    image = _image_of(opts, entry)
    pairs, n = _pairs_of(body, image)
    large = _large(body)
    want = set(_shown(opts, entry, "groups")) | set(_shown(opts, entry, "from")) | set(_shown(opts, entry, "to"))
    readable = [p for p in pairs if not p.get("floored") and _finite(p.get("log_ratio")) is not None
                and (large is None or (p["from"] in large and p["to"] in large))
                and (not want or p["from"] in want or p["to"] in want)]
    where = f" in {image}" if image else ""
    of_n = lambda p, k: f", in {k} of {p.get('n_images') or n} {sample}s" if (p.get("n_images") or n) > 1 else where  # noqa: E731
    tip = "Observed over expected neighbor count (log ratio), median over the {s}s; chance shuffles the labels " \
          "in each {s}, positions kept.".format(s=sample)
    facts = []
    mixed = [p for p in readable if p["from"] != p["to"]]
    up = max(mixed, key=lambda p: p["log_ratio"], default=None)
    down = min(mixed, key=lambda p: p["log_ratio"], default=None)
    if view_id == "byimage" and readable and n > 1:
        same = sum(1 for p in readable if p.get("above") in (0, p.get("n_images")))
        facts.append(_fact(f"{same} of {len(readable)} pairs keep the same direction in every {sample}."))
    if up is not None and up["log_ratio"] > 0:
        x, _ = _fold(up["log_ratio"])
        facts.append(_fact(f"{_cap(name(up['from']))} and {name(up['to'])} are neighbors {x} more often than by "
                           f"chance{of_n(up, up.get('above'))}.", tip=tip, pair=[up["from"], up["to"]]))
    never = [p for p in mixed if p.get("observed") == 0 and _finite(p.get("expected")) and p["expected"] >= 3]
    if never:
        p = max(never, key=lambda p: p["expected"])
        k = p.get("absent") or 1
        facts.append(_fact(f"{_cap(name(p['from']))} and {name(p['to'])} are never neighbors"
                           + (f" in {k} of {p.get('n_images') or n} {sample}s" if n > 1 else where)
                           + f", though about {_int(p['expected'])} were expected.", pair=[p["from"], p["to"]]))
    elif down is not None and down["log_ratio"] < 0:
        below = (down.get("n_images") or n) - int(down.get("above") or 0)
        facts.append(_fact(f"{_cap(name(down['from']))} and {name(down['to'])} are neighbors less often than by "
                           f"chance ({_times(down['log_ratio'])}){of_n(down, below)}.", tip=tip,
                           pair=[down["from"], down["to"]]))
    same = [p for p in readable if p["from"] == p["to"] and p["log_ratio"] > 0]
    if same:
        p = max(same, key=lambda p: p["log_ratio"])
        x, _ = _fold(p["log_ratio"])
        from plexora.plugins.scimap.server import headlines

        facts.append(_fact(f"{_cap(headlines.cells_of(name(p['from'])))} next to each other: {x} more often than by chance"
                           f"{where}.", pair=[p["from"], p["from"]]))
    caveats = []
    across = (body.get("contract") or {}).get("across_images") or {}
    if across and not image and up is not None:
        if across.get("can_reach_alpha") and _finite(up.get("p_adjusted")) is not None:
            from plexora.plugins.scimap.server import headlines

            caveats.append(_fact(f"Tested across {across.get('n')} {across.get('unit')}s, that pair's adjusted p is "
                                 f"{headlines.p_text(up['p_adjusted'])}.", tip=across.get("test")))
        elif int(across.get("n") or 0) >= 2:
            caveats.append(_fact(f"With {across.get('n')} {across.get('unit') or sample}s, a test across them cannot "
                                 "reach p below 0.05: this describes."))
    used = {p["from"] for p in pairs} | {p["to"] for p in pairs}
    caveats.append(_small_kinds(body, w, used, name))
    caveats.append(_unit(body, mode))
    lead = up if up is not None and up["log_ratio"] > 0 else None
    could = _could(f"{_cap(name(lead['from']))} and {name(lead['to'])} may share a niche. Being neighbors is not "
                   "proof that they signal.", pair=[lead["from"], lead["to"]]) if lead else \
        _could("Being neighbors more or less often than chance can follow tissue compartments; it is not proof "
               "that cells signal.")
    return _fit(facts, caveats, could)


def _min_cells(body, opts) -> int:
    """The view's Fewest cells to measure to, else the floor the headline used."""
    try:
        return max(0, int(round(float((opts or {}).get("target_cells")))))
    except (TypeError, ValueError):
        return int(body.get("min_cells") or 0)


def _thin_target(body, opts):
    """`thin(image, kind)`: the image holds fewer cells of the target kind than the floor, so its distance to
    that kind measures how sparse the kind is (SCIMAP Pro `pl.spatialDistance(minCells=)`)."""
    counts = body.get("target_counts") or {}
    floor = _min_cells(body, opts)

    def thin(image, kind):
        n = (counts.get(image) or {}).get(kind)
        return bool(floor) and n is not None and n < floor
    return thin


def _sparse_targets(body, opts, view_id, image) -> dict | None:
    """One line when pairs were left out for too few cells of the target kind in an image."""
    floor = _min_cells(body, opts)
    if not floor:
        return None
    if view_id in ("chance", "tissue") and body.get("null") and not image:
        # Against chance reads the shuffles' rows, floored when the summary was made.
        n = len(body.get("left_out") or [])
        floor = int(body.get("min_cells") or floor)
    else:
        thin = _thin_target(body, opts)
        mats = body.get("matrices") or {}
        cats = [str(c) for c in body.get("categories") or []]
        images = [image] if image in mats else list(mats)
        from plexora.plugins.scimap.server.results import measurable

        counts = body.get("target_counts") or {}
        n = sum(1 for a in cats for b in cats
                if any(thin(m, b) and measurable(counts.get(m), a, b) for m in images))
    if not n:
        return None
    from plexora.plugins.scimap.server.headlines import sparse_targets_note

    return _fact(sparse_targets_note(n, floor, 1 if image else len(body.get("images") or [])))


def _within_reach(table, name, sample) -> list[dict]:
    """Within distance: the pair on show, read from the table under its plot (figures.within_table)."""
    keys = [col.get("key") for col in table["columns"]]
    rows = [dict(zip(keys, row)) for row in table["rows"]]
    held = [r for r in rows if r.get("percent") is not None]
    if not held:
        return []
    origin, aim, reach = table["from"], table["to"], table["reach"]
    a, b = "the cells" if origin == "Cells" else name(origin), name(aim)
    if len(held) == 1:
        r = held[0]
        facts = [_fact(f"{_int(r['within'])} of {_int(r['cells'])} {a} ({_pct(r['percent'])}) have {b} within {reach}.")]
    else:
        low, high = min(held, key=lambda r: r["percent"]), max(held, key=lambda r: r["percent"])
        mean = sum(r["percent"] for r in held) / len(held)
        facts = [_fact(f"{_pct(mean)} of {a} have {b} within {reach}, the mean of {len(held)} {sample}s.",
                       tip=f"Each {sample}'s own share, then their mean: every {sample} counts once."),
                 _fact(f"From {_pct(low['percent'])} in {low['image']} to {_pct(high['percent'])} in {high['image']}.")]
    far = sum(r["meanDistance"] for r in held) / len(held)
    facts.append(_fact(f"The nearest {b} is {_val(far)} {table['unit']} away on average.",
                       tip="A mean: a few cells far from any pull it up."))
    lost = len(rows) - len(held)
    caveats = [_fact(f"The share follows how many {b} there are: the more there are, the more cells have one nearby "
                     "by chance.")]
    if lost:
        caveats.append(_fact(f"{lost} {sample}{'s' if lost > 1 else ''} without {b} left out."))
    return _fit(facts, caveats)


def _distance(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    sample = w["sample"]
    name = _labels_namer(tool_id, body)
    if view_id == "nearby":
        return _within_reach(entry["table"], name, sample) if (entry or {}).get("table") else []
    scale = None if (opts or {}).get("length_unit") == "px" else _finite(body.get("unit_scale"))  # as the plot
    unit = "µm" if scale else "px"
    scale = scale or 1.0
    image = _image_of(opts, entry)
    large = _large(body)
    want = set(_shown(opts, entry, "groups")) | set(_shown(opts, entry, "from")) | set(_shown(opts, entry, "to"))
    ok = lambda a, b: a != b and (large is None or (a in large and b in large)) and (  # noqa: E731
        not want or a in want or b in want)
    facts = []
    null = [p for p in body.get("null") or [] if isinstance(p, dict) and _finite(p.get("log_ratio")) is not None]
    cats = [str(c) for c in body.get("categories") or []]
    against = view_id in ("chance", "tissue") or (view_id == "images"
                                                  and (opts or {}).get("measured", "chance") != "distance")
    tested = None
    if against and null and not image:
        rows = [p for p in null if ok(str(p["from"]), str(p["to"]))]
        near = min(rows, key=lambda p: p["log_ratio"], default=None)
        far = max(rows, key=lambda p: p["log_ratio"], default=None)
        tip = ("Observed over expected nearest distance (log ratio), median over the {s}s; chance shuffles the labels "
               "in each {s}.").format(s=sample)
        n = max((p.get("n_images") or 1 for p in rows), default=1)
        over = f" (median of {n} {sample}s)" if n > 1 else ""
        if view_id == "images" and n > 1 and rows:
            same = sum(1 for p in rows if (p.get("n_images") or 0) > 1 and p.get("n_images") in (p.get("below"),
                                                                                                p.get("above")))
            facts.append(_fact(f"{same} of {len(rows)} pairs keep the same direction in every {sample} that has both."))

        def agree(p, side):
            k = int(p.get("n_images") or 1)
            return f", {'closer' if side == 'below' else 'farther'} in {p[side]} of {k}" if k > 1 and side in p else ""
        if near is not None and near["log_ratio"] > -CLEAR:
            near = None
            facts.append(_fact("No two kinds sit clearly closer than by chance.", tip=tip))
        if far is not None and far["log_ratio"] < CLEAR:
            far = None
        if near is not None and near["log_ratio"] < 0:
            facts.append(_fact(f"From {name(near['from'])}, the nearest {name(near['to'])} is closer than by "
                               f"chance{over}: {_val(float(near['observed']) * scale)} {unit} against "
                               f"{_val(float(near['expected']) * scale)} ({_times(near['log_ratio'])})"
                               f"{agree(near, 'below')}.", tip=tip,
                               pair=[str(near["from"]), str(near["to"])]))
        if far is not None and far["log_ratio"] > 0:
            x, _ = _fold(far["log_ratio"])
            facts.append(_fact(f"From {name(far['from'])}, the nearest {name(far['to'])} is {x} farther than by "
                               f"chance{over}{agree(far, 'above')}.", tip=tip,
                               pair=[str(far["from"]), str(far["to"])]))
        lead = near if near is not None and near["log_ratio"] < 0 else None
        across = (body.get("contract") or {}).get("across_images") or {}
        said = near or far
        if across.get("tested") and across.get("can_reach_alpha") and said and _finite(said.get("p_adjusted")) is not None:
            from plexora.plugins.scimap.server import headlines

            tested = _fact(f"Tested across {across.get('n')} {across.get('unit')}s, "
                           f"{'the first' if near and far else 'that'} pair's adjusted p is "
                           f"{headlines.p_text(said['p_adjusted'])}.", tip=across.get("test"))
        elif int(across.get("n") or 0) >= 2 and not across.get("can_reach_alpha"):
            tested = _fact(f"With {across.get('n')} {across.get('unit') or sample}s, a test across them cannot "
                           "reach p below 0.05: this describes.")
    else:
        mats = body.get("matrices") or {}
        images = [image] if image in mats else list(mats)
        thin = _thin_target(body, opts)
        med = []
        for i, a in enumerate(cats):
            for j, b in enumerate(cats):
                vals = sorted(float(mats[m][i][j]) for m in images
                              if i < len(mats[m]) and j < len(mats[m][i]) and _finite(mats[m][i][j]) is not None
                              and not thin(m, b))
                if vals and ok(a, b):
                    mid = len(vals) // 2
                    v = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
                    med.append((v * scale, a, b))
        where = f" in {image}" if image else (f" (median of {len(images)} {sample}s)" if len(images) > 1 else "")
        if med:
            near, far = min(med), max(med)
            facts.append(_fact(f"From {name(near[1])}, the nearest {name(near[2])} is {_val(near[0])} {unit} away"
                               f"{where}, the closest of any two kinds.", pair=[near[1], near[2]]))
            facts.append(_fact(f"From {name(far[1])}, the nearest {name(far[2])} is {_val(far[0])} {unit} away, the "
                               "farthest.", pair=[far[1], far[2]]))
        lead = {"from": near[1], "to": near[2]} if med else None
    caveats = [tested, _small_kinds(body, w, set(cats), name), _sparse_targets(body, opts, view_id, image), _unit(body, mode)]
    could = _could(f"{_cap(name(lead['from']))} and {name(lead['to'])} may share a niche or one compartment. Being "
                   "close is not proof that they signal.", pair=[str(lead["from"]), str(lead["to"])]) if lead else \
        _could("Kinds that sit closer than chance may share a niche; being close is not proof that they signal.")
    return _fit(facts, caveats, could)


def _neighborhoods(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    name = _namer("neighborhoods", body.get("column"))
    groups = [g for g in body.get("groups") or [] if isinstance(g, dict)]
    comp = body.get("composition") or {}
    kind = _namer("", comp.get("column"))
    kinds = [str(k) for k in comp.get("kinds") or []]
    fr = comp.get("fractions") or []
    want = set(_shown(opts, entry, "groups"))
    rows = [d for d in range(min(len(groups), len(fr))) if not want or str(groups[d]["id"]) in want]
    facts = []
    if view_id == "byimage":
        word = (body.get("niches") or {}).get("word") or w["sample"]
        held = [r for r in (body.get("niches") or {}).get("rows") or [] if (r.get("top") or {}).get("share")
                and (not want or str(r["id"]) in want)]
        for r in sorted(held, key=lambda r: -r["top"]["share"])[:3]:
            facts.append(_fact(f"{_pct(100 * r['top']['share'])} of {name(r['id'])} comes from {r['top']['name']}.",
                               tip=f"The {word} that holds the most of its {w['units']}.", group=r["id"]))
        wide = [r for r in (body.get("niches") or {}).get("rows") or [] if r.get("n_images")
                and r.get("present") == r["n_images"] and (not want or str(r["id"]) in want)]
        if wide:
            said = _and([name(r["id"]) for r in wide[:3]]) + (f" and {len(wide) - 3} more" if len(wide) > 3 else "")
            facts.append(_fact(f"In every {word}: {said}.", group=wide[0]["id"]))
    elif view_id in ("sizes",) or not rows or not kinds:
        facts = _sizes(body, opts, entry, name, w)
    else:
        total = sum(int(groups[d].get("count") or 0) for d in range(min(len(groups), len(fr))))
        overall = [sum(float(fr[d][k]) * int(groups[d].get("count") or 0) for d in range(min(len(groups), len(fr))))
                   / max(total, 1) for k in range(len(kinds))]
        scale = 100.0 if max((max(r) for r in fr if r), default=0) <= 1.0 else 1.0
        if view_id == "enrichment":
            best = []
            for d in rows:
                options = [(float(fr[d][k]) / overall[k], k) for k in range(len(kinds))
                           if overall[k] > 0 and float(fr[d][k]) * scale >= 5]
                if options:
                    r, k = max(options)
                    best.append((r, d, k))
            for r, d, k in sorted(best, reverse=True)[:3]:
                gid = str(groups[d]["id"])
                facts.append(_fact(f"{_cap(name(gid))} holds {_mult(r)} the tissue's share of {kind(kinds[k])}: "
                                   f"{_pct(float(fr[d][k]) * scale)} against {_pct(overall[k] * scale)}.",
                                   tip="Share in the neighborhood over the share in the whole tissue (log2 ratio "
                                       "on the plot).", group=gid, marker=kinds[k]))
        else:
            ranked = sorted(rows, key=lambda d: -int(groups[d].get("count") or 0))[:3]
            for d in ranked:
                k = max(range(len(kinds)), key=lambda k: float(fr[d][k]))
                gid = str(groups[d]["id"])
                share = float(fr[d][k]) * scale
                # "Mostly" only when it is most of them: 19% is the largest share, not most.
                said = (f"{_cap(name(gid))} is mostly {kind(kinds[k])}" if share >= 50
                        else f"{_cap(name(gid))}'s largest share is {kind(kinds[k])}")
                facts.append(_fact(f"{said}: {_pct(share)} of its {w['units']}.", group=gid, marker=kinds[k]))
    caveats = []
    for members in body.get("near_duplicates") or []:
        who = (f"All {len(members)} neighborhoods" if len(members) >= len(groups) > 1
               else _cap(_and([name(m) for m in members])))
        caveats.append(_fact(f"{who} hold nearly the same mix: likely one compartment.", group=str(members[0])))
        break
    niches = body.get("niches") or {}
    rare = [r for r in niches.get("rows") or [] if (r.get("n_images") or 0) >= 2
            and (r.get("present") or 0) / r["n_images"] < 0.5]
    if rare:
        # Each image counted once (owner, 2026-12-04): a neighborhood in few images may be one image's feature.
        r = rare[0]
        caveats.append(_fact(f"{_cap(name(r['id']))} is in only {r['present']} of {r['n_images']} {w['sample']}s: it "
                             f"may belong to those {w['sample']}s rather than recur in the tissue.",
                             tip=f"Present: at least {round((niches.get('presence') or 0.01) * 100)}% of the "
                                 f"{w['sample']}'s {w['units']}.", group=r["id"]))
    caveats.append(_tiny(groups, name, w))
    lead = next((f["target"] for f in facts if (f.get("target") or {}).get("group")), {})
    alike = {str(m) for members in body.get("near_duplicates") or () for m in members}
    if lead.get("group") and str(lead["group"]) in alike:
        # Neighborhoods that hold nearly the same mix do not differ: no compartment is read into one of them.
        could = None
    elif lead.get("marker"):
        could = _could(f"{_cap(name(lead['group']))} may be a tissue compartment rich in {kind(lead['marker'])}; check "
                       "it on the tissue.", group=lead["group"], marker=lead["marker"])
    else:
        could = None if alike else _could("Each neighborhood may be a tissue compartment; check them on the tissue.")
    return _fit(facts, caveats, could)


def _markers(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    name = _namer(tool_id, body.get("column"))
    table = body.get("table") or {}
    keys = [c.get("key") for c in table.get("columns") or []]
    rows = [dict(zip(keys, r)) for r in table.get("rows") or []]
    by = body.get("ranked_by") or "auroc"
    tops = body.get("tops") or {}
    want = set(_shown(opts, entry, "groups"))
    best = {}
    for r in rows:
        g = str(r.get("group"))
        if want and g not in want:
            continue
        if tops.get(g) and str(r.get("marker")) == str(tops[g][0]) and g not in best:
            best[g] = r
    chosen = sorted(best.values(), key=lambda r: -(_finite(r.get(by)) or 0))[:3]
    facts = []
    for r in chosen:
        g, m = str(r["group"]), str(r["marker"])
        if by == "auroc" and _finite(r.get("auroc")) is not None:
            a = float(r["auroc"])
            facts.append(_fact(f"{m} sets {name(g)} apart the most: a {w['unit']} of {name(g)} is higher in {m} than "
                               f"one from the rest {a * 100:.0f}% of the time.",
                               tip=f"This is the AUROC ({a:.2f}); 50% is no difference.", group=g, marker=m))
        else:
            facts.append(_fact(f"{m} sets {name(g)} apart the most.", tip=f"Ranked by SCIMAP Pro's test score "
                               f"({r.get('score')}).", group=g, marker=m))
    caveats = []
    weak = [str(g) for g in body.get("weak") or [] if not want or str(g) in want]
    if weak:
        names = " or ".join([name(g) for g in weak[:3]]) + (f" ({len(weak) - 3} more)" if len(weak) > 3 else "")
        caveats.append(_fact(f"No {w['feature']} sets {names} apart well: the best beats the rest little more than "
                             "half the time.", group=weak[0]))
    shared = body.get("shared_leader") or {}
    if shared.get("feature"):
        caveats.append(_fact(f"{shared['feature']} leads {len(shared.get('groups') or [])} groups: a technical "
                             f"{w['feature']}, or one population split in several.", marker=str(shared["feature"])))
    n = int((body.get("unit") or {}).get("n_images") or 0)
    these = f"this {w['sample']}" if n == 1 else f"these {n} {w['sample']}s" if n else f"these {w['sample']}s"
    caveats.append(_unit(body, mode) if (body.get("unit") or {}).get("hand") else
                   _fact(f"Each {w['unit']} counts once here: the ranking describes {these} and tests nothing."))
    across = (body.get("contract") or {}).get("across") or {}
    if across.get("n_tested"):
        facts, caveats, chosen = _markers_across(rows, chosen, tops, across, facts, caveats, name, w, view_id, opts)
    lead = chosen[0] if chosen else None
    could = _could(f"{_cap(name(lead['group']))} may be the cell type {lead['marker']} marks; a top {w['feature']} "
                   "ranks the groups, it does not name them.", group=str(lead["group"]),
                   marker=str(lead["marker"])) if lead else None
    return _fit(facts, caveats, could)


def _markers_across(rows, chosen, tops, across, facts, caveats, name, w, view_id, opts):
    """Find markers over a cohort: in how many patients each shown marker is higher in its group, and that the
    cells' own p is not evidence. The two views of one group read that group's first marker."""
    from plexora.plugins.scimap.server.headlines import ALPHA

    many = across.get("many") or "images"
    if view_id in ("samples", "share"):
        # The group picked, else the one the view opens on: the first with a marker.
        group = str((opts or {}).get("marker_group") or next((g for g, found in tops.items() if found), ""))
        first = (tops.get(group) or [None])[0]
        chosen = [r for r in rows if str(r.get("group")) == group and str(r.get("marker")) == str(first)] or chosen
    held = []
    for r in chosen:
        g, m, k, n, p = str(r["group"]), str(r["marker"]), r.get("higher"), r.get("scored"), r.get("padj")
        if not n:
            held.append(_fact(f"{_cap(name(g))} has too few {w['unit']}s in every one of the {many} to be compared.",
                              group=g))
        elif p is None:
            held.append(_fact(f"{_cap(name(g))} could be compared in only {int(n)} of {across.get('n')} {many}: too few "
                              "to test.", group=g))
        else:
            passes = p < ALPHA and (_finite(r.get("median")) or 0) > 0.5
            held.append(_fact(f"{m} is higher in {name(g)} in {int(k)} of {int(n)} {many}"
                              + ("." if passes else "; that does not pass the test across them."),
                              tip=f"Median AUROC {r.get('median'):.2f}, adjusted p {p:.2g}, each counted once.",
                              group=g, marker=m))
    caveat = _fact(f"With this many {w['unit']}s nearly every {w['feature']} passes a test that counts them. Read the "
                   f"AUROC, and the test that counts {many}.")
    kept = [c for c in caveats if "counts once here" not in str(c)]
    return (held if view_id in ("samples", "share") else [*facts[:1], *held][:3]), [*kept, caveat], chosen


def _svg_cohort(view_id, body, opts, entry, w):
    """Spatially variable genes over a cohort: how many hold across patients, the strongest, and what a cell type
    draws. A gene shown on the tissue is read by its own numbers."""
    from plexora.plugins.scimap.server.headlines import ALPHA

    contract = body.get("contract") or {}
    across = contract.get("across") or {}
    cols = [c.get("key") for c in (body.get("table") or {}).get("columns") or []]
    word = contract.get("effect") or "Moran's I"
    rows = {str(r[0]): dict(zip(cols, r)) for r in (body.get("table") or {}).get("rows") or []}
    tops = [str(t) for t in body.get("tops") or []]
    unit = str(across.get("unit") or w["sample"])
    than = "every control probe" if contract.get("n_controls") else "chance"
    within = contract.get("within")
    facts = []
    if view_id in ("tissue", "overlay") and tops:
        gene = str(((entry or {}).get("scatter") or {}).get("color") or (opts or {}).get("markerA") or tops[0])
        row = rows.get(gene)
        if row:
            p = row.get("padj")
            holds = "" if p is None else (f"; it passes across {across.get('n')} {unit}s" if p < ALPHA and gene_past(row)
                                          else f"; it does not pass across {across.get('n')} {unit}s")
            facts.append(_fact(f"{gene}: {word} {row['stat']:.2g}{' within the cell types' if within else ''}{holds}.",
                               marker=gene))
            if row.get("plain") is not None:
                facts.append(_fact(f"With every cell as it is: {row['plain']:.2g}."))
    if not facts:
        if across.get("hits"):
            facts.append(_fact(f"{_int(across['hits'])} of {_int(contract.get('n_features') or 0)} {w['features']} are more "
                               f"patterned than {than}{' within the cell types' if within else ''}.",
                               tip=f"Adjusted p < {ALPHA:g} across {across.get('n')} {unit}s, each counted once."))
        elif across.get("can_reach_alpha"):
            facts.append(_fact(f"No {w['feature']} passes the test across {across.get('n')} {unit}s."))
        if tops:
            facts.append(_fact(f"Strongest: {_and(tops[:3])}.", marker=tops[0]))
        lost = contract.get("followers") or []
        if lost:
            facts.append(_fact(f"{_and(lost[:3])} mostly follow{'s' if len(lost[:3]) == 1 else ''} a cell type.",
                               marker=lost[0]))
    caveat = _fact("What is left within a cell type can be spill from crowded neighbors.") if within else \
        _fact(f"A {w['feature']} made by one cell type is patterned wherever that type gathers.")
    could = _could(f"{tops[0]} may mark a structure of the tissue, or only the cell type that sits there.",
                   marker=tops[0]) if tops and not within else None
    return _fit(facts, [caveat], could)


def gene_past(row) -> bool:
    """Whether a gene's typical image is past its control probes, from its table row."""
    past = row.get("past")
    return past is None or past == "yes" or (isinstance(past, (int, float)) and past > 0)


def _svg(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    if (body.get("contract") or {}).get("n_features") is not None:
        return _svg_cohort(view_id, body, opts, entry, w)
    table = body.get("table") or {}
    cols = table.get("columns") or []
    keys = [c.get("key") for c in cols]
    word = next((c.get("label") for c in cols if c.get("key") == "stat"), "Moran's I")
    rows = [dict(zip(keys, r)) for r in table.get("rows") or []]
    image = _image_of(opts, entry)
    if image:
        rows = [r for r in rows if str(r.get("image")) == image] or rows
    tops = [str(t) for t in body.get("tops") or []]
    geary = "Geary" in str(word)
    facts = []
    medians = body.get("medians") or {}
    n_images = int(body.get("n_images") or 0)
    if not image and n_images > 1 and tops and medians.get(tops[0]) is not None:
        # Several images: the top is ranked by its median over them (results._svg_ranked), so the sentence says
        # the median, never one image's row of it.
        lead = {"gene": tops[0], "stat": medians[tops[0]], "median": n_images}
    else:
        lead = next((r for r in rows if str(r.get("gene")) == (tops[0] if tops else None)), rows[0] if rows else None)
    if view_id == "tissue" and lead is None and tops:
        lead = {"gene": tops[0]}
    if lead is not None:
        v = _finite(lead.get("stat"))
        where = f" in {lead['image']}" if lead.get("image") and len({r.get('image') for r in rows}) > 1 else ""
        scale = "0 is a perfect pattern, 1 none" if geary else "1 is a perfect pattern, 0 none"
        score = f"a median score of {v:.2g} over {n_images} {w['sample']}s" if lead.get("median") else \
            f"a score of {v:.2g}"
        flat = (body.get("contract") or {}).get("patterned") == 0 and not image
        said = (f"No {w['feature']} shows a clear spatial pattern: the most patterned, {lead['gene']}, has"
                if flat else f"{lead['gene']} has the strongest spatial pattern{where}")
        facts.append(_fact(said + (f": {score} ({scale})." if v is not None and not flat else
                                   f" {score} ({scale})." if v is not None else "."),
                           tip=(f"{word} {v:.3g}." if v is not None else word)
                           + (" None passes SCIMAP Pro's adjusted p below 0.05 in any image." if flat else ""),
                           marker=str(lead["gene"])))
    if len(tops) > 1:
        facts.append(_fact(f"Then {_and(tops[1:3])}."))
    contract = body.get("contract") or {}
    above = [int(v) for v in contract.get("n_above_controls") or []]
    if above:
        facts.append(_fact(f"{_int(sum(above))} {w['features']} are more patterned than the most patterned control "
                           "probe.", tip="The control floor is background, not a test."))
    elif contract.get("n_controls") == 0:
        facts.append(_fact("No control probes to compare against: this ranks, it does not test."))
    if view_id == "tissue" and tops:
        facts.insert(1, _fact(f"The map shows {tops[0]}, the top {w['feature']}.", marker=tops[0]))
    caveat = _fact(f"Each type's mean was taken out first, within {contract['within']}.") \
        if contract.get("within") else None
    flat = (body.get("contract") or {}).get("patterned") == 0 and not image
    # No clear pattern: no compartment is read into the most patterned one.
    could = _could(f"{lead['gene']} may mark a tissue compartment; a pattern can also follow where {w['units']} are "
                   "dense, or where one cell type gathers.", marker=str(lead["gene"])) if lead and not flat else None
    return _fit(facts, [caveat], could)


def _regions_across(view_id, body, opts, entry, mode):
    """Cell composition's split, tested across the patients: what is higher and lower in the region shown."""
    from plexora.plugins.scimap.server import headlines

    contract = body.get("contract") or {}
    across, beside = contract.get("across") or {}, contract.get("reference") or "the whole image"
    rows, name = body.get("regions") or [], _labels_namer("composition", body)
    region = (opts or {}).get("region") or (contract.get("lead") or [None])[0]
    if view_id in ("contrast", "patients") and any(r["region"] == region for r in rows):
        rows = [r for r in rows if r["region"] == region]
    unit = across.get("unit") or "image"
    read = bool(across.get("can_reach_alpha"))
    dense = contract.get("measure") == "density"
    what = "cells per mm²" if dense else "share"

    def amount(v):
        return f"{v:,.3g}" + ("" if dense else "%")

    def said(r):
        sides = f" ({amount(r['there'])} against {amount(r['beside'])})" if r.get("there") is not None else ""
        many = r["higher"] if r["log_ratio"] > 0 else r["lower"]
        return _fact(f"{_cap(name(r['type']))}: {headlines.times(r['log_ratio'])} the {what} in {r['region']} as in "
                     f"{beside}{sides}, {'higher' if r['log_ratio'] > 0 else 'lower'} in {many} of {r['n']} {unit}s.",
                     tip="Median of the images." if sides else None, group=str(r["type"]))

    facts, caveats = [], []
    if view_id == "patients":
        kind = (opts or {}).get("feature") or (contract.get("lead") or [None, None])[1]
        held = next((r for r in rows if r["type"] == kind), None)
        if held:
            facts.append(said(held))
            if read and held.get("p_adjusted") is not None:
                facts.append(_fact(f"Adjusted p {headlines.p_text(held['p_adjusted'])} across {held['n']} {unit}s."
                                   if held["p_adjusted"] < headlines.ALPHA else
                                   f"No difference shown (adjusted p {headlines.p_text(held['p_adjusted'])})."))
    else:
        passing = sorted((r for r in rows if read and r.get("p_adjusted") is not None
                          and r["p_adjusted"] < headlines.ALPHA), key=lambda r: r["log_ratio"])
        if passing:
            facts.append(said(passing[0]))
            if len(passing) > 1:
                facts.append(said(passing[-1]))
        rest = [r for r in rows if r.get("p_adjusted") is not None and r not in passing]
        if read and rest:
            facts.append(_fact(f"No difference shown: {_and([name(r['type']) for r in rest[:4]])}"
                               + (f" and {len(rest) - 4} more" if len(rest) > 4 else "") + "."))
        small = contract.get("too_small") or []
        if small:
            caveats.append(_fact(f"Left out for too few cells: {_and(small[:3])}"
                                 + (f" and {len(small) - 3} more" if len(small) > 3 else "") + "."))
    could = _could("A type that is rarer in a region may be kept out of it, or have no room there: the count does not say "
                   "which.")
    return _fit(facts, caveats, could)


def _regions(tool_id, view_id, body, opts, entry, mode):
    w = _words(mode)
    from plexora.plugins.scimap.server import headlines

    table = body.get("table") or {}
    keys = [c.get("key") for c in table.get("columns") or []]
    rows = [dict(zip(keys, r)) for r in table.get("rows") or []]
    contract = body.get("contract") or {}
    image = _image_of(opts, entry)
    if image:
        rows = [r for r in rows if str(r.get("image")) == image] or rows
    facts = []
    if tool_id == "region_expression":
        ranked = sorted((r for r in rows if _finite(r.get("logFC")) is not None), key=lambda r: -abs(r["logFC"]))
        if contract.get("passing"):
            ranked = [r for r in ranked if (_finite(r.get("pval_adj")) if _finite(r.get("pval_adj")) is not None else 1)
                      < (contract.get("alpha") or 0.05)]
        elif contract.get("passing") == 0:
            ranked = []
        kinds = contract.get("within") or "cellType"
        if view_id == "patients" and (opts or {}).get("feature"):
            ranked = [r for r in ranked if r.get("feature") == opts["feature"]
                      and (not opts.get("within") or str(r.get(kinds)) == opts["within"])]
        target, ref = contract.get("target") or "the target ROI", contract.get("reference") or "the reference"
        for r in ranked[:2]:
            x = math.exp(abs(float(r["logFC"])))
            word = "higher" if r["logFC"] > 0 else "lower"
            within = f" in {r[kinds]}" if r.get(kinds) not in (None, "", "nan") else ""
            facts.append(_fact(f"{r.get('feature')}{within} is {_mult(x)} {word} in {target} than in {ref}.",
                               tip=f"log fold change (natural log) {float(r['logFC']):.2f}.",
                               marker=str(r.get("feature"))))
        g = headlines.gate({"canReachAlpha": contract.get("can_reach_alpha"), "minP": contract.get("min_p"),
                            "alpha": contract.get("alpha")}, hand=contract.get("drawn_by_hand"))
        caveat = _fact("With this design the test cannot reach p below 0.05: this describes.") if g["note"] else \
            _fact(f"{contract.get('passing') or 0} of {len(rows)} {'pairs of marker and cell type' if contract.get('within') else w['features']} "
                  "pass an adjusted p below 0.05.") \
            if "passing" in contract else None
        lead = ranked[0] if ranked else None
        wide = next((e for e in contract.get("everywhere") or [] if e[0] == str((lead or {}).get("feature"))), None)
        if wide:
            facts.append(_fact(f"{wide[0]} is {wide[1]} in {wide[2]} cell types at once.", marker=wide[0]))
        could = _could(f"{lead.get('feature')} may read {'higher' if lead['logFC'] > 0 else 'lower'} there because of the "
                       "cells beside: a cell catches some of its neighbors' signal.",
                       marker=str(lead.get("feature"))) if lead else None
        return _fit(facts, [caveat, _unit(body, mode) if contract.get("drawn_by_hand") else None], could)
    readable = [r for r in rows if _finite(r.get("log2Ratio")) is not None and not headlines._floored(r)]  # noqa: SLF001
    up = max((r for r in readable if r["log2Ratio"] > 0), key=lambda r: r["log2Ratio"], default=None)
    down = min((r for r in readable if r["log2Ratio"] < 0), key=lambda r: r["log2Ratio"], default=None)
    tip = "Observed over expected count (log ratio); expected from the ROI's size and the image's mix."
    name = _labels_namer(tool_id, body)
    for r, word in ((up, "more"), (down, "less")):
        if r is None:
            continue
        where = f" ({r['image']})" if r.get("image") not in (None, "") and not image else ""
        said = (f"is {_fold(r['log2Ratio'])[0]} more common" if word == "more" else
                f"is less common")
        tail = "" if word == "more" else f" ({_times(r['log2Ratio'])})"
        facts.append(_fact(f"{_cap(name(r.get('feature')))} {said} in {r.get('roi')}{where} than expected{tail}.",
                           tip=tip, group=str(r.get("feature")), image=r.get("image")))
    caveats = []
    if contract.get("floored"):
        caveats.append(_fact(f"{contract['floored']} pairs rest on fewer than 3 {w['units']} and are not read."))
    small = contract.get("too_small") or []
    if small:
        caveats.append(_fact(f"Left out for too few {w['units']}: {_and(small[:3])}."))
    caveats.append(_unit(body, mode) if contract.get("drawn_by_hand") else None)
    lead = up or down
    could = _could(f"{_cap(name(lead.get('feature')))} may gather in {lead.get('roi')}; an ROI drawn by eye, and cells "
                   "side by side in it, are not independent.", group=str(lead.get("feature"))) if lead else None
    return _fit(facts, caveats, could)


def _table_rows(body) -> list:
    table = (body or {}).get("table") or {}
    keys = [c.get("key") for c in table.get("columns") or []]
    return [dict(zip(keys, r)) for r in table.get("rows") or []]


def _zone_shared(tool_id, view_id, body, w):
    """The facts of a Proximity score's views against chance: `(facts, caveats, could)`."""
    from plexora.plugins.scimap.server import headlines

    shared, name = body["shared"], _labels_namer(tool_id, body)
    whole, across = shared["whole"], shared.get("across") or {}
    names = _and([name(k) for k in body.get("kinds") or []])
    read = bool(across.get("can_reach_alpha"))
    held = shared.get("fixed")
    passes = read and (whole.get("p_adjusted") or 1) < headlines.ALPHA and (whole.get("log2") or 0) > 0

    def said(r):
        p = f" (adjusted p {headlines.p_text(r['p_adjusted'])})" if read and r.get("p_adjusted") is not None else ""
        return f"{headlines.times(r['log2'])} what chance gives{p}"

    facts, caveats = [], []
    if view_id == "against":
        scored = {k: v for k, v in shared["images"].items() if v.get("log2") is not None}
        big = max(scored, key=lambda k: scored[k]["zone"] / max(scored[k]["cells"], 1), default=None)
        facts.append(_fact(f"{_int(whole['above'])} of {_int(whole['images'])} {w['sample']}s are above the line.",
                           tip="Their zone is larger than chance gives."))
        if big:
            r = scored[big]
            facts.append(_fact(f"{big} has the largest zone: {_pct(100 * r['zone'] / r['cells'])} of its {w['units']}, "
                               f"where chance gives {_pct(100 * r['expected'] / r['cells'])}.", image=big))
        caveats.append(_fact(f"The further right, the more of these cells the {w['sample']} has. Only the height "
                             "above the line is about where they are."))
    elif view_id == "byradius":
        rows = [r for r in shared.get("radii") or [] if r.get("log2") is not None]
        if rows:
            first, last = rows[0], rows[-1]
            facts.append(_fact(f"All of them together: {headlines.times(first['log2'])} chance at the smallest radius, "
                               f"{headlines.times(last['log2'])} at the largest."))
            if read:
                n = sum(1 for r in rows if (r.get("p_adjusted") or 1) < headlines.ALPHA and r["log2"] > 0)
                facts.append(_fact(f"It passes the test at {n} of {len(rows)} radii.", tip=across.get("test")))
        caveats.append(_fact("Every line nears chance as the radius grows: a wide neighborhood holds nearly every "
                             "type."))
    else:
        if whole.get("log2") is not None:
            facts.append(_fact(f"All together: {said(whole)}.", tip=across.get("test")))
        pairs = [r for r in shared["pairs"] if r.get("log2") is not None]
        if len(pairs) > 1:
            top = max(pairs, key=lambda r: r["log2"])
            facts.append(_fact(f"Of the pairs, {top['key']} is furthest above: {said(top)}."))
        if across and not read:
            caveats.append(_fact(f"With {across['n']} {across['unit']}s the test cannot reach p below 0.05: this "
                                 "describes."))
    caveats.append(_fact(f"{_and([_cap(name(f)) for f in held])} held in place when chance was worked out." if held else
                         "Types kept out of one structure, such as tumor nests, meet more for that alone; Held in "
                         "place leaves that out."))
    could = _could(f"{_cap(names)} may gather in one niche; it does not show that they touch or signal.") \
        if passes else None
    return facts, caveats, could


def _proximity(tool_id, view_id, body, opts, entry, mode):
    """Proximity score: the images with the largest and smallest zone, the chosen types' share in it, and whether the
    zone is more than chance."""
    w = _words(mode)
    if body.get("shared") and view_id in ("samples", "against", "byradius"):
        return _fit(*_zone_shared(tool_id, view_id, body, w))
    rows = [r for r in _table_rows(body) if _finite(r.get("volume")) is not None]
    image = _image_of(opts, entry)
    if image and view_id == "tissue":
        rows = [r for r in rows if str(r.get("image")) == image] or rows
    name = _labels_namer(tool_id, body)
    names = _and([name(k) for k in body.get("kinds") or []] or ["the chosen types"])
    facts = []
    tip = "Cells whose neighborhood holds every chosen type, over all cells (the proximity volume)."
    if len(rows) == 1:
        r = rows[0]
        facts.append(_fact(f"{_pct(r['volume'])} of the {w['units']} in {r['image']} sit where {names} meet.",
                           tip=tip, image=r["image"]))
    elif rows:
        hi = max(rows, key=lambda r: r["volume"])
        lo = min(rows, key=lambda r: r["volume"])
        facts.append(_fact(f"{hi['image']} has the largest zone: {_pct(hi['volume'])} of its {w['units']}.", tip=tip,
                           image=hi["image"]))
        facts.append(_fact(f"{lo['image']} has the smallest: {_pct(lo['volume'])}.", image=lo["image"]))
    lead = max(rows, key=lambda r: _finite(r.get("density")) or 0) if rows else None
    if lead is not None and _finite(lead.get("density")) is not None:
        facts.append(_fact(f"In {lead['image']}, {_pct(lead['density'])} of the {names} {w['units']} are in the zone.",
                           tip="The chosen types' cells in the zone, over all their cells (the proximity density).",
                           image=lead["image"]))
    caveat = _fact("A larger zone here may only mean more of these cells; Against chance takes that out."
                   ) if body.get("shared") else _fact(
        "Nothing here is compared with chance, so it tests nothing; Cell–cell interaction tests "
        "whether these kinds meet more often than chance.", tip="No p-value is computed.")
    could = _could(f"{_cap(names)} may share an interface in the images with a large zone; a type that is simply "
                   "common reaches more of the tissue.") if rows else None
    return _fit(facts, [caveat], could)


#: What a red square could mean, on a polarization heatmap of every pair.
POLAR_COULD = ("Could mean a marker gathered on the side facing a neighbor, as at a synapse. A whole row one way is "
               "where the marker sits, such as the edge of a nest.")


def _polarization(tool_id, view_id, body, opts, entry, mode):
    """Cell polarization: the pair with the largest effect and what it rests on; measured only, how many cells
    carry a vector. The arrows' colour is said apart from the tested effect."""
    w = _words(mode)
    facts = []
    if not body.get("tested"):
        rows = [r for r in body.get("measured") or [] if r.get("measured")]
        for r in sorted(rows, key=lambda r: -r["measured"])[:2]:
            of = f" of {r['cells']:,}" if r.get("cells") else ""
            facts.append(_fact(f"{r['measured']:,}{of} {w['units']} carry a {r['marker']} vector.",
                               tip="Cells too dim, crowded by a bright neighbor or on the image edge are left out."))
        caveat = _fact("Measured only: this step ran before Cell polarization tested marker pairs; run it again.")
        return _fit(facts, [caveat], None)
    from plexora.plugins.scimap.server import headlines

    contract = body.get("contract") or {}
    marker = opts.get("polar_marker") or contract.get("marker")
    toward_column = body.get("toward_column")
    toward = (lambda t: str(t)) if toward_column else (lambda t: f"the cells carrying {t}")
    pairs = [p for p in body.get("pairs") or [] if p.get("marker") == marker and _finite(p.get("effect")) is not None]
    many = int(contract.get("n_images") or 1) > 1
    hi = None
    across = contract.get("across") or {}
    if many and across.get("n") and view_id in ("matrix", "groups"):
        # What passed the test across the images, not the largest of what did not.
        passes = [p for p in body.get("passes") or [] if (p.get("group") == "all") == (view_id == "matrix")
                  and (view_id == "matrix" or p.get("marker") == marker)]
        group_column = body.get("group_column")
        for way, sign in (("toward", 1), ("away from", -1)):
            rows = {}
            for p in passes:
                if p["effect"] * sign > 0:
                    rows.setdefault((p["marker"], p.get("group")), []).append(str(p["toward"]))
            for (m, g), what in sorted(rows.items(), key=lambda kv: -len(kv[1]))[:2]:
                within = f" in {headlines.feature_name(g, group_column)}" if g not in (None, "all") else ""
                named = _and(what[:3] + ([f"{len(what) - 3} more"] if len(what) > 3 else []))
                facts.append(_fact(f"{m}{within} points {way} " + ("" if toward_column else "the cells carrying ")
                                   + f"{named}."))
        n, name = int(across["n"]), str(across.get("unit") or "image")
        if not facts:
            what = "pair" if view_id == "matrix" else f"pair of {marker}"
            facts.append(_fact(f"No {what} passes an adjusted p below {headlines.ALPHA:g} across {n} "
                               f"{headlines.plural(n, name)}. The largest scores are gray."))
        unit = _fact(f"A square is the mean over images; its p tests that mean across {n} {headlines.plural(n, name)}.")
        return _fit(facts, [unit], _could(POLAR_COULD))
    if many and view_id == "byimage":
        return _fit([_fact("Each square is this image's own score, tested over spatial blocks of its cells.")], [],
                    _could(POLAR_COULD))
    pair = next((p for p in pairs if p.get("toward") == (opts.get("polar_toward") or contract.get("toward"))), None)
    if many and pair and view_id in ("profile", "rose", "tissue", "overlay") \
            and (opts.get("polar_group") or "all") == "all":
        p, seen = _finite(pair.get("p_adjusted")), int(pair.get("images") or 0)
        tail = f"; adjusted p {headlines.p_text(p)} across " \
               f"{headlines.count(int(pair.get('n_replicates') or 0), str(across.get('unit') or 'image'))}" \
            if p is not None and across.get("n") else ""
        way = "toward" if pair["effect"] > 0 else "away from"
        said = _fact(f"{marker} points {way} {toward(pair['toward'])} (mean score {pair['effect']:+.3f}"
                     + (f" over {headlines.count(seen, 'image')}" if seen else "") + f"{tail}).",
                     tip="Signed-rank of the mean score against 0, corrected over every pair tested.")
        if view_id in ("tissue", "overlay"):
            unit = _fact("Arrow color is how squarely a cell faces the neighbors carrying the other. The test averages "
                         "that times the cell's strength.")
        elif view_id == "rose":
            unit = _fact("0° is straight at those neighbors. The rose draws every scored cell and tests nothing.")
        else:
            unit = _fact("Contact fades with distance: past the touching cells the score should fall to 0.")
        return _fit([said], [unit], _could(f"{marker} may gather on the side facing {toward(pair['toward'])}, as at a "
                                           "synapse. Facing is not signaling.") if pair["effect"] > 0 else None)
    if pairs:
        hi = max(pairs, key=lambda p: p["effect"])
        lo = min(pairs, key=lambda p: p["effect"])
        mean = "a mean score" if many else "score"
        if hi["effect"] > 0:
            facts.append(_fact(f"{marker} points most toward {toward(hi['toward'])} ({mean} {hi['effect']:+.3f}).",
                               tip="The score is each cell's vector projected on the direction of its neighbors "
                                   "that carry the other, in units of polarization strength, after removing its "
                                   "block's mean direction and the lean every cell has toward its neighbors."))
        if lo["effect"] < 0 and lo is not hi:
            facts.append(_fact(f"It points most away from {toward(lo['toward'])} ({mean} {lo['effect']:+.3f})."))
    if many and across.get("n"):
        n, name = int(across["n"]), str(across.get("unit") or "image")
        p = _finite((hi or {}).get("p_adjusted"))
        if p is not None and contract.get("p_read") and view_id not in ("images", "byimage"):
            facts.append(_fact(f"Toward {toward(hi['toward'])}, adjusted p {headlines.p_text(p)} across "
                               f"{int(hi.get('n_replicates') or n)} {headlines.plural(n, name)}.",
                               tip="Signed-rank of the mean score against 0, corrected over every pair tested."))
        unit = _fact("Each square is one image, tested over spatial blocks of its cells." if view_id in
                     ("images", "byimage") else
                     f"A square is the mean over images; its p tests that mean across {n} "
                     f"{headlines.plural(n, name)}.")
    else:
        unit = _fact("Each image is tested on its own, over spatial blocks of it, against a small minimum effect" +
                     ("; across images the heatmap shows the mean and no p-value." if many else "."))
    if view_id in ("tissue", "overlay"):
        unit = _fact("Arrow color is how squarely a cell faces the neighbors carrying the other. The test averages "
                     "that times the cell's strength.")
    could = _could(f"{marker} may gather on the side facing {toward(hi['toward'])}, as at a synapse; spill from a "
                   "bright neighbor or a stain gradient can also make arrows point one way.") \
        if hi is not None and hi["effect"] > 0 else None
    return _fit(facts, [unit], could)


def _patch_facts(tool_id, view_id, body, opts, entry, w):
    """The facts of a Cell aggregates view once its patches are counted and compared with chance."""
    from plexora.plugins.scimap.server import headlines

    found, name = body["patches"], _labels_namer(tool_id, body)
    types, across = {r["key"]: r for r in found["types"]}, found.get("across") or {}
    scored = [r for r in found["types"] if r.get("beyond") is not None]
    read = bool(across.get("can_reach_alpha"))
    pick = types.get(str((opts or {}).get("feature") or "")) or (scored[0] if scored else None)
    held = found["fixed"]

    def above(r):
        p = f" (adjusted p {headlines.p_text(r['p_adjusted'])})" if read and r.get("p_adjusted") is not None else ""
        return f"{headlines._points(r['beyond'])} points above chance{p}"  # noqa: SLF001

    facts, caveats, could = [], [], None
    rows = [r for r in _table_rows(body) if r.get("type") is not None]
    if view_id in ("tissue", "overlay"):
        image = _image_of(opts, entry)
        mine = sorted([r for r in rows if str(r["image"]) == str(image) and r.get("patches")],
                      key=lambda r: -(r.get("largest") or 0))
        for r in mine[:2]:
            facts.append(_fact(f"{_cap(name(r['type']))}: {headlines.count(r['patches'], 'patch', 'patches')} in {image}, "
                               f"the largest {headlines.count(r['largest'], w['unit'])}.", image=image, group=r["type"]))
        if image and not mine:
            facts.append(_fact(f"No patch in {image} at these settings.", image=image))
        caveats.append(_fact("One image, read by eye. Samples says whether a type gathers more than by chance."))
    elif view_id == "against" and pick:
        facts.append(_fact(f"{_int(pick['above'])} of {_int(pick['scored'])} {w['sample']}s are above the line.",
                           tip="More of the type's cells are in a patch than chance gives."))
        caveats.append(_fact(f"The further right, the more of these cells the {w['sample']} has. Only the height above "
                             "the line is about how they stand."))
    elif view_id == "byimage":
        value = str((opts or {}).get("patch_value") or "share")
        shown = [r for r in found["types"] if r.get("share") is not None]
        if value == "beyond" and scored:
            facts.append(_fact(f"{_cap(name(scored[0]['key']))} is furthest above chance: a median "
                               f"{headlines._points(scored[0]['beyond'])} points."))  # noqa: SLF001
        elif value == "patches" and shown:
            top = max(shown, key=lambda r: r["patches"])
            facts.append(_fact(f"{_cap(name(top['key']))} forms the most patches: {_int(top['patches'])} in "
                               f"{_int(top['images_with'])} of {_int(top['images'])} {w['sample']}s."))
        elif shown:
            top = max(shown, key=lambda r: r["share"])
            facts.append(_fact(f"{_cap(name(top['key']))} has the most of its cells in a patch: a median "
                               f"{_pct(100 * top['share'])}."))
        if value != "beyond":
            caveats.append(_fact("A common type fills neighborhoods by its numbers alone; Above chance takes that out."))
        if any(r["scored"] < r["images"] for r in found["types"]):
            caveats.append(_fact("Gray: too few cells of the type in that image to say."))
    elif view_id == "patches":
        formed = [r for r in found["types"] if r["patches"]]
        if formed:
            top = max(formed, key=lambda r: r["largest"])
            facts.append(_fact(f"The largest patch is of {name(top['key'])}, in {top['largest_in']}: "
                               f"{headlines.count(top['largest'], w['unit'])}.", image=top["largest_in"], group=top["key"]))
            facts.append(_fact("Most patches are small: the median holds " + _and(
                [f"{_int(r['median'])} ({name(r['key'])})" for r in sorted(formed, key=lambda r: -r["patches"])[:2]])
                + f" {w['units']}."))
        caveats.append(_fact(f"Patches under {_int(found['least'])} {w['units']} are left out (Smallest patch)."))
    elif view_id == "settings" and pick:
        rows = [r for r in found["settings"].get(pick["key"]) or [] if r[2] is not None]
        if rows and read:
            n = sum(1 for r in rows if r[2] > 0 and r[3] is not None and r[3] < headlines.ALPHA)
            facts.append(_fact(f"{_cap(name(pick['key']))} is above chance at {n} of {len(rows)} settings.",
                               tip=across.get("test")))
        low = [r for r in rows if r[2] <= 0]
        if low:
            facts.append(_fact(f"From {min(r[1] for r in low):g}% purity the median {w['sample']} can be at chance: few "
                               "places are that pure."))
        caveats.append(_fact("Choose the purity and radius before looking at the result, and quote both."))
    elif scored:
        for r in scored[:2]:
            facts.append(_fact(f"{_cap(name(r['key']))}: {above(r)}.", tip=across.get("test")))
        if across and not read:
            caveats.append(_fact(f"With {across['n']} {across['unit']}s the test cannot reach p below 0.05: this "
                                 "describes."))
    if view_id in ("samples", "against", "settings"):
        caveats.append(_fact(f"{_and([_cap(name(f)) for f in held])} held in place when chance was worked out." if held
                             else "Types kept out of one structure, such as tumor nests, form patches for that alone; "
                                  "Held in place leaves that out."))
        lead = pick if view_id != "samples" else (scored[0] if scored else None)
        if lead and read and (lead.get("p_adjusted") or 1) < headlines.ALPHA and lead["beyond"] > 0:
            could = _could(f"{_cap(name(lead['key']))} may form structures of its own; the markers and the "
                           "image say what they are.", group=lead["key"])
    return facts, caveats, could


def _aggregates(tool_id, view_id, body, opts, entry, mode):
    """Cell aggregates: the share of cells in patches, the types that form most, and whether that is more than chance
    (`_patch_facts`)."""
    w = _words(mode)
    if body.get("patches"):
        return _fit(*_patch_facts(tool_id, view_id, body, opts, entry, w))
    contract = body.get("contract") or {}
    types = contract.get("types") or {}
    facts = []
    share = _finite(contract.get("in_aggregates"))
    if share is not None:
        at = f" at {contract['purity']:g}% purity" if isinstance(contract.get("purity"), (int, float)) else ""
        facts.append(_fact(f"{_pct(100 * share)} of the {w['units']} are in a patch that one cell type fills{at}.",
                           tip="A cell is in a patch when one cell type makes up at least the purity share of "
                               "its neighborhood."))
    top = list(types.items())[:2]
    name = _labels_namer(tool_id, body)
    if top:
        # The largest, not "most of them": two of eleven types held 36% of the patch cells.
        facts.append(_fact("Patches of " + _and([name(k) for k, _ in top]) + " hold the most of them.",
                           group=str(top[0][0])))
    caveat = _fact("This thresholds a share and tests nothing; the other cells are below the purity threshold, "
                   "stored as 'non-significant'.")
    could = _could(f"Patches of {name(top[0][0])} may be structures such as nests or aggregates; a type that is "
                   "most of the tissue fills its own neighborhood almost everywhere.", group=str(top[0][0])) \
        if top else None
    return _fit(facts, [caveat], could)


def _hot_shared(tool_id, view_id, body, shown, w):
    """The facts of a Hotspots view about several at once: where they are hot together, and whose hotspots meet more
    than by chance. None for a view of one of them."""
    shared = body.get("shared") or {}
    name = _labels_namer(tool_id, body)
    across, members = shared.get("across") or {}, shared.get("members") or []
    if view_id in ("tissue", "overlay") and members and shown in ("where", "together"):
        held = shared["set"]
        have = [r for r in held["rows"] if r["hot"]]
        facts = [_fact(f"{_int(held['images_with'])} of {_int(held['images'])} {w['sample']}s have {w['units']} where "
                       f"{'all' if shared['least'] == len(members) else 'at least ' + str(shared['least'])} are hot.",
                       tip="Hot for each of them, by the weakest of their p-values.")]
        if have:
            top = max(have, key=lambda r: r["hot"] / max(r["cells"], 1))
            facts.append(_fact(f"{top['image']} has the most: {_int(top['hot'])} {w['units']}.", image=top["image"]))
        return facts, [_fact(f"Hot is relative to each {w['sample']} and to the radius: a larger one finds more "
                             "shared places.")], _could(
            "A shared place may be a structure they build together, or tissue that lets all of them in.")
    if view_id not in ("overlap", "samples"):
        return None
    from plexora.plugins.scimap.server import headlines

    pairs = [r for r in shared.get("pairs") or [] if r.get("log2") is not None]
    if view_id == "samples" and members and len(members) > 2 and shared.get("whole"):
        pairs = [shared["whole"], *pairs]
    if not pairs:
        return None

    def said(r):
        return f"{name(r['a'])} with {name(r['b'])}" if r["b"] else r["a"]

    top = max(pairs, key=lambda r: r["log2"])
    p = f", adjusted p {headlines.p_text(top['p_adjusted'])}" if top.get("p_adjusted") is not None else ""
    facts = [_fact(f"{_cap(said(top))}: hotspots meet {headlines.times(top['log2'])} as often as by chance{p}.",
                   tip=f"{100 * (top.get('overlap') or 0):.2g}% of {w['units']} are hot for both, "
                       f"{100 * (top.get('expected') or 0):.2g}% by chance.")]
    if across.get("can_reach_alpha"):
        passing = sum(1 for r in pairs if (r.get("p_adjusted") or 1) < headlines.ALPHA and r["log2"] > 0)
        facts.append(_fact(f"{passing} of {len(pairs)} pass across {across['n']} {across['unit']}s, each counted once.",
                           tip=across.get("test")))
    elif across:
        facts.append(_fact(f"With {across['n']} {across['unit']}s the test cannot reach p below 0.05: this describes."))
    held = shared.get("fixed")
    caveat = _fact(f"{_and([_cap(name(f)) for f in held])} kept in place when chance was measured." if held else
                   "Types kept out of one structure, such as tumor nests, meet more for that alone; Held in place "
                   "leaves that out." if not shared.get("marker") else
                   "Chance is two hotspots of these sizes placed independently.")
    return facts, [caveat, _fact("Below chance does not show that two avoid each other: small hotspots rarely meet.")], \
        _could("Hotspots that meet may be one niche; it does not show that the cells touch or signal.")


def _hotspots(tool_id, view_id, body, opts, entry, mode):
    """Hotspots: where the one shown is hot and cold, in which image most, and what the calls are relative to."""
    w = _words(mode)
    if body.get("shared"):
        asked = (opts or {}).get("feature") or ("where" if body["shared"].get("members") else None)
        several = _hot_shared(tool_id, view_id, body, asked, w)
        if several:
            return _fit(*several)
    rows = [r for r in _table_rows(body) if str(r.get("feature")) in {str(n) for n in body.get("names") or ()}]
    pick = (opts or {}).get("feature") if (opts or {}).get("feature") in {str(r.get("feature")) for r in rows} \
        else None
    names = [str(n) for n in body.get("names") or []]
    shown = pick or (names[0] if len(names) == 1 else None)
    if shown is None and rows:
        ranked = sorted({str(r["feature"]) for r in rows},
                        key=lambda f: -sum(int(r.get("hot") or 0) for r in rows if str(r["feature"]) == f))
        shown = ranked[0]
    mine = [r for r in rows if str(r.get("feature")) == shown]
    facts = []
    hot, cold = sum(int(r.get("hot") or 0) for r in mine), sum(int(r.get("cold") or 0) for r in mine)
    cells = sum(int(r.get("cells") or 0) for r in mine)
    said = _labels_namer(tool_id, body)(shown) if shown is not None else shown
    if mine:
        facts.append(_fact(f"{_cap(said)}: {_int(hot)} {w['units']} are hot (it is concentrated around them) and "
                           f"{_int(cold)} cold (sparse around them), of {_int(cells)}.",
                           tip="Getis-Ord Gi*, each cell's neighborhood against the rest of its image.",
                           group=shown))
        top = max(mine, key=lambda r: _finite(r.get("pct_hot")) or 0)
        if len(mine) > 1 and _finite(top.get("pct_hot")):
            facts.append(_fact(f"{top['image']} has the most: {_pct(top['pct_hot'])} of its {w['units']} hot.",
                               image=top["image"]))
    alpha = (body.get("contract") or {}).get("alpha")
    caveat = _fact(f"Calls are at a false discovery rate of {alpha:g} within each {w['sample']}; neighboring "
                   f"{w['units']} share neighbors, so they are not independent." if isinstance(alpha, (int, float))
                   else "Calls are made within each image; neighboring cells share neighbors.")
    could = _could(f"The hot area of {said} may be a focus or a compartment; tissue with no structure still "
                   "gives a few calls.", group=shown) if mine else None
    return _fit(facts, [caveat], could)


def _trends(view_id, body, opts, entry, mode):
    """Distance gradients tested across patients: the trend on show, how many agree, and what else it could be."""
    from plexora.plugins.scimap.server import headlines

    w = _words(mode)
    found = body.get("trends") or []
    unit = str(body.get("tested_unit") or w["sample"])
    many = headlines.plural(2, unit)
    shows = (entry or {}).get("shows") or {}
    ref = _labels_namer("gradients", {**body, "label_column": None})(body.get("reference"))
    alpha = (body.get("contract") or {}).get("alpha") or 0.05
    typed = any(t["cells"] != "all" for t in found)
    carrier = {t["marker"]: t["cells"] for t in found if t.get("carrier")}
    pick, within = (opts or {}).get("feature"), shows.get("within") or (opts or {}).get("within")
    within = "all" if within == "All cells" else within
    facts, could = [], None
    if view_id == "trends":
        kept = [t for t in found if t["p"] is not None and t["p"] < alpha]
        facts.append(_fact(f"{_int(len(kept))} of {_int(len(found))} trends hold across the {many}."))
        clean = [t for t in kept if not t["light"]]
        for way, sign in (("higher near", -1), ("higher far from", 1)):
            mine = [t for t in clean if t["median"] * sign > 0 and (t["cells"] != "all" or not typed)][:3]
            if mine:
                named = _and([t["marker"] + (f" in {t['cells']}" if typed else "") for t in mine])
                facts.append(_fact(f"{headlines._capital(way)} {ref}: {named}.", group=mine[0]["marker"]))  # noqa: SLF001
        light = list(dict.fromkeys(t["marker"] for t in kept if t["light"]))
        caveat = _fact(f"{_and(light[:3])}: brighter in {ref} itself, so its light on the cells beside it could look "
                       "the same." if light else
                       f"A {w['feature']} that peaks partway out reads as no trend; see it against distance.")
        return _fit(facts, [caveat], None)
    mine = next((t for t in found if t["marker"] == pick and t["cells"] == within), None) or (
        found[0] if found and not pick else None)
    if mine is None:
        return _fit([_fact(f"Too few {many} to test this trend.")], [], None)
    said = mine["marker"] + (f" in {mine['cells']}" if mine["cells"] != "all" else " in all cells" if typed else "")
    falls = mine["median"] < 0
    held = mine["p"] is not None and mine["p"] < alpha
    facts.append(_fact(f"{said} {'falls' if falls else 'rises'} with distance in "
                       f"{_int(mine['near'] if falls else mine['far'])} of {_int(mine['n'])} {many} (median trend "
                       f"{mine['median']:+.2f}).", group=mine["marker"]))
    facts.append(_fact((f"The {many} agree" if held else f"The {many} do not agree enough to say")
                       + f": adjusted p {headlines.p_text(mine['p'])}."))
    every = next((t for t in found if t["marker"] == mine["marker"] and t["cells"] == "all"), None)
    if every and held and mine["cells"] != "all" and (every["p"] or 1.0) < alpha and every["median"] * mine["median"] < 0:
        facts.append(_fact("Over all cells it goes the other way: that is the mix of cells."))
    if mine["light"]:
        caveat = _fact(f"{ref} itself is brighter in it than the cells beside it: its light could look the same.")
    elif mine["cells"] != "all" and carrier.get(mine["marker"], mine["cells"]) != mine["cells"]:
        caveat = _fact(f"{carrier[mine['marker']]} cells carry more {mine['marker']}: light from one beside these "
                       "cells could make the trend.")
    elif mine["cells"] == "all":
        caveat = _fact("Over all cells a trend can come from which cells are there. Read it inside a cell type.")
    else:
        caveat = _fact("The rank trend says which way, not how much; read the size on the vertical axis.")
    if held and not mine["light"]:
        could = _could(f"{said} may follow {ref}; a neighbor's light, or staining that changes across the "
                       f"{w['sample']}, can look the same.", group=mine["marker"])
    return _fit(facts, [caveat], could)


def _gradients(tool_id, view_id, body, opts, entry, mode):
    if body.get("trends"):
        return _trends(view_id, body, opts, entry, mode) if view_id in ("trends", "profile", "samples") else \
            _fit([], [], None)
    return _own_trends(tool_id, view_id, body, opts, entry, mode)


def _own_trends(tool_id, view_id, body, opts, entry, mode):
    """Distance gradients: for the marker on show, which way it moves with distance in how many images, the image
    where it moves most, the images left out, and what a rank trend cannot see."""
    w = _words(mode)
    rows = _table_rows(body)
    names = [str(n) for n in body.get("names") or []]
    pick = (opts or {}).get("feature")
    shown = pick if pick in names else (names[0] if names else None)
    ref = _labels_namer(tool_id, body)(body.get("reference")) if body.get("reference") not in (None, "") \
        else "the structure"
    mine = [r for r in rows if str(r.get("feature")) == shown and _finite(r.get("rho")) is not None]
    facts = []
    if mine:
        # Which way each image's trend points and how large it is: described, with no p over its cells.
        tip = "A rank trend of the cells' values against their distance, in each image on its own. Not tested."
        falls = [r for r in mine if r["rho"] < 0]
        most, way = (falls, f"higher near {ref}") if 2 * len(falls) >= len(mine) else \
            ([r for r in mine if r["rho"] > 0], f"lower near {ref}")
        sizes = " and ".join(f"{r['rho']:+.2f}" for r in most) if len(most) <= 2 else \
            f"{min(r['rho'] for r in most):+.2f} to {max(r['rho'] for r in most):+.2f}"
        facts.append(_fact(f"{shown} is {way} in {_int(len(most))} of {_int(len(mine))} {w['sample']}s "
                           f"(rank trend {sizes}).", tip=tip, group=shown))
        top = max(mine, key=lambda r: abs(r["rho"]))
        if len(mine) > 2:
            facts.append(_fact(f"It moves most in {top['image']} (rank trend {top['rho']:+.2f}).",
                               image=str(top["image"])))
    left = [str(i) for i in body.get("left_out") or []]
    if left:
        facts.append(_fact(f"Left out: {_and(left[:3])}{' and more' if len(left) > 3 else ''}, with no {ref} "
                           f"{w['units']} or too few {w['units']}."))
    caveat = _fact(f"A steady rise or fall only: a {w['feature']} that peaks partway out reads as no trend, so "
                   f"look at the profile. Each {w['sample']} is measured on its own.")
    could = _could(f"{shown} may follow the {ref} structure, such as {w['units']} kept out of it or drawn to its "
                   f"edge; a gradient of staining across the {w['sample']} looks the same.", group=shown) \
        if mine else None
    return _fit(facts, [caveat], could)


def _region_edge(tool_id, body, w):
    """Boundaries around one region: the cell types that pass on each side of its edge, how many patients agree, and
    how much of the region is edge."""
    from plexora.plugins.scimap.server.headlines import ALPHA, times

    contract, focus = body["contract"], str(body["focus"])
    across = contract.get("across") or {}
    name = _labels_namer(tool_id, body)
    unit = f"{across.get('unit') or w['sample']}"
    facts = []
    for place, where in (("outer edge", f"Just outside {focus}"), ("inner edge", f"Just inside {focus}")):
        rows = sorted((r for r in body.get("edges") or () if r["place"] == place), key=lambda r: -abs(r["log_ratio"]))
        hits = [r for r in rows if r.get("p_adjusted") is not None and r["p_adjusted"] < ALPHA]
        if hits:
            said = _and([f"{'more' if r['log_ratio'] > 0 else 'fewer'} {name(r['type'])} ({times(r['log_ratio'])})"
                         for r in hits[:3]])
            more = f", and {len(hits) - 3} more" if len(hits) > 3 else ""
            facts.append(_fact(f"{where}: {said} than expected{more}.", group=str(hits[0]["type"]),
                               tip=f"Adjusted p < {ALPHA:g} across {across.get('n')} {unit}s, each counted once."))
        elif rows and across.get("n_tested"):
            facts.append(_fact(f"{where}: no cell type passes the test."))
    share = _finite(contract.get("edge_share"))
    if share is not None:
        facts.append(_fact(f"{_pct(100 * share)} of the {w['units']} of {focus} are on its inner edge"
                           f"{' (median)' if len(body.get('images') or []) > 1 else ''}."))
    caveat = _fact("Expected is each cell type's share of that whole side. A common type is common at the edge too.")
    could = _could(f"A type short at the outer edge may be kept away from {focus}, or may sit in structures of its own "
                   "further out.")
    return _fit(facts, [caveat], could)


def _boundary(tool_id, view_id, body, opts, entry, mode):
    """Boundaries: the share of cells on an interface, the largest interface and its make-up, and that nothing is
    tested."""
    w = _words(mode)
    if str(view_id).startswith("areas") and body.get("share_of"):
        return _places(tool_id, view_id, body, opts, w)
    if body.get("focus"):
        return _region_edge(tool_id, body, w)
    contract = body.get("contract") or {}
    facts = []
    share = _finite(contract.get("interface"))
    if share is not None:
        facts.append(_fact(f"{_pct(100 * share)} of the {w['units']} sit on an interface between two regions.",
                           tip="A cell is on the interface when enough of its neighbors are in another region."))
    lead = contract.get("lead")
    said = contract.get("lead_said") or []
    if lead:
        region, _, faces = str(lead).partition(" → ")
        # In the headline's words ("cells outside aggregates facing cluster 8 aggregates"), never the stored
        # values ("non-significant facing 8").
        here, there = (said[0], said[1]) if len(said) == 2 else (region, faces)
        facts.append(_fact(f"The largest interface is {here} facing {there}: "
                           f"{_int(contract.get('lead_cells'))} {w['units']}.", group=region))
    makeup = contract.get("makeup") or {}
    if makeup:
        kind, part = max(makeup.items(), key=lambda kv: kv[1] or 0)
        named = (contract.get("makeup_said") or {}).get(str(kind)) or _labels_namer(tool_id, body)(kind)
        share = 100 * (part or 0)
        # "Most" only when it is most of them.
        facts.append(_fact((f"Most of its {w['units']} are {named}" if share >= 50 else
                            f"Its largest share is {named}") + f" ({_pct(share)}).", group=str(kind)))
    per = body.get("interface") or {}
    if len(per) > 1:
        shares = {img: v["interface"] / v["cells"] for img, v in per.items() if v.get("cells")}
        if shares:
            hi = max(shares, key=shares.get)
            facts.append(_fact(f"{hi} has the most: {_pct(100 * shares[hi])} of its {w['units']} on an interface.",
                               image=hi))
    caveat = _fact("Nothing is tested: two regions that meet along a long line always have many interface "
                   f"{w['units']}. The radius and the foreign share decide how thick an interface is.")
    edge = said[0] if len(said) == 2 else (lead.split(" → ")[0] if lead else "")
    could = _could(f"The edge of {edge} may be a front where the regions interact; a large region "
                   "has a long edge whatever happens on it.") if lead else None
    return _fit(facts, [caveat], could)


def _mixed_model(tool_id, view_id, body, opts, entry, mode):
    """Mixed model: the clearest differences with their intervals, the patients and images behind them, what p may
    say, and what not fitted means."""
    w = _words(mode)
    contract = body.get("contract") or {}
    rows = [r for r in _table_rows(body) if _finite(r.get("effect")) is not None]
    want = _clean_pick(opts)
    if want:
        rows = [r for r in rows if str(r.get("type")) == want] or rows
    points = any("points" in str(c.get("label")) for c in (body.get("table") or {}).get("columns") or [])
    ref = str(contract.get("reference") or "the reference")
    name = _labels_namer(tool_id, body)
    facts = []
    for r in rows[:2]:
        e = float(r["effect"])
        size = f"{e:+.1f} points of share" if points else f"{e:+.3g}"
        text = f"{_cap(name(r['type']))}: {size} in {r.get('group')} vs {ref}"
        if _finite(r.get("lo")) is not None and _finite(r.get("hi")) is not None:
            text += (f" (95% interval {float(r['lo']):+.1f} to {float(r['hi']):+.1f})" if points else
                     f" (95% interval {float(r['lo']):+.3g} to {float(r['hi']):+.3g})")
        facts.append(_fact(text + ".", tip="The group's fixed effect, with each patient's images sharing a baseline "
                                           "of their own.", group=str(r["type"])))
    per, groups = contract.get("per_group") or [], contract.get("groups") or []
    who = str(contract.get("patient") or "patient")
    unit = _fact(f"It rests on the {who}s: " + ", ".join(f"{n} {g}" for n, g in zip(per, groups))
                 + (f", over {_int(contract['images'])} {w['sample']}s." if contract.get("images") else "."),
                 tip=(body.get("unit") or {}).get("text")) if per and len(per) == len(groups) else None
    if contract.get("drawn_by_hand"):
        p = _fact("These groups were drawn by hand: no p is read.")
    elif contract.get("passing"):
        p = _fact(_passes(contract["passing"], contract.get("n_tests") or 0),
                  tip="p read on the patients, adjusted for testing every row (Benjamini-Hochberg).")
    else:
        p = _fact(f"{_passes(0, contract.get('n_tests') or len(rows))} an adjusted p below 0.05; that does not "
                  "show they are alike.")
    caveat = _fact(f"{_int(contract['not_fitted'])} not fitted: too few {who}s in a group, or no spread to model."
                   ) if contract.get("not_fitted") else None
    lead = rows[0] if rows else None
    could = _could(f"{_cap(name(lead['type']))} may truly differ between the groups. More {w['sample']}s of the same "
                   f"{who}s cannot confirm it; more {who}s can.", group=str(lead["type"])) \
        if lead and (contract.get("passing") or contract.get("drawn_by_hand")) else None
    return _fit(facts, [p, unit, caveat], could)


def _fold_change(tool_id, view_id, body, opts, entry, mode):
    """Fold change: the largest ratios, against what, the types absent from the reference, and that nothing is
    tested."""
    contract = body.get("contract") or {}
    rows = [r for r in _table_rows(body) if _finite(r.get("log2")) is not None]
    rows.sort(key=lambda r: -abs(float(r["log2"])))
    from plexora.plugins.scimap.server import headlines

    floor = headlines.KIND_FLOOR["share"]  # percent, as the table holds the shares
    common = [r for r in rows if (_finite(r.get("share")) or 0) >= floor and (_finite(r.get("ref")) or 0) >= floor]
    seen = set()
    rows = [r for r in (common or rows) if not (str(r.get("type")) in seen or seen.add(str(r.get("type"))))]
    refs = [str(v) for v in contract.get("reference") or ()]
    ref = _and(refs[:2]) if refs else "the reference"
    many = len(body.get("samples") or []) > 1
    name = _labels_namer(tool_id, body)
    facts = []
    for r in rows[:2]:
        where = f" in {r['sample']}" if many else ""
        # "Cluster 3 in Onset: 0.55x its share in Non-diabetic", never "1.8x less than" or "1.0x more than".
        text = f"{_cap(name(r['type']))}{where}: {_times(float(r['log2']))} its share in {ref}"
        if _finite(r.get("share")) is not None and _finite(r.get("ref")) is not None:
            text += f" ({_pct(r['share'])} against {_pct(r['ref'])})"
        facts.append(_fact(text + ".", tip="Its share here divided by its share in the reference.",
                           group=str(r["type"])))
    absent = contract.get("absent_in_reference") or []
    if absent:
        facts.append(_fact(f"Absent from {ref}, so no ratio: {_and([name(a) for a in absent[:3]])}"
                           + (" and more." if len(absent) > 3 else ".")))
    caveat = _fact("One against another: nothing is tested, and a cell type rare in the reference gives a large "
                   "ratio from few cells; read the shares in the table.")
    lead = rows[0] if rows else None
    could = _could(f"{_cap(name(lead['type']))} may differ between these samples; Compare groups says whether that "
                   "holds across samples.", group=str(lead["type"])) if lead else None
    return _fit(facts, [caveat], could)


def _custom_plot(tool_id, view_id, body, opts, entry, mode):
    """A plot or anything else made by the step's code: it can be anything, so nothing is read from it here."""
    return []


def _function(tool_id, view_id, body, opts, entry, mode):
    """A function step (functionstep.py): the first row of a table ranked by p, by its own columns, and whether
    anything was tested between samples. No reading is written for a function, so none is made up."""
    table = body.get("table") or {}
    keys = [c.get("key") for c in table.get("columns") or []]
    facts = []
    rank = next((k for k in ("pval_adj", "p_adj") if k in keys), None)
    if rank and table.get("rows"):
        top = table["rows"][0]
        name = [str(v) for c, v in zip(table["columns"], top) if not c.get("num") and v not in (None, "")][:2]
        p = _finite(top[keys.index(rank)])
        if name and p is not None:
            facts.append(_fact(f"Smallest adjusted p-value: {_and(name)}, {'under 0.001' if p < 0.001 else f'{p:.2g}'}.",
                               tip="The first row of the table."))
    if not (body.get("contract") or {}).get("tested"):
        facts.append(_fact("Describes these cells. Nothing is tested between samples."))
    return _fit(facts, [], None)


_FAMILIES = {"groups": _groups, "nbh_labels": _groups, "expression": _expression, "embedding": _embedding,
             "graph": _graph, "normalized": _normalized, "composition": _composition, "compare": _compare,
             "quality": _quality, "interaction": _interaction, "distance": _distance,
             "neighborhoods": _neighborhoods, "markers": _markers, "svg": _svg, "regions": _regions,
             "association": _association, "survival": _survival, "proximity": _proximity,
             "polarization": _polarization,
             "aggregates": _aggregates, "hotspots": _hotspots, "gradients": _gradients, "boundary": _boundary,
             "mixed_model": _mixed_model, "fold_change": _fold_change, "batch": _batch,
             "function": _function, "custom_plot": _custom_plot,
             "python": _custom_plot, "outline": _custom_plot}
_TOOLS = {"region_expression": _regions}


def in_result(tool_id, view_id, body, *, opts=None, entry=None, mode=None) -> list[dict]:
    """"In your result": 3-5 sentences on the numbers behind one view, each `{kind: computed | hypothesis, text,
    tip?, target?}`. `body` is the step's summary (`results.summarize`), `opts` the panel's settings and `entry`
    the drawn view (`figures.draw`). [] when the view has nothing to read."""
    if not isinstance(body, dict):
        return []
    make = _TOOLS.get(tool_id) or _FAMILIES.get(family_of(tool_id) or "")
    if make is None:
        return []
    try:
        said = make(tool_id, view_id, body, opts or {}, entry or {}, mode)
    except Exception:  # noqa: BLE001 -- the plot never fails for want of its sentences
        return []
    return [s for s in said if s and s.get("text")][:MOST]


def stability(found, tool_id="cluster", mode=None) -> list[dict]:
    """"In your result" for a stability check (`results._stability_verdict`)."""
    from plexora.plugins.scimap.server import headlines, results

    if not isinstance(found, dict) or not found.get("text"):
        return []
    w = _words(mode)
    groups = "neighborhoods" if tool_id == "neighborhoods" else "clusters"
    shuffled = "neighbor mixes" if tool_id == "neighborhoods" else w["features"]
    out = []
    ari, sep = _finite(found.get("seed_ari")), _finite(found.get("separation"))
    seeds = found.get("seeds") or "other"
    if ari is not None:
        same = "nearly the same" if ari >= 0.8 else "mostly the same" if ari >= results.REPRODUCIBLE_ARI else \
            "different"
        out.append(_fact(f"Run again with {seeds} other seeds, the {groups} come out {same}: agreement {ari:.2f} "
                         "out of 1.", tip="Adjusted Rand index between the reseeded runs and these clusters."))
    if sep is not None:
        out.append(_fact(f"The {groups} are {_mult(sep)} as well separated as {groups} made from shuffled "
                         f"{shuffled}.", tip="Silhouette against shuffled data."))
    if found.get("n"):
        out.append(_fact(f"Checked on {_int(found['n'])} {w['units']} sampled across {w['sample']}s; nothing was "
                         "written."))
    verdict = found.get("verdict")
    doubted = sorted({*(found.get("loose") or ()), *(found.get("between") or ())}, key=results._natural)  # noqa: SLF001
    held = found.get("held") or []
    every = {c.get("name") for c in found.get("clusters") or []}
    if doubted:
        # By name, the way the step's text says them (the clusters to check, then those that hold).
        out.insert(0, _fact(results._cluster_sentences(found.get("clusters") or [], {  # noqa: SLF001
            "loose": found.get("loose") or [], "between": found.get("between") or [], "held": held}, groups)[0]
            + ".", tip="Per cluster: the share of its cells a reseeded run keeps together, and the share closer "
                       "to another cluster than to their own."))
    if doubted and held and not set(doubted) >= every:
        out.append(_could(f"{headlines._capital(results._named(held, groups))} may be real populations; "  # noqa: SLF001
                          f"{results._named(doubted, groups)} may be pieces of others or a continuum."))  # noqa: SLF001
    elif verdict == "separated":
        out.append(_could(f"These {groups} may be real populations rather than cuts of a continuum."))
    elif verdict in ("continuum", "unstable"):
        out.append(_could(f"These {groups} may be one population cut into pieces, or a continuum; fewer {groups} "
                          "may read better."))
    return out[:MOST]


def jargon_in(sentences) -> list[str]:
    """The jargon words a list of sentences uses in its text (never in a tip). [] when plain."""
    found = []
    for s in sentences or []:
        text = f" {str(s.get('text') or '').lower()} "
        found += [j for j in JARGON if j in text]
    return found


__all__ = ["HYPOTHESIS", "JARGON", "OBSERVED", "READING_DIR", "check", "decorate", "families", "for_view",
           "in_result", "jargon_in", "line", "load", "look_next", "stability", "tool_entry"]
