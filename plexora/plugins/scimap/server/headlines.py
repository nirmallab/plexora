"""One headline generator for every step's result (A7, RC-9).

Each result gets a *contract* and a headline drawn from it, by the same rules
for every tool:

* **effect first.** The headline names the largest effect in the tool's own
  measure (a share ratio, AUROC, Moran's I, observed over expected), never a
  count of p-values;
* **p as a gate.** A p-value is read only when the test that ran can reach
  `ALPHA` (SCIMAP Pro records `minP` / `canReachAlpha`). When it cannot, the
  result describes, and a large p is never read as "the same". Where cells,
  neighbor pairs or edges are the observations, p is not read at all;
* **the unit in words.** "1 image, 247,636 cells – describes this image";
  "6 patients (3 A, 3 B), each counted once". Cells are never "replicates";
* **thresholds from the data.** The interaction and region count floor
  (fewer than 3 expected, -ln 0.05; never the observed count, since none seen
  where many were expected is avoidance), the control-probe floor for
  spatially variable genes, the label-shuffle expectation for distances;
* **hand-drawn groups describe.** A test grouped by a label drawn by hand on
  this data says so and shows no p (owner D5, BEGINNER-R4-12).

Every number comes from what SCIMAP Pro stored; nothing here is a statistic
of its own, only a choice of which stored number leads.
"""

from __future__ import annotations

import math
import re
import statistics

#: The significance level every gate reads (SCIMAP Pro's `_params.alpha`).
ALPHA = 0.05
#: Fewer than this many expected pairs: a depletion cannot be seen (P(0 | e) =
#: exp(-e) > 0.05 while e < -ln 0.05 ~ 3). On the expected count only: a pair
#: never seen where hundreds were expected is the clearest avoidance there is
#: (COMPUTATIONAL-R5-01). SCIMAP Pro's `pl._utils.COUNT_FLOOR`.
COUNT_FLOOR = 3.0
#: The headline names pairs only among kinds at least this large in a typical
#: image (the median over images): cells, and percent of the image's cells.
#: Smaller kinds stay in the matrix (INTERPRETATION-R5-01, BIOLOGIST-R5-07).
KIND_FLOOR = {"cells": 50, "share": 0.5}
#: Said under every test grouped by labels drawn by hand.
HAND_NOTE = "Groups drawn by hand on this data – describes, does not test."
#: The interaction null in words, and what it cannot tell apart (D8, R4-06).
INTERACTION_NULL = ("Chance is the labels shuffled over the whole image, positions kept; tissue compartments "
                    "produce this too, and being neighbors does not show signalling.")
DISTANCE_NULL = ("Chance is the labels shuffled within each image, positions kept; tissue compartments produce this "
                 "too.")
#: SCIMAP Pro's name (`nullModel`) for chance as shuffled labels. On tissue where cell types sit in clumps (all real
#: tissue) unrelated pairs come out as neighbors less often and farther apart than it 19-90% of the time, and pairs that
#: only share a compartment more often (simulation, 2027-01-01): a result under it is told as what was measured.
LABEL_SHUFFLE = "randomLabels"
#: Said with a result the test across samples passed under that model.
SHUFFLE_SAID = ("Against shuffled labels: cell types in clumps, or sharing a compartment, give this by themselves.")


#: Said with a result the test across samples passed under any other model: none is established for tissue (SCIMAP
#: Pro's `independentPatterns` is experimental, 2027-01-01), so a pair set against chance inside images is a lead.
EXPERIMENTAL_SAID = "Against an experimental chance model: a lead to test between groups of patients, not a finding."


#: Said with any other result set against chance inside each image and tested across them: on real tissue no chance
#: model inside an image gives a sound test across patients (2027-01-01), so it leans and settles nothing.
INSIDE_SAID = "Set against chance inside each image: a lead to test between groups of patients, not a finding."
#: The chance models of the other steps that set a result against chance inside each image (SCIMAP Pro's `null` of
#: `sp.spatialProximityScore`, `sp.spatialAggregate`, `sp.spatialHotspots`' overlap, the share of the tissue and of an
#: edge). Each is read across images against 0, as shuffled labels are, and none keeps what a compartment does.
REACH, LAYOUT, SLID, PLACED, SQUARES, EDGE_DRAW = ("independentReach", "randomLayout", "slidMaps", "placedHotspots",
                                                   "shuffledInSquares", "drawnAlongEdge")


#: The steps whose result is set against chance inside each image, and the model of each: what their plots, tables and
#: switches name the p by. A step's own result says it too, in its contract (`seen_against`, `chance_model`).
INSIDE_STEPS = {"interaction": LABEL_SHUFFLE, "distance": LABEL_SHUFFLE, "proximity": REACH, "aggregates": LAYOUT,
                "hotspots": SLID}
#: Why no plot of such a step grays or drops what fails a cut on that p.
NO_CUT = "Every one is drawn: a p against chance inside images is not evidence."


def chance_said(model) -> str:
    """What is said with a result that passed against chance inside images, under the model it was measured against."""
    model = str(model or LABEL_SHUFFLE)
    return SHUFFLE_SAID if model == LABEL_SHUFFLE else EXPERIMENTAL_SAID if model == "independentPatterns" else INSIDE_SAID


#: A chance model in the words the Research page's evidence says it with, and short, as a table names its p.
CHANCE_WORDS = {LABEL_SHUFFLE: "Against shuffled labels",
                "independentPatterns": "Against each cell type's own pattern, shifted across the tissue, experimental",
                REACH: "Against each type's own reach",
                LAYOUT: "Against a random layout of the cell types",
                SLID: "Against each type's map slid over the others",
                PLACED: "Against hotspots placed independently",
                SQUARES: "Against labels shuffled inside each square",
                EDGE_DRAW: "Against that side's cells drawn at random"}
CHANCE_SHORT = {LABEL_SHUFFLE: "shuffled labels", "independentPatterns": "shifted patterns", REACH: "independent reach",
                LAYOUT: "a random layout", SLID: "slid maps", PLACED: "placed hotspots", SQUARES: "labels shuffled in squares",
                EDGE_DRAW: "a random draw"}


def chance_p(model, adjusted=False) -> str:
    """A table's name for the p of a result set against chance inside each image: "p vs shuffled labels". The table
    keeps that p; no line, note or card gives it as evidence (`seen_against`)."""
    return f"p vs {CHANCE_SHORT.get(str(model or ''), 'chance')}" + (", corrected" if adjusted else "")


def seen_against(contract, model, feature, seen, *, above=0, line=None) -> dict:
    """Marks a step's `contract` as set against chance inside each image under `model`, and read across the images:
    what was seen (`feature`, `seen`: "the zone", "1.4x what chance gives") is what every surface says of it, with no
    p (the how-tested line, the Research card, the assistant's digest and the answer check all read these keys).
    `above`: how many of its results stand above chance, so that one leads where any does. `line`: what was seen as
    one sentence, where the step's own line opens on something else (Hotspots opens on the hot cells)."""
    contract.update(chance_model=model, chance_seen={"feature": feature, "seen": seen, "line": line},
                    chance_above=int(above))
    return contract


def chance_words(model) -> str:
    """"Against shuffled labels"; a model with no words here is "Against chance"."""
    return CHANCE_WORDS.get(str(model or ""), "Against chance")


def chance_model(params, measured=True) -> str | None:
    """The chance model a result was measured against: the one its record names (`nullModel`), else shuffled labels,
    the only one before SCIMAP Pro recorded it. None where nothing was set against chance."""
    return str((params or {}).get("nullModel") or "") or (LABEL_SHUFFLE if measured else None)
#: Labels that name no cell type: no line or map opens on them.
NOT_A_TYPE = frozenset({"unknown", "other", "unassigned", "none", "nan", ""})


def two_types(a, b) -> bool:
    """Whether a pair is of two different named types: not a type with itself, not with its own "(likely)" calls, and
    neither a cell nothing was called. A finding is named from these first: cells of one vessel, or of one nest, are
    next to each other by what they are."""
    a, b = (re.sub(r" \(likely\)$", "", str(k)).lower() for k in (a, b))
    return a != b and not {a, b} & NOT_A_TYPE



# -- small words -------------------------------------------------------------


def _finite(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def none_pass(n, noun="") -> str:
    """" None of 7 pairs passes", or of one " It does not pass"."""
    return " It does not pass" if n == 1 else " " + " ".join(["None of", f"{n:,}", *([noun] if noun else []), "passes"])


def some_pass(hits, n, noun="", alpha=0.05) -> str:
    """" 3 of 7 pairs pass an adjusted p below 0.05.", or of one " Its p is below 0.05."."""
    return f" Its p is below {alpha:g}." if n == 1 else \
        " " + " ".join([f"{hits:,} of {n:,}", *([noun] if noun else []), f"pass an adjusted p below {alpha:g}."])


def plural(n, one, many=None) -> str:
    return one if n == 1 else (many or one + "s")


def count(n, one, many=None) -> str:
    return f"{n:,} {plural(n, one, many)}" if isinstance(n, int) else f"{n} {many or one + 's'}"


def p_text(p) -> str:
    """A p as the page says it, in a step's line and on its plot alike: 0.0035, 0.015, 0.046, 0.65, < 0.0001. Read at three
    digits first, as SCIMAP Pro's plots hold it, so the two never round apart (0.9451: 0.95 on the line, 0.94 on the plot);
    three decimals from 0.01 to 0.1, and never rounded onto the other side of 0.05."""
    from decimal import ROUND_HALF_UP, Decimal

    p = _finite(p)
    if p is None:
        return "–"
    if p < 0.0001:
        return "< 0.0001"
    held = Decimal(f"{p:.3g}")
    if held < Decimal("0.01"):
        return f"{float(held):.2g}"
    if held >= Decimal("0.1"):
        return str(held.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)).rstrip("0").rstrip(".")
    said = held.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    if said == Decimal(str(ALPHA)) and p > ALPHA:
        # 0.0504 beside "none passes" read "0.05", which is the cut itself: digits until it is seen to be above it.
        return next((t for t in (f"{p:.{d}f}" for d in (4, 5, 6)) if Decimal(t) > Decimal(str(ALPHA))), f"{ALPHA:g}")
    return (str(said) if (said < Decimal(str(ALPHA))) == (p < ALPHA) else f"{p:.5f}").rstrip("0")


def plain(v, sign="+") -> str:
    """A measured difference in digits: "+0.091", "+1.23", "-1,136", never "-1.14e+03". Two decimals at most where it
    is 1 or more, two digits that count below it: "0.0797 lower" read as a precision nobody has."""
    return f"{v:{sign},.0f}" if abs(v) >= 99.5 else f"{v:{sign}.3g}" if abs(v) >= 1 else f"{v:{sign}.2g}"


def lower_higher(e) -> str:
    """A difference in what was measured, its direction in a word: "163 lower", "0.091 higher"."""
    return f"{plain(abs(e), '')} {'lower' if e < 0 else 'higher'}" if e else "no different"


def times(log2) -> str:
    """A log2 ratio as a plain multiple: 1.06 -> "2.1x", -1.58 -> "0.33x"."""
    v = _finite(log2)
    if v is None:
        return "–"
    x = 2.0 ** v
    if 1.0 <= x < 1.1:
        # Two significant figures read 1.04 as "1x", the same as no change, while 0.96 reads "0.96x".
        return f"{x:.3g}x"
    return f"{x:.2g}x" if x < 10 else f"{x:,.0f}x"


def text(headline) -> str | None:
    """A headline as one line of text (the run list, the report)."""
    if not isinstance(headline, dict):
        return headline
    return (str(headline.get("strong") or "") + str(headline.get("rest") or "")).strip() or None


def _replicate_word(column, sample_word) -> tuple:
    """`(one, many)` for a replicate column: the image column is the notebook's
    sample word; a plain lower-case name is its own word ("patient"); anything
    else is named as a column ("values of Patient_ID")."""
    name = str(column or "")
    if name in ("", "imageid", "image", "sample"):
        return sample_word, sample_word + "s"
    if name.isalpha() and name.islower():
        return name, name + "s"
    return f"value of {name}", f"values of {name}"


def _words(work):
    from plexora.plugins.scimap.server import lexicon

    return lexicon.words((work or {}).get("data_mode"))


# -- the unit line -----------------------------------------------------------


def unit_line(record, work, *, n_cells=None, tested=False, groups=None, per_group=None, hand=False, kept=False,
              paired=False) -> dict:
    """The unit and its count in words.

    `record` is the run's `experimental_unit` (`{unit, nReplicates}`). A step
    that tests across replicates (`tested`) names them, and per group when
    `groups`/`per_group` are known; every other step describes the images it
    read, and cells or neighbor pairs are never called replicates
    (BIOLOGIST-05, INTERPRETATION-13, BEGINNER-20). `kept`: the test used every image, each patient's together
    (a mixed model), so the images are named beside the patients.
    """
    record = record or {}
    work = work or {}
    w = _words(work)
    sample, cells = w["sample"], w["units"]
    n_images = max(1, len(work.get("images") or []) or 1)
    name = str(record.get("unit") or "")
    n = record.get("nReplicates")
    n_cells = n_cells if n_cells is not None else work.get("n_cells")
    images = count(n_images, sample)
    scope = f"this {sample}" if n_images == 1 else f"these {sample}s"
    out = {"unit": name or sample, "n": n if n is not None else (n_images if not name else None),
           "n_images": n_images, "describes": True, "hand": bool(hand)}
    described = record.get("descriptive") or {}
    if described and name and isinstance(n, int):
        # A spatial step with its cross-image test: the test's replicate is the unit; the neighbor pairs (or a
        # distance's cells) are the descriptive n (POWER-USER-R5-01).
        one, many = _replicate_word(name, sample)
        edge, edges = described.get("unit") == "edge", described.get("nReplicates")
        pairs = (f", {edges:,} neighbor pairs" if isinstance(edges, int) else "") if edge else \
            f", {n_cells:,} {cells}" if isinstance(n_cells, int) else ""
        out.update(unit=one, **({"pairs": True} if edge else {}),
                   text=f"{n:,} {plural(n, one, many)}, each counted once in the test across images "
                        f"({images}{pairs})")
    elif name == "edge":
        pairs = f", {n:,} neighbor pairs" if isinstance(n, int) else ""
        out.update(unit="neighbor pair", pairs=True,
                   text=f"{images}{pairs} – describes {scope}; pairs are not independent samples")
    elif tested and name and name != "cell" and isinstance(n, int):
        one, many = _replicate_word(name, sample)
        split = ""
        if paired:
            split = ", each compared with itself"
        elif groups is not None and per_group is not None and len(groups) == len(per_group) and len(groups) > 1:
            from plexora.plugins.scimap.server.results import word_ranks

            # Grades as graded (absent, mild, marked); any other groups as the test lists them.
            tally = list(zip(map(str, groups), per_group))
            ranks = word_ranks([g for g, _k in tally])
            tally = sorted(tally, key=lambda pair: ranks[pair[0]]) if ranks else tally
            split = " (" + ", ".join(f"{int(k):,} {g}" for g, k in tally) + ")"
        out.update(unit=one, describes=False,
                   text=f"{n:,} {plural(n, one, many)}{split}{'' if paired else f", {images if kept else 'each counted once'}"}")
    else:
        cell_part = f", {n_cells:,} {cells}" if isinstance(n_cells, int) else ""
        each = f", each counted separately" if name == "cell" else ""
        out.update(unit="cell" if name == "cell" else sample,
                   text=f"{images}{cell_part}{each} – describes {scope}")
    if hand:
        out["describes"] = True
        out["text"] += ". " + HAND_NOTE.rstrip(".")
    out["text"] = out["text"].rstrip(".") + "."
    return out


# -- the gate ----------------------------------------------------------------


def gate(params, *, n_per_group=None, unit_word="sample", n_tests=None, hand=False) -> dict:
    """What a p-value may say for a test that ran, from SCIMAP Pro's
    `_params` (`minP`, `minPAdjusted`, `canReachAlpha`, `alpha`)."""
    params = params or {}
    alpha = _finite(params.get("alpha")) or ALPHA
    min_p = _finite(params.get("minP"))
    can = params.get("canReachAlpha")
    can = bool(can) if can is not None else (min_p is None or min_p <= alpha)
    out = {"alpha": alpha, "min_p": min_p, "min_p_adjusted": _finite(params.get("minPAdjusted")),
           "can_reach_alpha": can and not hand, "drawn_by_hand": bool(hand), "note": None}
    if hand:
        # The unit line carries the hand-drawn note; no p is read.
        out["note"] = ""
    elif not can:
        k = f"{n_per_group} {plural(n_per_group, unit_word, unit_word + 's')} per group" if n_per_group else "this design"
        out["note"] = (f"With {k} the test cannot reach p < {alpha:g} (smallest possible p {p_text(min_p)}): this "
                       "describes, and does not show the groups are alike.")
    return out


# -- per tool ----------------------------------------------------------------


def _effect_phrase(row, groups, reference, pairs=None):
    """The effect of one compare row in words, and its interval. `pairs`: a spatial result's (`resultpairs`)."""
    from plexora.plugins.scimap.server import resultpairs

    kind = str(row.get("effectType") or "")
    e = _finite(row.get("effect"))
    other = row.get("effect_group")
    if not other or str(other) == "nan":
        other = _other_arm(row, groups, reference)
    vs = _against(other, reference) if reference not in (None, "") and other else ""
    lo, hi = _finite(row.get("ci_low")), _finite(row.get("ci_high"))
    level = _finite(row.get("ci_level"))
    if kind == "log2ShareRatio":
        phrase = f"{times(e)} the share{vs}"
        diff = _finite(row.get("share_difference"))
        # The ratio is read over all pairs of replicates, the points between the two medians: near no difference they
        # can point opposite ways, and "1.3x the share (-1.1 points)" says nothing. The interval says it then.
        extra = [f"{diff:+.1f} points"] if diff is not None and (e is None or e * diff >= 0) else []
        interval = f"{round(100 * level) if level else 95}% interval {times(lo)} to {times(hi)}" \
            if lo is not None and hi is not None else None
    else:
        unit = (pairs or {}).get("unit") or "px"
        said = resultpairs.effect(e, pairs, unit, (pairs or {}).get("um_per_px"))
        phrase = "no effect measured" if e is None else f"{said or lower_higher(e)}{vs}"
        extra = []
        span = resultpairs.interval(lo, hi, pairs, unit) if said else f"{plain(lo)} to {plain(hi)}" \
            if lo is not None and hi is not None else None
        interval = f"{round(100 * level) if level else 95}% interval {span}" if span else None
    note = row.get("ci_note")
    if interval:
        extra.append(interval)
    elif note and str(note) != "nan":
        extra.append(str(note))
    return phrase, extra


#: How a place in words opens: "Within 25 µm of Tumor", "Farther from Tumor".
_A_PLACE = ("Within ", "Farther ", "Inside ", "Outside")


def _against(other, reference) -> str:
    """" in dMMR vs pMMR", and of places in words " within 25 µm of Tumor vs farther from Tumor"."""
    a, b = (f"{v[0].lower()}{v[1:]}" if str(v).startswith(_A_PLACE) else str(v) for v in (other, reference))
    return f" {a} vs {b}" if a != str(other) else f" in {a} vs {b}"


def floored(row) -> str:
    """The arm whose median replicate holds under one cell of this type ('reference', 'group', 'both'), or ''.
    SCIMAP Pro gives such a row no fold: it would be a ratio against the pseudocount (COMPUTATIONAL-R5-02)."""
    arm = str(row.get("floor_arm") or "").strip()
    return "" if arm in ("", "nan", "None") else arm


def _other_arm(row, groups, reference) -> str:
    other = row.get("effect_group")
    if not other or str(other) == "nan":
        rest = [str(g) for g in groups if str(g) != str(reference)]
        # Three or more groups each tested against the baseline: a row is one of them (`group`).
        own = str(row.get("group") or "")
        other = own if own in rest else rest[0] if rest else ""
    return str(other)


def _absent(row, groups, reference, many, short=False) -> str:
    """'absent in ctrl (0 of 4 images), 4.7% in trt': the point difference, never a fold."""
    arm = floored(row)
    other = _other_arm(row, groups, reference)
    where = {"reference": (reference, "present_reference", "replicates_reference", other, "median_share_group"),
             "group": (other, "present_group", "replicates_group", reference, "median_share_reference")}.get(arm)
    if where is None:
        return f"under one cell per {many[:-1] if many.endswith('s') else many} in {other} and {reference}"
    empty, present, total, full, share = where
    k, n = row.get(present), row.get(total)
    k = int(k) if _finite(k) is not None else None
    n = int(n) if _finite(n) is not None else None
    said = (f"absent in {empty}" if k == 0 else f"under one cell per {many[:-1] if many.endswith('s') else many} "
            f"in {empty}")
    if short:
        return said
    if k is not None and n is not None:
        said += f" ({k} of {n} {many})"
    pct = _finite(row.get(share))
    if pct is not None:
        said += f", {100 * pct:.1f}% in {full}"
    return said


def ranked_by(pairs):
    """How `rank_compare` orders a comparison of a spatial result (`resultpairs.describe`); a column's by size."""
    from plexora.plugins.scimap.server import resultpairs

    return "passing" if (pairs or {}).get("tool") in resultpairs.MANY else bool(pairs)


#: A type all but absent from one group leads only from this many points of the cells: under it, it is a handful of cells.
TINY_POINTS = 0.5


def rank_compare(rows, by_p=False) -> list:
    """Compare rows in the order the headline and the table read them: the ones that pass first (a lead in bold that did
    not pass read as the finding), and among them a type absent from one arm first (by its point difference), then
    the folds by size, then the types under one cell per replicate in both arms.
    `by_p`: the lowest p first, then the size (a spatial result's pairs); "passing": only among the rows that pass, the
    rest by size alone (a thousand genes hold many ties at the lowest p a small cohort can reach)."""
    if by_p == "passing":
        def place(r):
            p = _finite(r.get("pval_adj"))
            passes = p is not None and p < ALPHA
            return (not passes, p if passes else 0.0, -abs(_finite(r.get("effect")) or 0.0))
        return sorted(rows, key=place)
    if by_p:
        return sorted(rows, key=lambda r: (_finite(r.get("pval")) if _finite(r.get("pval")) is not None else 2.0,
                                           -abs(_finite(r.get("effect")) or 0.0)))

    def key(r):
        p = _finite(r.get("pval_adj"))
        return (p is None or p >= ALPHA, *size(r))

    def size(r):
        arm = floored(r)
        points = abs(_finite(r.get("share_difference")) or 0.0)
        if arm in ("reference", "group") and points >= TINY_POINTS:
            return (0, -points)
        e = _finite(r.get("effect"))
        if e is not None and not arm:
            return (1, -abs(e))
        return (2, 0.0)
    return sorted(rows, key=key)


def feature_name(feature, column=None) -> str:
    """A result row's name as the headline says it: a label that is only a number ("3", a neighborhood) is named
    with its column ("neighborhood 3")."""
    name = str(feature)
    if column and re.fullmatch(r"-?\d+(\.\d+)?", name):
        return f"{_ONE_OF.get(_name_base(column)) or column_word(column)} {name}"
    return name


#: A step's column in words, by the word its automatic name starts with (`tools.name_base`): `(before a
#: label, in a sentence)` -- "cluster 7", "the clusters".
_COLUMN_WORDS = {"leiden": ("cluster", "clusters"), "kmeans": ("cluster", "clusters"), "cluster": ("cluster", "clusters"),
                 "neighborhoods": ("neighborhoods", "neighborhoods"), "aggregates": ("aggregates", "aggregates"),
                 "quality": ("quality flag", "quality flags"), "hotspots": ("hotspots", "hotspots"),
                 "celltypes": ("cell type", "cell types"), "boundary": ("boundary", "boundaries"),
                 "gradients": ("distance band", "distance bands")}
#: Words an automatic name can start with besides a tool's id.
_NAME_BASES = ("leiden", "kmeans", "integrate")


def _name_base(column) -> str | None:
    """The word an automatic name starts with (`tools.name_base`), or None for a name a person chose."""
    from plexora.plugins.scimap.server import tools

    text = str(column)
    # A tool whose automatic names never start with its id is not one (Batch correction names `integrate_…`): a
    # plain `batch` column that came with the data is a column of the file, never "Batch correction".
    named = {t for t, spec in tools.TOOLS.items() if any(f["kind"] == "label" for f in spec["fields"])} - {"batch"}
    for base in sorted(named | set(_NAME_BASES), key=len, reverse=True):
        if text == base or text.startswith(base + "_"):
            return base
    return None


def column_word(column) -> str:
    """The word a number label is named with: its column without the part its settings add (`tools.setting_name`:
    `leiden_r0p6` -> "cluster", `neighborhoods_r42_n6` -> "neighborhoods"), so a headline says "cluster 7", not
    "leiden_r0p6 7". A name a person chose (no setting part) is kept as it is."""
    base = _name_base(column)
    if base in _COLUMN_WORDS:
        return _COLUMN_WORDS[base][0]
    stem = re.sub(r"(_[a-z]{0,3}\d[0-9a-z]*)+$", "", str(column)) or str(column)
    return _COLUMN_WORDS.get(stem, (stem,))[0]


#: One of a column's groups, by the word its automatic name starts with ("the share of each neighborhood").
_ONE_OF = {"neighborhoods": "neighborhood", "aggregates": "aggregate", "hotspots": "hotspot"}


def one_of(column) -> str:
    """One group of a label column, as a title says it: "neighborhood", "cluster", else "cell type"."""
    base = _name_base(column)
    return _ONE_OF.get(base) or (_COLUMN_WORDS[base][0] if base in _COLUMN_WORDS else "cell type")


def column_title(column) -> str:
    """A column as a sentence says it, never its key: `leiden_r0p6` -> "clusters", `quality_r42_edge` ->
    "quality flags", `aggregates_p60_r42` -> "aggregates", `integrate_harmony_imageid` -> "Harmony-corrected
    values", `leiden_r1_named` -> "named clusters". A name a person chose is said as it is. Pickers (Color by)
    keep the true names; this is for text."""
    text = str(column or "")
    if not text:
        return ""
    if text.endswith("_named") and len(text) > 6:
        inner = column_title(text[:-6])
        return f"named {inner}" if inner != text[:-6] else text
    base = _name_base(text)
    if base == "integrate":
        return corrected_words(text.split("_")[1] if text.count("_") >= 1 else None)[len("the "):]
    if base in _COLUMN_WORDS:
        return _COLUMN_WORDS[base][1]
    if base is not None:
        from plexora.plugins.scimap.server import tools

        name = str(tools.TOOLS[base]["name"])
        return name if name[1:2].isupper() else name[:1].lower() + name[1:]
    return text


def _in_stratum(row) -> str:
    """' in site A' for a row of a comparison adjusted for a column (each level tested on its own), else ''."""
    level = str(row.get("stratum") or "").strip()
    return "" if level in ("", "nan", "None") else f" in {level}"


def _arm_tally(row, groups, per, reference, many) -> str:
    """'8 vs 7 patients': the replicates of the two arms the lead compares, from the row's own counts when SCIMAP
    Pro wrote them, else the design's counts per group."""
    other = _other_arm(row, groups, reference)
    a, b = _finite(row.get("replicates_group")), _finite(row.get("replicates_reference"))
    if a is None or b is None:
        a, b = _finite(row.get("nGroup")), _finite(row.get("nReference"))
    if a is None or b is None:
        # One test over three or more groups counts each of them (`n_<group>`): fewer than the design when some have
        # no value.
        a, b = _finite(row.get(f"n_{other}")), _finite(row.get(f"n_{reference}"))
    if a is not None and b is not None:
        return f"{int(a)} vs {int(b)} {many}"
    if len(groups) == len(per) and len(groups) >= 2:
        n = dict(zip(groups, per))
        if other in n and reference in n:
            return f"{n[other]} vs {n[reference]} {many}"
        return " vs ".join(str(v) for v in per) + f" {many}"
    return ""


_NUMBER = re.compile(r"-?\d+(\.\d+)?")
#: Group names that mean nothing without their column: "more in yes".
_BARE = frozenset({"yes", "no", "y", "n", "true", "false", "positive", "negative", "pos", "neg", "+", "-", "high", "low",
                   "medium", "mid", "intermediate", "left", "right", "present", "absent", "other"})


def group_words(params) -> dict:
    """`{value: words}` when every group a comparison compares is a number, or a word that says nothing alone ("yes",
    "high", "left"): each said with its column, "dead = 1"
    ("1.0" read as "1"), so "in 1.0 vs 0.0" names what was compared. {} for groups with names of their own."""
    params = params or {}
    by = str(params.get("groupBy") or "")
    groups = [str(g) for g in (params.get("groups") if params.get("groups") is not None else [])]
    if not by or not groups or not all(_NUMBER.fullmatch(g) or g.strip().lower() in _BARE for g in groups):
        return {}
    word = column_word(by) if _name_base(by) else by
    return {g: f"{word} = {re.sub(r'\.0+$', '', g)}" for g in groups}


def without_place(feature, params) -> str:
    """A number of each part of an image, without the column that splits it: the groups already name it."""
    return str(feature).removesuffix(f", by {str((params or {}).get('groupBy') or '').replace('/', ' ')}")


def in_pairs(params) -> bool:
    """Whether a comparison sets each patient (or image) against itself: two places of the same images, the same
    patients before and after."""
    return bool((params or {}).get("pairBy"))


def fold_words(by, samples, references) -> dict:
    """`group_words` of Fold change's samples and its reference: "less in Recurred = no", never "less in no"."""
    return group_words({"groupBy": by, "groups": [*dict.fromkeys([*map(str, samples), *map(str, references)])]})


def outcome_words(params) -> dict:
    """`group_words` of Association with outcome's two outcomes: "higher in Recurred = yes"."""
    params = params or {}
    two = [str(params.get(k) or "") for k in ("responder", "nonResponder")]
    return group_words({"groupBy": params.get("response"), "groups": two}) if all(two) else {}


def compare(rows, params, *, noun="cell types", hand=False, sample_word="sample", column=None, pairs=None) -> dict:
    """Compare groups: the largest effect first, then what p may say. A spatial result's `pairs` (named in words
    already) lead by p instead: of a hundred pairs the largest difference is the one resting on the fewest cells.

    `rows`: SCIMAP Pro's result rows as dicts (`feature`, `effect`,
    `effectType`, `share_difference`, `ci_*`, `effect_group`, `pval_adj`,
    `floor_arm` and the arms' presence). One effect scale per sentence: a type
    absent from an arm is said in points ("absent in ctrl (0 of 4 images), 4.7%
    in trt"), never as a fold against the pseudocount (COMPUTATIONAL-R5-02).
    """
    params = params or {}
    if params.get("features") is not None and len(params["features"]) and (pairs or {}).get("tool") != "density":
        kept = (pairs or {}).get("patterned") or (pairs or {}).get("leading")
        noun = noun if kept and (pairs or {}).get("tool") == "markers" else ("patterned " if kept else "chosen ") + noun
    groups = [str(g) for g in (params.get("groups") if params.get("groups") is not None else [])]
    reference = str(params.get("reference") or "") or (rows[0].get("effect_reference") if rows else "") or \
        (groups[0] if groups else "")
    reference = "" if reference in (None, "nan") else str(reference)
    per = params.get("nPerGroup")
    per = [int(v) for v in per] if per is not None and len(per) else []
    replicate = str(params.get("unitOfReplication") or params.get("replicateBy") or "")
    one, many = _replicate_word(replicate, sample_word)
    every, rows = rows, [r for r in rows if str(r.get("test")) != "insufficient"]
    if every and not rows:
        return _too_few_measured(every, params, noun, many, column, hand)
    smallest = min(per) if per else None
    if params.get("strataBy"):
        # Adjusted for a column: each level is its own test, so its own (smaller) groups set what p can reach.
        within = [int(v) for r in rows for k in ("nGroup", "nReference", "replicates_group", "replicates_reference")
                  if (v := _finite(r.get(k))) is not None]
        within += [int(v) for r in rows for k, x in r.items() if str(k).startswith("n_")
                   and (v := _finite(x)) is not None]
        smallest = min(within) if within else smallest
    g = gate(params, n_per_group=smallest, unit_word=one, hand=hand)
    ranked = rank_compare(rows, by_p=ranked_by(pairs))
    contract = {"effect": params.get("effectMeasure") or (rows[0].get("effectType") if rows else None),
                "reference": reference, "groups": groups, "per_group": per, "n_tests": len(rows), **g,
                **({"smallest_group": smallest} if smallest is not None else {}), **({"paired": True} if in_pairs(params) else {})}
    said = group_words(params)
    if said:
        # Groups that are numbers ("1.0 vs 0.0") are said with their column ("dead = 1 vs dead = 0"); the
        # contract keeps the values as stored.
        contract["group_words"] = said
        groups = [said.get(x, x) for x in groups]
        reference = said.get(reference, reference)
        rows = [{**r, **{k: said.get(str(r.get(k)), r.get(k)) for k in ("effect_group", "effect_reference", "group")
                         if r.get(k) is not None},
                 # Each row's own counts are kept under the group's name: they follow it into words.
                 **{f"n_{w}": r[f"n_{g}"] for g, w in said.items() if f"n_{g}" in r}} for r in rows]
        ranked = rank_compare(rows, by_p=ranked_by(pairs))
    absent = [str(r.get("feature")) for r in rows if floored(r)]
    if absent:
        contract["no_fold"] = absent
    nowhere = (pairs or {}).get("tool") == "hotspots_together" and rows and not any(
        _finite(v) for r in rows for k, v in r.items() if k == "effect" or str(k).startswith("mean_"))
    if nowhere or not ranked or (_finite(ranked[0].get("effect")) is None
                                 and floored(ranked[0]) not in ("reference", "group")):
        if nowhere:
            # Every share is 0: the chosen are hot at once in nobody.
            return {"headline": {"strong": f"No {one} has a shared hotspot", "rest": ", so there is nothing to compare."},
                    "contract": contract}
        return {"headline": {"strong": f"No effect measured for {len(rows)} {noun}",
                             "rest": "." + (" " + g["note"] if g["note"] else "")}, "contract": contract}
    lead = ranked[0]
    # Three or more groups and no baseline chosen: one test over all of them, its effect the furthest group's.
    one_test = len(groups) > 2 and str(lead.get("effect_group") or "nan") != "nan"
    lead_floor = floored(lead) in ("reference", "group")
    name = _capital(feature_name(lead.get("feature"), column) + _in_stratum(lead))
    if lead_floor:
        strong = f"{name}: {_absent(lead, groups, reference, many)}"
        rest = ""
    else:
        phrase, extra = _effect_phrase(lead, groups, reference, pairs)
        strong = f"{name}: {phrase}"
        if one_test:
            extra.insert(0, f"the group furthest from {reference}")
        # Statistics (owner): the n behind the lead, and its adjusted p when the design can reach one.
        tally = _arm_tally(lead, groups, per, reference, many)
        if tally and in_pairs(params):
            tally = f"in {tally.split(' ')[0]} {many}, each compared with itself"
        if tally:
            extra.append(tally)
        p_adj = _finite(lead.get("pval_adj"))
        if p_adj is not None and g["note"] is None:
            extra.append(f"adjusted p {p_text(p_adj)}" + (f", one test of all {len(groups)} groups" if one_test
                                                          else ""))
        equal = [str(c) for c in (params.get("covariates") if params.get("covariates") is not None else [])]
        if equal:
            was = _finite(lead.get("unadjusted_pval"))
            extra.append(f"with {' and '.join(equal)} held equal" + (f", p {p_text(was)} without" if was is not None and g["note"] is None else ""))
        rest = f" ({'; '.join(extra)})" if extra else ""
    from plexora.plugins.scimap.server import resultpairs

    ratio = (resultpairs.value(pairs) or {}).get("unit") == "ratio"
    bits = []
    passed = [r for r in ranked if (_finite(r.get("pval_adj")) if _finite(r.get("pval_adj")) is not None else 1.0)
              < g["alpha"]] if g["note"] is None else []
    # Beside a lead that passes, only others that pass.
    for r in ([r for r in passed if r is not lead] if lead in passed else ranked[1:])[:2]:
        arm = floored(r)
        e, diff = _finite(r.get("effect")), _finite(r.get("share_difference"))
        said = feature_name(r.get("feature"), column)  # "cluster 3", never a bare "3"
        where = f" in {_other_arm(r, groups, reference)}" if len(groups) > 2 else ""
        if arm in ("reference", "group"):
            bits.append(f"{said} {_absent(r, groups, reference, many, short=True)}")
        elif arm:
            continue
        elif lead_floor and diff is not None:
            # The lead is in points, so the rest of the sentence is too.
            bits.append(f"{said} {diff:+.1f} points{where}")
        elif not lead_floor and e is not None:
            bits.append(f"{said}{_in_stratum(r)} {times(e)}{where}"
                        if str(r.get("effectType")) == "log2ShareRatio" or (pairs or {}).get("logged") or ratio
                        else f"{said}{_in_stratum(r)} {_signed(e, pairs)}"
                        + (f" {pairs.get('unit') or 'px'}" if (pairs or {}).get("tool") == "distance" else "") + where)
    if bits:
        rest += "; then " + ", ".join(bits)
    rest += "."
    if g["note"]:
        rest += " " + g["note"]
    elif g["note"] is None:
        alpha = g["alpha"]
        hits = sum(1 for r in rows if (_finite(r.get("pval_adj")) or 1.0) < alpha)
        if len(groups) > 2 and len({str(r.get("feature")) for r in rows}) < len(rows):
            noun = "comparisons"  # each feature once per group, never "6 of 24 cell types"
        rest += (some_pass(hits, len(rows), noun, alpha) if hits else
                 f"{none_pass(len(rows), noun)} an adjusted p below {alpha:g}; that does not show they are "
                 "alike.")
        contract["passing"] = hits
    if contract.get("passing") == 0 or g["note"]:
        strong, rest = _no_pattern_differs(name, strong, [] if lead_floor else extra, rows, noun, g, many)
        contract["quiet"] = True
    left = len(every) - len(rows)
    note = {} if not left else {"notes": [{"kind": "caveat", "text":
            f"{left:,} more {'was' if left == 1 else 'were'} measured in fewer than {params.get('minReplicates') or 3} "
            f"{many} of a group, and not tested."}]}
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract, **note}


def _no_pattern_differs(name, strong, extra, rows, noun, g, many) -> tuple:
    """Compare groups when nothing passes, or nothing could: that first, and the largest difference (the surest, of a
    spatial result's pairs) only as what it is. A lead in bold, though it did not pass, read as the finding."""
    told = strong[len(name) + 2:]
    why = "; ".join(extra)
    if g["note"]:
        return f"Too few {many} to show a difference", f". {g['note']} The largest: {name}, {told}" + (
            f" ({why})." if why else ".")
    alpha = g["alpha"]
    if len(rows) == 1:
        return f"{name}: no difference shown between the groups", (
            f" ({'; '.join(x for x in (told, why) if x)}). That does not show they are alike.")
    return ("No difference between the groups passes",
            f": of {len(rows):,} {noun}, none has an adjusted p below {alpha:g}. That does not show they are alike. "
            f"The largest: {name}, {told}" + (f" ({why})." if why else "."))


def _too_few_measured(rows, params, noun, many, column, hand) -> dict:
    """Compare groups when no feature has a value in enough replicates of each group (a rare pair, a marker few
    cells carry): how many had one, and that it says nothing about the groups being alike."""
    least = params.get("minReplicates") or 3
    groups = [str(g) for g in (params.get("groups") if params.get("groups") is not None else [])]
    said, r = group_words(params), rows[0]
    if len(rows) > 1:
        strong, rest = f"Too few {many} to test any of {len(rows):,} {noun}", ""
    else:
        ref = str(params.get("reference") or r.get("effect_reference") or "")
        held = {str(r.get("group")): r.get("nGroup"), ref: r.get("nReference")} if _finite(r.get("nGroup")) is not None \
            else {g: r.get(f"n_{g}") for g in groups}
        counts = [f"{int(n)} {said.get(g, g)}" for g, n in held.items() if _finite(n) is not None]
        strong = f"{_capital(feature_name(r.get('feature'), column))}: too few {many} to test"
        rest = f" ({', '.join(counts[:-1])} and {counts[-1]} {many} have a value)" if len(counts) > 1 else ""
    return {"headline": {"strong": strong, "rest": f"{rest}. Each group needs {least}; this does not show the groups "
                                                   "are alike."},
            "contract": {"groups": groups, "n_tests": 0, "p_read": False, "describes": True, "drawn_by_hand": hand,
                         "note": ""}}


#: One replicate stands apart when it holds at least `APART_TIMES` the share of the next in its group, this far (in
#: median absolute deviations) from the group's middle, and at least this share of the cells.
APART_TIMES, APART_MADS, APART_SHARE = 3.0, 5.0, .02


def one_apart(values, groups, features, *, one="patient") -> list:
    """The cell types whose average differs between groups because of one replicate. `values`: `{feature: {replicate:
    share}}`; `groups`: `{replicate: group}`. The test across replicates is not misled by it; pooled cells, an
    average and a person reading the bars are."""
    found = []
    for feature in features:
        held = {r: v for r, v in (values.get(feature) or {}).items() if _finite(v) is not None and groups.get(r)}
        for group in sorted(set(groups.values())):
            mine = sorted(((v, r) for r, v in held.items() if groups[r] == group), reverse=True)
            others = [v for r, v in held.items() if groups[r] != group]
            if len(mine) < 4 or len(others) < 3:
                continue
            (top, who), rest = mine[0], [v for v, _r in mine[1:]]
            middle = statistics.median(rest)
            spread = statistics.median(abs(v - middle) for v in rest)
            if top < APART_SHARE or top < APART_TIMES * rest[0] or top - middle < APART_MADS * spread:
                continue
            with_it, without = (statistics.fmean([top, *rest]) - statistics.fmean(others),
                                statistics.fmean(rest) - statistics.fmean(others))
            if with_it > 0 and without < .5 * with_it:
                found.append((with_it - without, feature, who, group, top, rest, others))
    out = []
    for _much, feature, who, group, top, rest, others in sorted(found, key=lambda f: -f[0])[:2]:
        across = set(groups.values()) - {group}
        out.append({"kind": "caveat", "replicate": who, "feature": feature, "text":
                    f"One {group} {one}, {who}, stands apart: {cells_of(feature)} are {100 * top:.1f}% of its cells, "
                    f"against {100 * min(rest):.1f} to {100 * max(rest):.1f}% in the other {group} {one}s. Without {who} "
                    f"the {group} average is {100 * statistics.fmean(rest):.1f}%, against "
                    f"{100 * statistics.fmean(others):.1f}% in {next(iter(across)) if len(across) == 1 else 'the rest'}."})
    return out


def abundance_notes(records, params, pairs, sample_word="sample") -> list:
    """Compare groups on a spatial result: a caution when the leading pair's difference goes the way the share of
    one of its cell types would take it alone (SCIMAP Pro's `abundanceConfound`), and how many others do. A rare
    type's neighbors swing further from chance, so a group with more of a type can differ with the same tissue."""
    if not records or "share_rho" not in records[0]:
        return []
    from plexora.plugins.scimap.server import resultpairs

    found = (params.get("abundanceConfound") or {}).get("flagged")
    flagged = {resultpairs.name(v, pairs) for v in (found if found is not None else ())}
    lead, others = records[0], len(flagged - {records[0].get("feature")})
    out = []
    # The zone several types share is no pair, but it follows how many of them there are even more closely.
    zone = str((pairs or {}).get("tool")).startswith("proximity")
    score, pair = ("this score", "score") if zone else ("this pair's score", "pair")
    shift, rho = _finite(lead.get("share_shift")), _finite(lead.get("share_rho"))
    if lead.get("feature") in flagged and shift and rho:
        said = group_words(params)
        groups = [str(g) for g in (params.get("groups") if params.get("groups") is not None else ())]
        group = _other_arm(lead, groups, str(params.get("reference") or lead.get("effect_reference") or ""))
        kind = str(lead.get("share_of"))
        out.append(f"Check the numbers first: {cells_of(kind)} make up {abs(shift):.2g} points "
                   f"{'more' if shift > 0 else 'less'} of the cells in {said.get(group, group)}, and within each group "
                   f"{score} {'rises' if rho > 0 else 'falls'} as they become more common. The difference may "
                   "come from how many there are, not from where they sit.")
        if others:
            out.append(f"{others} other {pair}{'s follow' if others > 1 else ' follows'} a cell type's share the same "
                       "way (Follows, in the table).")
    elif others:
        out.append(f"How common the cell types are is not likely to give the leading {pair}'s difference; it could give "
                   f"that of {others} other{'s' if others > 1 else ''} (Follows, in the table).")
    return [{"text": text, "kind": "caveat"} for text in out]


def pairs_differ(tested, said=None) -> str:
    """The pairs of groups that differ for one feature, "B > A; C > A": the higher one first, "B vs A" when a group
    holds too few cells to say how far. `tested`: `results.compare_pairs`' rows."""
    said = said or {}
    named = []
    for group, reference, p, effect in tested or ():
        if p is not None and p < ALPHA:
            high, low = (reference, group) if effect and effect < 0 else (group, reference)
            named.append(f"{said.get(high, high)} {'>' if effect else 'vs'} {said.get(low, low)}")
    return "; ".join(named)


def say_pairs(made, rows, tested, params, column=None) -> None:
    """The headline of one test over three or more groups, then the pairs of groups its lead differs between. Nothing
    when p is not read."""
    contract = made["contract"]
    if (contract.get("note") or contract.get("drawn_by_hand") or not contract.get("can_reach_alpha", True) or not rows
            or contract.get("quiet")):
        return
    said = group_words(params)
    lead = tested.get(str(rows[0].get("feature"))) or []
    pairs = [(a, b) for a, b, p, _effect in lead if p is not None and p < ALPHA]
    contract["pairs_tested"], contract["pairs_differ"] = len(lead), len(pairs)
    if not lead:
        return
    name = _capital(feature_name(rows[0].get("feature"), column))
    if not pairs:
        text = f"{name}: no pair of groups differs on its own, of {len(lead)} tested (adjusted p < {ALPHA:g})."
    elif len(pairs) == len(lead):
        text = f"{name} differs between all {len(lead)} pairs of groups (adjusted p < {ALPHA:g})."
    else:
        text = f"{name} differs between {len(pairs)} of {len(lead)} pairs of groups" + (
            ": " + " and ".join(f"{said.get(a, a)} vs {said.get(b, b)}" for a, b in pairs) if len(pairs) <= 2 else "") + f" (adjusted p < {ALPHA:g})."
    made["headline"]["rest"] = f"{made['headline']['rest']} {text}"


def compare_described(shares, by, groups, *, sample_word="image", hand=False, units=None, unit=None) -> dict:
    """Compare groups with fewer than MIN_SAMPLES per group, added anyway (owner D14, UX-R5-19): the shares side by
    side per image, no test, no p and no fold. `groups`: `{group: n images}`; `units`: how many `unit`s (patients)
    those images come from, when a sample is not an image."""
    many = sample_word + "s"
    tally = " vs ".join(f"{n} {g}" for g, n in sorted(groups.items(), key=lambda kv: (-kv[1], kv[0])))
    of, counted = "", many
    if units and unit:
        counted = unit + "s"
        of = " (" + ", ".join(f"{g}: {n} {unit if n == 1 else counted}" for g, n in units.items()) + ")"
    lead = ""
    if shares:
        top = shares[0]
        lead = f" Largest gap between the group medians: {top['type']}, {top['gap']:.1f} points."
    return {"headline": {"strong": "Described, not tested",
                         "rest": f": {tally} {many} by {by}{of}. A test needs 3 {counted} per group.{lead}"},
            "contract": {"effect": "share", "p_read": False, "describes": True, "tested": False,
                         "drawn_by_hand": bool(hand), "by": by, "groups": dict(groups)}}


#: What each of the things an outcome is tested against is called, many of them.
TESTED_NOUN = {"composition": "labels", "expression": "markers", "measure": "measures", "result": "pairs"}
def _signed(e, pairs) -> str:
    """A runner-up's difference: in points for a share, as measured otherwise."""
    from plexora.plugins.scimap.server import resultpairs

    return f"{resultpairs.points(e, '+')} points" if resultpairs.is_share(pairs) else plain(e)


def _tested_noun(what, pairs=None) -> str:
    from plexora.plugins.scimap.server import resultpairs

    return resultpairs.noun(pairs) if what == "result" else TESTED_NOUN[what]


#: A pair's value above the other outcome's, as a sentence says it: "farther in responders".
_PAIR_MORE = {"distance": "farther apart", "distance_within": "more often", "interaction": "neighbors more often",
              "hotspots_overlap": "share hotspots more often", "proximity_overlap": "share the same spots more"}


def _by_p(row) -> tuple:
    """How a test's rows are ranked before their effect: the adjusted p, and among rows where nothing passes the p
    itself (a correction ties them: the sentence named B cell where the table led with CD8 T cell)."""
    adjusted, p = _finite(row.get("pval_adj")), _finite(row.get("pval"))
    adjusted = 1.0 if adjusted is None else adjusted
    return adjusted, (0.0 if adjusted < ALPHA else 1.0 if p is None else p)


def association(rows, params, *, column=None, what="composition", pairs=None, hand=False, sample_word="sample") -> dict:
    """Association with outcome: the feature that separates the two outcomes best, which way, by how much (the
    separation: the chance a responder is higher than a non-responder, 0.5 is chance, with its interval), on how
    many replicates, and its adjusted p. `rows`: `cl.responseAssociation`'s rows as dicts."""
    params = params or {}
    responder = str(params.get("responder") or "")
    other = str(params.get("nonResponder") or "")
    replicate = str(params.get("unitOfReplication") or params.get("replicateBy") or "")
    one, many = _replicate_word(replicate, sample_word)
    # Samples alike in some columns (`covariates`): the test, its p and its difference are the adjusted ones, and the
    # separation beside them is of the groups as they are, so it is not what the line reports.
    held = outcome_adjusted(rows, params)
    if held:
        usable = [r for r in rows if _finite(r.get("effect")) is not None]
        ranked = sorted(usable, key=lambda r: (*_by_p(r), -abs(_finite(r.get("effect")) or 0.0)))
    else:
        usable = [r for r in rows if _finite(r.get("auc")) is not None]
        ranked = sorted(usable, key=lambda r: (*_by_p(r), -abs((_finite(r.get("auc")) or 0.5) - 0.5)))
    n_r, n_o = params.get("nResponder"), None
    if n_r is not None and params.get("nSamples") is not None:
        n_o = int(params["nSamples"]) - int(n_r)
    # SCIMAP Pro 0.1.35 records whether these groups can reach p < alpha at all (`canReachAlpha`, `minP`).
    g = gate(params, n_per_group=min(int(n_r), int(n_o)) if n_o is not None else None, unit_word=one, hand=hand)
    contract = {"effect": "adjusted difference" if held else "separation", "responder": responder, "non_responder": other, "n_tests": len(rows),
                "p_read": not hand, "describes": bool(hand) or not g["can_reach_alpha"], "drawn_by_hand": bool(hand),
                "alpha": ALPHA, "can_reach_alpha": g["can_reach_alpha"], "min_p": g["min_p"],
                "per_group": [int(n_r), int(n_o)] if n_o is not None else [], "groups": [responder, other]}
    noun, share = _tested_noun(what, pairs), what == "composition"
    more = _PAIR_MORE.get((pairs or {}).get("tool"), "higher")
    said = outcome_words(params)
    if said:
        contract["group_words"] = said
    if pairs:
        contract["more"] = more
    if held:
        contract["adjusted"] = held
    if not ranked:
        return {"headline": {"strong": f"No {'difference' if held else 'separation'} measured for {len(rows)} {noun}",
                             "rest": "."}, "contract": contract}
    lead = ranked[0]
    higher = outcome_higher(lead, responder, other) if held else str(lead.get("higherIn") or "")
    auc, lo, hi = (None, None, None) if held else separation(lead, responder)
    name = feature_name(lead.get("feature"), column)
    higher = said.get(higher, higher)
    if higher in ("", "neither", "nan"):
        strong = f"{name}: no difference in medians between {said.get(responder, responder)} and {said.get(other, other)}"
    elif pairs:
        strong = f"{name}: {more} in {higher}"
    elif not share:
        strong = f"{name} is higher in {higher}"
    else:
        strong = f"Higher share of {name} in {higher}"
    extra = []
    if held:
        d, low, high = _finite(lead.get("effect")), _finite(lead.get("ci_low")), _finite(lead.get("ci_high"))
        if d is not None and d < 0 and low is not None and high is not None:
            low, high = -high, -low    # told from the side of the group it is higher in
        # A share is adjusted as the ratio of the two groups' shares (log2, SCIMAP Pro's `log2ShareRatio`, as Compare
        # groups), anything else as a difference in its own unit.
        ratio = str(lead.get("effectType") or "") == "log2ShareRatio"
        if ratio:
            contract["effect"] = "adjusted log2 share ratio"
        points = (lambda v: f"{2 ** v:.2g}x") if ratio else (lambda v: f"{100 * v:.1f}") if share else (lambda v: f"{v:.3g}")
        level = round(100 * (_finite(lead.get("ci_level")) or 0.95))
        if d is not None:
            extra.append((f"{points(abs(d))} the share" if ratio else f"difference {points(abs(d))}{' points' if share else ''}")
                         + (f", {level}% interval {points(low)} to {points(high)}" if low is not None and high is not None
                            else ""))
        extra.append(f"adjusted for {_and(held)}")
        if low is not None and high is not None and low <= 0 <= high:
            contract["interval_reaches_chance"] = True
    a, b = _finite(lead.get("medianResponder")), _finite(lead.get("medianNonResponder"))
    if a is not None and b is not None:
        extra.append(f"median {_share(a) if share else f'{a:.3g}'} vs {_share(b) if share else f'{b:.3g}'}"
                     + (f" {pairs.get('unit') or 'px'}" if (pairs or {}).get("tool") == "distance"
                        and not pairs.get("chance") else ""))
    if auc is not None:
        extra.append(f"separation {auc:.2f}" + (f", 95% interval {lo:.2f} to {hi:.2f}" if lo is not None
                                                 and hi is not None else "") + ", where 0.5 is chance")
    k_r, k_o = _finite(lead.get("nResponder")), _finite(lead.get("nNonResponder"))
    if k_r is not None and k_o is not None:
        extra.append(f"{int(k_r)} vs {int(k_o)} {many}")
    p_adj = _finite(lead.get("pval_adj"))
    if p_adj is not None and not hand:
        # "adjusted for Age" and "adjusted p" in one line are two different things under one word: with columns held
        # equal the p says what it was corrected for. The p without them is the table's.
        extra.append((f"p {p_text(p_adj)}" + (f" after correcting for {len(rows):,} tests" if len(rows) > 1 else ""))
                     if held else f"adjusted p {p_text(p_adj)}")
    rest = f" ({'; '.join(extra)})." if extra else "."
    if hand:
        rest += " " + HAND_NOTE
    elif not g["can_reach_alpha"]:
        contract["passing"] = 0
        rest += " " + g["note"]
    else:
        hits = sum(1 for r in rows if (_finite(r.get("pval_adj")) or 1.0) < ALPHA)
        contract["passing"] = hits
        if not hits and len(rows) > 1:
            strong, rest = _none_leads("No clear link with the outcome", strong, extra, rows, noun)
        else:
            rest += (some_pass(hits, len(rows), noun, ALPHA) if hits else
                     f"{none_pass(len(rows), noun)} an adjusted p below {ALPHA:g}; that does not show they "
                     "do not matter.")
        if held:
            rest = rest.replace("an adjusted p below", "a corrected p below")
    if lo is not None and hi is not None and lo <= 0.5 <= hi:
        rest += " Its interval reaches 0.5: with this many samples the separation could be chance."
        contract["interval_reaches_chance"] = True
    elif held and contract.get("interval_reaches_chance"):
        rest += (" Its interval reaches 1x" if str(lead.get("effectType") or "") == "log2ShareRatio" else " Its interval reaches 0") \
            + ": with this many samples the difference could be chance."
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract}


def outcome_adjusted(rows, params) -> list:
    """The sample columns an Association result held equal, `[]` for the plain test (SCIMAP Pro's `covariates`)."""
    named = (params or {}).get("covariates")
    named = [str(c) for c in (named if named is not None else [])]
    return named if named and any(str(r.get("test") or "") == "adjusted" or str(r.get("adjustedFor") or "").strip() for r in rows) else []


def outcome_higher(row, responder, other) -> str:
    """The outcome an adjusted row is higher in: the sign of its adjusted difference, not of the medians as observed."""
    d = _finite(row.get("effect"))
    return "neither" if not d else str(responder) if d > 0 else str(other)


def _none_leads(first, lead, extra, rows, noun) -> tuple:
    """Many features tested and none passes: that first, and the strongest only as what it is. A lead in bold that did
    not pass read as the finding (as `_no_pattern_differs` for a comparison)."""
    lead = lead[0].lower() + lead[1:] if lead.startswith(("Higher ", "A higher ", "More ", "Longer ")) else lead
    return first, (f": of {len(rows):,} {noun}, none has an adjusted p below {ALPHA:g}. That does not show they do not "
                   f"matter. The strongest: {lead} ({'; '.join(extra)}).")


def _share(v) -> str:
    # "16 hot cells (0.0%)" read as none: a share above zero that rounds to it is "<0.1%" (as share_text).
    return "<0.1%" if 0 < v < 0.0005 else f"{100 * v:.1f}%"


def separation(row, responder) -> tuple:
    """`(value, low, high)`: the chance a sample of the group the feature is higher in sits above one of the
    other group, with its interval. SCIMAP Pro 0.1.35 stores it so (`separation`); before, only from the
    responding group's side (`auc`), and for a feature higher in the other group the same number read from that
    side is 1 - auc, its interval flipped."""
    sep = _finite(row.get("separation"))
    if sep is not None:
        return sep, _finite(row.get("separation_low")), _finite(row.get("separation_high"))
    auc, lo, hi = _finite(row.get("auc")), _finite(row.get("auc_low")), _finite(row.get("auc_high"))
    higher = str(row.get("higherIn") or row.get("higher") or "")
    if auc is not None and responder and higher not in ("", "neither", "nan", str(responder)):
        return 1 - auc, (1 - hi if hi is not None else None), (1 - lo if lo is not None else None)
    return auc, lo, hi


def hazard_step(rows) -> str | None:
    """The step SCIMAP Pro fitted the hazard ratios on ("10 percentage points", "1 unit"), from the rows'
    `perUnit` (0.1.35 on); None when the rows do not say, and a share's ratio is then per whole share."""
    for r in rows:
        words = str(r.get("perUnit") or "").strip()
        if words and words != "nan":
            return words
    return None


def step_words(step, share=False) -> str:
    """A `perUnit` as the page says it: "1 SD (3.2 percentage points)" is "SD (3.2 points of share)"; a share's SD
    from a SCIMAP Pro that gave it as a fraction, "1 SD (0.032)", is the same."""
    step = str(step or "")
    found = re.fullmatch(r"1 SD \(([\d.e+-]+)( percentage points)?\)", step)
    if not found:
        return step
    size = _finite(found.group(1))
    if found.group(2) or (share and size is not None):
        size = size if found.group(2) else 100 * size
        return f"SD ({size:.2g} points of share)" if size < 100 else f"SD ({size:.0f} points of share)"
    return f"SD ({found.group(1)})"


def hazard_text(value) -> str:
    """A hazard ratio or its bound as a person reads it: "0.73", and past two decimals "<0.01" or ">100" (a fit
    on few events printed "95% interval 0.00 to 1323990370495895305191424.00")."""
    v = _finite(value)
    if v is None:
        return "–"
    if v < 0.01:
        return "<0.01"
    if v > 100:
        return ">100"
    return f"{v:.2f}"


def _more_of(name, what, pairs) -> str:
    """More of a feature, as Survival's headline starts: "A higher share of B cell", "Higher CD8", "Epithelial to
    Macrophage farther apart"."""
    if what == "composition":
        return f"A higher share of {name}"
    if pairs:
        return f"{_capital(name)} {_PAIR_MORE.get(pairs.get('tool'), 'higher')}"
    return f"Higher {name}" if what == "expression" else name


def survival(rows, params, *, column=None, what="composition", pairs=None, hand=False, sample_word="sample",
             adjust=()) -> dict:
    """Survival: the feature whose hazard ratio is furthest from 1 among the ones that pass, else the lowest p;
    per SD, or for a share an older SCIMAP Pro fitted per whole share (0 to 100%), rescaled here to 10 points of
    it, with its interval, the replicates and events behind it, what it is adjusted for, and its adjusted p.
    `rows`: `cl.survivalAnalysis`' rows."""
    params = params or {}
    replicate = str(params.get("unitOfReplication") or params.get("replicateBy") or "")
    one, many = _replicate_word(replicate, sample_word)
    usable = [r for r in rows if _finite(r.get("hazardRatio")) is not None and _finite(r.get("hazardRatio")) > 0]
    ranked = sorted(usable, key=lambda r: (*_by_p(r), -abs(math.log(_finite(r.get("hazardRatio"))))))
    n, events = params.get("nSamples"), params.get("nEvents")
    contract = {"effect": "hazard ratio", "n_tests": len(rows), "p_read": not hand, "describes": bool(hand),
                "drawn_by_hand": bool(hand), "alpha": ALPHA,
                "n": int(n) if n is not None else None, "events": int(events) if events is not None else None}
    noun, share = _tested_noun(what, pairs), what == "composition"
    if not ranked:
        return {"headline": {"strong": f"No hazard ratio could be fitted for {len(rows)} {noun}",
                             "rest": ". Too few events, or a feature that hardly varies between samples."},
                "contract": contract}
    lead = ranked[0]
    hr, lo, hi = (_finite(lead.get(k)) for k in ("hazardRatio", "ci_low", "ci_high"))
    step = step_words(hazard_step([lead]), share)
    if step:
        contract["per"] = step
        per, scale = ("" if step == "1 unit" else f" per {step}"), 1.0
    else:
        per = " per 10 points of share" if share else ""
        scale = 0.1 if share else 1.0
    hr_s = hr ** scale
    lo_s = lo ** scale if lo is not None and lo > 0 else None
    hi_s = hi ** scale if hi is not None and hi > 0 else None
    name = feature_name(lead.get("feature"), column)
    said = _more_of(name, what, pairs)
    direction = "a higher" if hr > 1 else "a lower"
    strong = f"{said[:1].upper() + said[1:]} goes with {direction} risk of the event"
    extra = [f"hazard ratio {hazard_text(hr_s)}{per}" + (f", 95% interval {hazard_text(lo_s)} to {hazard_text(hi_s)}"
                                                          if lo_s is not None and hi_s is not None else "")]
    if n is not None and events is not None:
        extra.append(f"{int(n)} {plural(int(n), one, many)}, {int(events)} {plural(int(events), 'event')}")
    if adjust:
        extra.append(f"adjusted for {_and(adjust)}")
        contract["adjusted"] = list(adjust)
    p_adj = _finite(lead.get("pval_adj"))
    if p_adj is not None and not hand:
        extra.append(f"{'p corrected for the number of tests' if adjust else 'adjusted p'} {p_text(p_adj)}")
    rest = f" ({'; '.join(extra)})."
    if hand:
        rest += " " + HAND_NOTE
    else:
        hits = sum(1 for r in rows if (_finite(r.get("pval_adj")) or 1.0) < ALPHA)
        contract["passing"] = hits
        if not hits and len(rows) > 1:
            strong, rest = _none_leads("No clear link with time to the event", strong, extra, rows, noun)
        else:
            rest += (some_pass(hits, len(rows), noun, ALPHA) if hits else
                     f"{none_pass(len(rows), noun)} an adjusted p below {ALPHA:g}; that does not show they "
                     "do not matter.")
    if events is not None and int(events) < 20:
        rest += f" With {int(events)} {plural(int(events), 'event')} this is a lead, not a finding."
        contract["few_events"] = True
    if adjust:
        # "adjusted for stage" and "adjusted p" in one line are two things under one word (as Association).
        rest = rest.replace("an adjusted p below", "a corrected p below")
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract,
            "notes": _adjusted_notes(params, adjust, one, many)}


#: Events per term of a Cox fit under which its ratios are read with care.
EVENTS_PER_TERM = 10


def _adjusted_notes(params, adjust, one, many) -> list:
    """What an adjustment left out or could not use: groups without the event, replicates without a value, and too
    few events for the number of terms."""
    if not adjust:
        return []
    said = []
    for value in params.get("covariateNoEvents") if params.get("covariateNoEvents") is not None else ():
        column, _, level = str(value).partition(": ")
        said.append(f"No {one} with {column} {level} had the event, so the ratios come from the other {many}.")
    left = int(_finite(params.get("nNoCovariate")) or 0)
    if left:
        said.append(f"{left} {plural(left, one, many)} without a value in {_and(adjust)} {plural(left, 'is', 'are')} "
                    "left out.")
    per, events = _finite(params.get("eventsPerParameter")), _finite(params.get("nEvents"))
    if per and events and per < EVENTS_PER_TERM:
        said.append(f"{events:.0f} events for {round(events / per)} terms in the model, where about "
                    f"{EVENTS_PER_TERM} per term is wanted: read the ratios with care.")
    return [{"text": t, "kind": "caveat"} for t in said]


def survival_groups(row, params, groups, *, column, hand=False, sample_word="sample") -> dict:
    """Survival of sample groups: whether the time to the event differs between them (one log-rank test), and how
    many had it in each. `groups`: `[{group, n, events, median}]`."""
    params = params or {}
    replicate = str(params.get("unitOfReplication") or params.get("replicateBy") or "")
    one, many = _replicate_word(replicate, sample_word)
    n, events, p = sum(g["n"] for g in groups), sum(g["events"] for g in groups), _finite((row or {}).get("pval"))
    contract = {"effect": "time to the event", "n_tests": 1, "p_read": not hand, "describes": bool(hand),
                "drawn_by_hand": bool(hand), "alpha": ALPHA, "n": n, "events": events, "groups": groups,
                "passing": int(p is not None and p < ALPHA) if not hand else 0}
    shown = ", ".join(f"{g['events']} of {g['n']} in {g['group']}" for g in groups[:6]) \
        + (f" and {len(groups) - 6} more groups" if len(groups) > 6 else "")
    had = f"{many[:1].upper() + many[1:]} with the event: {shown}."
    if hand:
        return {"headline": {"strong": f"Time to the event by {column}", "rest": f". {had} {HAND_NOTE}"},
                "contract": contract}
    # How SCIMAP Pro counted the p (`pMethod`): by permutation where a group is small.
    method = str((row or {}).get("pMethod") or "")
    counted = ", by permutation" if method.startswith("permutation") else ""
    contract.update(test="logRank", p=p, **({"p_method": method} if method and method != "nan" else {}))
    if p is not None and p < ALPHA:
        strong, rest = f"Time to the event differs by {column}", f" (log-rank p {p_text(p)}{counted}). {had}"
    else:
        strong = f"No clear difference in time to the event by {column}"
        rest = (f" (log-rank p {p_text(p)}{counted})" if p is not None else "") + f". {had} That does not show there is none."
    notes = []
    if events < 20:
        rest += f" With {events} {plural(events, 'event')} this is a lead, not a finding."
        contract["few_events"] = True
    left = int(_finite(params.get("nSamples")) or 0) - n
    if left > 0:
        notes.append({"text": f"{left} {plural(left, one, many)} without a value in {column} "
                              f"{plural(left, 'is', 'are')} left out.", "kind": "caveat"})
    small = [g["group"] for g in groups if g["n"] < 5]
    if small:
        notes.append({"text": f"Fewer than 5 {many} in {_and(small)}: one {one} moves that curve a lot.",
                      "kind": "caveat"})
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract, "notes": notes}


#: Said by every Advanced spatial step whose function tests nothing (SCIMAP Pro's own `not_when`).
NO_P = "No p-value: the share is not compared with chance; Cell–cell interaction tests that."


def _median(values) -> float:
    ordered = sorted(values)
    n = len(ordered)
    return ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2


def _zone_test(shared, names, sample_word) -> tuple:
    """`(strong, rest, contract)` of a Proximity score's test across the replicates: whether the chosen share the same
    spots more than their numbers give. `strong` None when there is no test to read."""
    whole, across = shared["whole"], shared.get("across")
    contract = {"times": 2 ** whole["log2"] if whole.get("log2") is not None else None, "images_above": whole["above"],
                "images_scored": whole["images"], "across_images": across,
                "fixed": shared.get("fixed") or [],
                "p_read": bool(across and across.get("can_reach_alpha") and whole.get("p_adjusted") is not None)}
    if whole.get("log2") is None:
        return None, f" No {sample_word} holds enough of each to compare the zone with chance.", contract
    often = f"{times(whole['log2'])} what chance gives"
    where = f", the median of {count(whole['images'], sample_word)}" if whole["images"] > 1 else ""
    if not contract["p_read"]:
        return None, f" The zone is {often}{where}.", contract
    # Read across the images, and told as what was seen: a zone set against chance inside an image passes a test across
    # them for types that only share a compartment (`seen_against`). The table keeps the p.
    seen_against(contract, REACH, "The zone", often, above=int(whole["log2"] > 0))
    agree = f"; larger than chance gives in {whole['above']} of {count(whole['images'], sample_word)}" if whole["images"] > 1 else ""
    over = f", the median across {whole['n']} {plural(whole['n'], across['unit'])}"
    return f"The zone where {names} meet is {often}", f"{over}{agree}.", contract


def proximity(rows, kinds, *, reach="", sample_word="image", column=None, shared=None) -> dict:
    """Proximity score: how much of each image lies where every chosen type is in a cell's neighborhood
    (volume: of all cells) and how much of the chosen types' own cells (density), the median over the images
    when there are several, and (`shared`, `results.proximity_overlap`) whether that is more than chance across the
    replicates. `rows`: `[{image, volume, density}]`, shares 0-1."""
    names = _and([feature_name(k, column) for k in kinds]) if kinds else "the chosen types"
    usable = [r for r in rows if _finite(r.get("volume")) is not None]
    notes = [] if shared else [{"text": NO_P, "kind": "caveat"}]
    contract = {"kinds": list(kinds), "n_images": len(usable), "p_read": False, "test": None}
    if not usable or not any(_finite(r["volume"]) for r in usable):
        return {"headline": {"strong": f"No cell has {names} all in its neighborhood",
                             "rest": f"{reach}. A wider radius makes the zone larger."}, "contract": contract,
                "notes": notes}
    vol = [_finite(r["volume"]) for r in usable]
    den = [_finite(r.get("density")) or 0.0 for r in usable]
    contract.update(volume=_median(vol), density=_median(den))
    if len(usable) == 1:
        strong = f"{_share(vol[0])} of cells sit where {names} meet"
        rest = f"{reach}; {_share(den[0])} of the {names} cells are in that zone."
    else:
        strong = f"A median {_share(_median(vol))} of cells sit where {names} meet"
        rest = (f" ({_share(min(vol))} to {_share(max(vol))} by {sample_word}){reach}; a median "
                f"{_share(_median(den))} of the {names} cells are in that zone.")
    if shared:
        tested, said, more = _zone_test(shared, names, sample_word)
        contract.update(more)
        if tested:
            size = (f" It is a median {_share(_median(vol))} of cells ({_share(min(vol))} to {_share(max(vol))} by "
                    f"{sample_word}){reach}.")
            strong, rest = tested, said + size
        else:
            rest += said
        notes += _zone_notes(shared, column, sample_word, contract["p_read"])
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract, "notes": notes}


def _zone_notes(shared, column, sample_word, read) -> list:
    """What chance is for a zone, what was held in place, and why a test could not be read."""
    out = [f"Chance: each type reaches as many cells of the {sample_word} as it does here, wherever the others are. "
           "The zone's size itself follows how many of the cells there are."]
    if shared.get("fixed"):
        out.append(f"{_and([feature_name(f, column) for f in shared['fixed']])} held in place: the types are compared "
                   "over the room it leaves them.")
    else:
        out.append("Types kept out of one structure, such as tumor nests, share what is left and meet more for that "
                   "alone: set Held in place to leave that out.")
    across = shared.get("across")
    if not across:
        out.append(f"Against chance is one value per {sample_word}; a test needs 3 or more.")
    elif not read and shared["whole"].get("log2") is not None:
        out.append(f"With {across['n']} {plural(across['n'], across['unit'])} the test cannot reach p < {ALPHA:g}: "
                   "this describes them.")
    elif read:
        out.append(INSIDE_SAID)
    return [{"text": text, "kind": "caveat"} for text in out]


#: Cell polarization's unit, in words: SCIMAP Pro tests each image on its own, over spatial blocks of it.
POLAR_UNIT = ("Tested within each image over spatial blocks of it, against a small minimum effect, not across "
              "images or patients; with several images the heatmap shows the mean and no significance. Compare "
              "groups or Mixed model on this result compares images.")
#: The same, when the step also tested each pair across the images (3 or more).
POLAR_UNIT_ACROSS = ("A square is the mean over images, and its p tests that mean across {units} (signed-rank, "
                     "corrected over every pair). Each image also has its own test, over spatial blocks of its "
                     "cells: By image and One image show it. Compare groups tests a difference between groups.")
#: How many of a marker's pairs must pass, and what share of all it was tested toward must lean the same way, for
#: the marker to be said to point the same way whatever it is asked about.
POLAR_ALIKE_LEAST, POLAR_ALIKE_SHARE = 3, 0.85
#: What the arrows' colour is. The test averages the vector's projection (its strength times this cosine).
POLAR_COLOR_NOTE = ("An arrow's color is how squarely the cell faces its neighbors that carry the pair's other marker "
                    "or cell type, from -1 (away) to +1 (toward). The mean score averages that times the cell's "
                    "strength.")


def _polar_pair(r, toward_column, group_column) -> str:
    """`CD3e toward Epithelial cells` / `PD-1 in CD8 T cells toward PD-L1`, in words."""
    toward = feature_name(r["toward"], toward_column) if toward_column else f"the cells carrying {r['toward']}"
    group = r.get("group")
    within = f" in {feature_name(group, group_column)}" if group and group != "all" else ""
    return f"{r['marker']}{within}", toward


def polar_alike(across, *, toward_column=None, group_column=None) -> dict | None:
    """The markers that point one way whatever they are asked about, as one note: several of a marker's pairs pass
    and nearly all lean alike, as an epithelial marker does at the edge of its nest. That is where the cell's
    marker sits, not a choice of partner. None without any."""
    if not across or not across.get("can_reach_alpha"):
        return None
    rows = {}
    for (marker, toward, group), r in (across.get("rows") or {}).items():
        if _finite(r.get("effect")) is not None:
            rows.setdefault((marker, group), []).append((toward, r["effect"], r["p_adjusted"] < ALPHA))
    found = []
    for (marker, group), seen in rows.items():
        hits = [(t, e) for t, e, passed in seen if passed]
        for sign, way in ((1, "toward"), (-1, "away from")):
            same = sum(1 for _, e, _ in seen if e * sign > 0)
            if len(hits) >= POLAR_ALIKE_LEAST and all(e * sign > 0 for _, e in hits) \
                    and same / len(seen) >= POLAR_ALIKE_SHARE:
                who, _ = _polar_pair({"marker": marker, "toward": hits[0][0], "group": group}, toward_column,
                                     group_column)
                found.append((len(hits), f"{who} points {way} {same} of the {len(seen)} it was tested on"))
    if not found:
        return None
    found.sort(key=lambda f: -f[0])
    named = "; ".join(said for _, said in found[:3])
    more = f"; and {len(found) - 3} more like it" if len(found) > 3 else ""
    return {"text": f"The same way whatever the neighbor: {named}{more}. That is where the marker sits in its cells, "
                    "such as the edge of a nest, not a choice of partner.", "kind": "warning"}


def polarization(rows, *, images=1, blocks=0, toward_column=None, group_column=None, shared=(), tested=0,
                 untested=None, across=None) -> dict:
    """Cell polarization (`sp.spatialPolarization`): the marker, what it points toward and the cells read, with
    the largest effect, toward or away. On one image its adjusted p is read (blocks of the image are the unit);
    over several images the mean effect is named and no p, as SCIMAP Pro's heatmap. `rows`: `[{marker, toward,
    group, effect, padj, cells}]` already averaged over images when there are several; `tested`: the rows SCIMAP
    Pro tested; `untested`: why the others were not (its `_params` reasons); `across`: the step's test across
    the images, whose adjusted p each row carries as `p_adjusted`: the lead is then a pair that passes it."""
    usable = [r for r in rows if _finite(r.get("effect")) is not None]
    tested_across = bool(across and across.get("n_tested"))
    units = f"{int(across['n'])} {plural(int(across['n']), across['unit'])}" if tested_across else ""
    notes = [{"text": POLAR_UNIT_ACROSS.format(units=units) if tested_across else POLAR_UNIT, "kind": "caveat"}]
    if shared:
        notes.append({"text": "The cells of " + _and(list(shared)) + " share one direction (a mask-to-image "
                      "shift or a stain gradient does this). The test removes each spatial block's mean "
                      "direction, but per-cell angles of these markers are suspect.", "kind": "warning"})
    contract = {"n_images": int(images), "blocks": int(blocks), "p_read": images == 1,
                "test": "spatial blocks against a minimum effect", "tested": int(tested)}
    if not usable:
        words = {"fewCells": "too few scored cells", "fewBlocks": "too few spatial blocks",
                 "self": "a marker toward itself"}
        why = "; ".join(f"{v:,} with {words.get(k, k)}" for k, v in (untested or {}).items() if v)
        return {"headline": {"strong": "No pair had enough scored cells to test",
                             "rest": (f" ({why})." if why else ".") + " A pair needs 30 cells with neighbors "
                                     "carrying the other, over 8 spatial blocks or more: choose more markers, a "
                                     "larger radius, or larger images."},
                "contract": contract, "notes": notes}
    hits = [r for r in usable if images == 1 and _finite(r.get("padj")) is not None and r["padj"] < ALPHA]
    if images > 1:
        # Over several images the lead is a pair tested in the most of them: a pair one image tested, on a few
        # dozen cells, is no "mean over 4 images" (owner 2026-12-16, Ly6G toward ly6g-cells in 1 of 4).
        most = max(int(r.get("images") or images) for r in usable)
        usable = [r for r in usable if int(r.get("images") or images) == most]
    reach = bool(tested_across and across.get("can_reach_alpha"))
    if reach:
        # A pair that passes across the images leads, whichever images tested it: its own n is in the p.
        hits = [r for r in rows if _finite(r.get("effect")) is not None
                and _finite(r.get("p_adjusted")) is not None and r["p_adjusted"] < ALPHA]
    elif images > 1:
        # No p across the images: a pair leads by the images it passes in.
        most = max((int(r.get("passed") or 0) for r in usable), default=0)
        hits = [r for r in usable if most and int(r.get("passed") or 0) == most]
    lead = max(hits or usable, key=lambda r: abs(r["effect"]))
    way = "toward" if lead["effect"] > 0 else "away from"
    who, toward = _polar_pair(lead, toward_column, group_column)
    contract.update(marker=lead["marker"], toward=lead["toward"], group=lead.get("group"), effect=lead["effect"],
                    significant=len(hits))
    strong = f"{who} points {way} {toward}"
    # A pair no test stands behind is never the bold line: it is named after, as the largest.
    read = _finite(lead.get("padj")) if images == 1 else (True if reach else lead.get("passed"))
    largest = strong[:1].upper() + strong[1:]
    if not hits and read is not None:
        strong = "No marker points toward or away from another beyond chance"
    if images == 1:
        p = _finite(lead.get("padj"))
        # The lead pair's own blocks: summed over every row they would count each block once per pair.
        blocks = int(lead.get("blocks") or blocks)
        contract["blocks"] = blocks
        said = f"score {lead['effect']:+.3f}"
        if p is not None and not hits:
            return {"headline": {"strong": strong,
                                 "rest": f".{none_pass(len(usable), 'tested pairs')} an adjusted p below {ALPHA:g}. "
                                         f"Largest: {largest} ({said}, adjusted p {p_text(p)}, {blocks:,} spatial "
                                         "blocks). That does not show the cells point nowhere."},
                    "contract": contract, "notes": notes}
        rest = (f" (score {lead['effect']:+.3f}, adjusted p {p_text(p)}, {blocks:,} spatial blocks)."
                if p is not None else f" (score {lead['effect']:+.3f}).")
        if hits:
            rest += f" {len(hits)} of {len(usable)} tested pairs pass an adjusted p below {ALPHA:g}."
    else:
        seen = int(lead.get("images") or images)
        over = f"over {images} images" if seen == images else f"in {seen} of {images} images"
        passed = lead.get("passed")
        way_p = (f"; adjusted p below {ALPHA:g} in {passed} of {'them' if seen > 1 else 'it'}"
                 if passed is not None and seen > 1 else
                 (f"; adjusted p {'below' if passed else 'not below'} {ALPHA:g}" if passed is not None else ""))
        contract.update(images_tested=seen, images_passed=passed)
        if tested_across:
            total = int(across["n_tested"])
            passing = sum(1 for r in across["rows"].values() if r["p_adjusted"] < ALPHA) if reach else 0
            contract.update(p_read=reach, test="signed-rank across images", significant=passing,
                            across={"n": across["n"], "unit": across["unit"], "tested": total})
            n = int(lead.get("n_replicates") or across["n"])
            if reach and hits:
                rest = (f" (mean score {lead['effect']:+.3f} {over}; adjusted p {p_text(lead['p_adjusted'])} across "
                        f"{n} {plural(n, across['unit'])}). {passing} of {total:,} tested pairs "
                        f"{plural(passing, 'passes', 'pass')} an adjusted p below {ALPHA:g}.")
            elif reach and passing:
                rest = (f" across {units}, over all cells. {passing} {plural(passing, 'pair', 'pairs')} within one "
                        f"cell type {plural(passing, 'passes', 'pass')}: By cell type shows them.")
            elif reach:
                rest = (f": none of {total:,} tested pairs passes an adjusted p below {ALPHA:g} across {units}. "
                        f"Largest: {largest} (mean score {lead['effect']:+.3f} {over}). That does not show the "
                        "cells point nowhere.")
            else:
                floor = across.get("min_p")
                rest = (f" (mean score {lead['effect']:+.3f} {over}). Across {units} the test cannot reach "
                        f"p < {ALPHA:g}" + (f" (smallest possible p {floor:.3g})" if floor is not None else "")
                        + ": this describes the images.")
            return {"headline": {"strong": strong, "rest": rest}, "contract": contract, "notes": notes}
        if not hits and passed is not None:
            rest = (f" in any image. Largest: {largest} (mean score {lead['effect']:+.3f} {over}). That does not "
                    "show the cells point nowhere.")
        else:
            rest = (f" (mean score {lead['effect']:+.3f} {over}{way_p}). Each image is tested on its own; "
                    "open One image for its p-values.")
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract, "notes": notes}


def polar_untested_types(left, *, min_cells=30) -> dict | None:
    """Cell polarization toward cell types: the types SCIMAP Pro tested in no image, so no heatmap column. A few
    are named; many are counted, three named (owner 2026-12-16: in the notes, never over the plot)."""
    left = [str(v) for v in left]
    if not left:
        return None
    if len(left) <= 3:
        which = _and(left)
    else:
        which = f"{len(left)} cell types ({', '.join(left[:3])} and {len(left) - 3} more)"
    them = "it" if len(left) == 1 else "them"
    return {"text": f"Not tested toward {which}: in every image fewer than {min_cells} scored cells had {them} "
                    "nearby, or they sat in under 8 spatial blocks, so the heatmap has no column for "
                    f"{them}. Lowering Fewest cells (More settings) may test {them}.", "kind": "caveat"}


#: The fewest cells touching a carrier for a pair to lead the untested contact note.
INTERFACE_LEAST = 10


def polar_interface(rows, *, images=1, toward_column=None, group_column=None) -> dict | None:
    """At the contact (the result's `interface` columns, Neighbors Touching), one note: the marker brightest on
    the border a cell shares with the carriers against the rest of its outline. `rows`: `[{marker, toward, group,
    difference, padj, cells}]`, averaged over images when there are several (then no p). None without rows."""
    usable = [r for r in rows if _finite(r.get("difference")) is not None]
    if not usable:
        return None
    hits = [r for r in usable if images == 1 and _finite(r.get("padj")) is not None and r["padj"] < ALPHA]
    enough = [r for r in usable if (r.get("cells") or 0) >= INTERFACE_LEAST] or usable
    lead = max(hits or enough, key=lambda r: abs(r["difference"]))
    cells = int(lead.get("cells") or 0)
    who, toward = _polar_pair(lead, toward_column, group_column)
    way = "brighter" if lead["difference"] > 0 else "dimmer"
    text = f"At the contact: {who} is {way} on the border it shares with {toward} than on the rest of its outline"
    if images > 1:
        text += f" (mean difference {lead['difference']:+.2f} log2 over {images} images; each image tested alone)."
    elif hits:
        text += (f" (difference {lead['difference']:+.2f} log2, adjusted p {p_text(lead['padj'])}); "
                 f"{len(hits)} of {len(usable)} pairs pass an adjusted p below {ALPHA:g}.")
    else:
        text = (f"At the contact: none of {len(usable)} pairs is brighter or dimmer on the shared border than on "
                f"the rest of the outline (adjusted p below {ALPHA:g}); the largest is {who} toward {toward}, "
                f"{lead['difference']:+.2f} log2 over {cells:,} {'cell' if cells == 1 else 'cells'}.")
    return {"text": text, "kind": "finding"}


def polarization_measured(rows, *, shared=()) -> dict:
    """Cell polarization without cell types (`im.polarization` only): how many cells carry a vector per marker.
    `rows`: `[{marker, measured, cells}]` summed over images."""
    notes = [{"text": "Measured only: this step ran before Cell polarization tested marker pairs. Run it again "
                      "to test which markers point toward which neighbors.", "kind": "caveat"}]
    if shared:
        notes.append({"text": "The cells of " + _and(list(shared)) + " share one direction (a mask-to-image shift "
                      "or a stain gradient does this); their per-cell angles are suspect.", "kind": "warning"})
    contract = {"p_read": False, "test": None, "markers": [r["marker"] for r in rows]}
    measured = [r for r in rows if r.get("measured")]
    if not measured:
        return {"headline": {"strong": "No cell was bright enough to measure",
                             "rest": ". Lower the minimum signal-to-noise in More settings."},
                "contract": contract, "notes": notes}
    lead = max(measured, key=lambda r: r["measured"])
    cells = lead.get("cells") or 0
    of = f" of {cells:,}" if cells else ""
    strong = f"{lead['measured']:,}{of} cells carry a {lead['marker']} vector"
    rest = (f"; {len(measured)} of {len(rows)} markers measured." if len(rows) > 1 else ".")
    rest += " Cells too dim, too close to a bright neighbor or on the image edge are left out."
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract, "notes": notes}


def aggregates(per_image, *, purity=None, reach="", below="non-significant", sample_word="image",
               column=None, found=None) -> dict:
    """Cell aggregates: the share of cells in a patch one cell type fills at `purity`, the types holding most, the
    range by image, and (`found`, `results.aggregates_patches`) which types gather in patches more than by chance. The
    other cells are below the purity threshold, stored as `below`. `per_image`: `{image: {aggregate: cells}}`."""
    totals, inside, by_type = [], [], {}
    for counts in per_image.values():
        total = sum(counts.values())
        n_in = sum(v for k, v in counts.items() if k != below)
        if total:
            totals.append(total)
            inside.append(n_in / total)
        for k, v in counts.items():
            if k != below:
                by_type[k] = by_type.get(k, 0) + v
    n_cells, n_in = sum(totals), sum(by_type.values())
    at = f" at {purity:g}% purity" if isinstance(purity, (int, float)) else ""
    contract = {"in_aggregates": n_in / n_cells if n_cells else 0.0, "purity": purity, "p_read": False,
                "test": None, "types": {k: v for k, v in sorted(by_type.items(), key=lambda kv: -kv[1])}}
    within = f" {reach.lstrip(', ')}" if reach else ""
    notes = [{"text": (f"A patch: the neighborhood{within} is at least {purity:g}% one cell type."
                       if isinstance(purity, (int, float)) else f"A patch: the neighborhood{within} is one cell type."),
              "kind": "caveat"},
             {"text": f"No test: the other cells are below the purity threshold (stored as '{below}').",
              "kind": "caveat"}]
    if not n_in:
        return {"headline": {"strong": "No cell's neighborhood is filled by one cell type",
                             "rest": f"{at}. A lower purity finds broader patches."},
                "contract": contract, "notes": notes}
    if found:
        return _patches(found, contract, within, sample_word, column)
    top = sorted(by_type.items(), key=lambda kv: -kv[1])[:3]
    strong = f"{_share(n_in / n_cells)} of cells are in a patch of one cell type"
    rest = ": " + _and([f"{feature_name(k, column)} ({_share(v / n_cells)})" for k, v in top])
    if len(inside) > 1:
        rest += f"; {_share(min(inside))} to {_share(max(inside))} by {sample_word}"
    return {"headline": {"strong": strong, "rest": rest + "."}, "contract": contract, "notes": notes}


def _patches(found, contract, within, sample_word, column) -> dict:
    """The headline of patches counted and compared with chance: the types that gather more than it gives."""
    across, name = found.get("across"), lambda r: feature_name(r["key"], column)
    scored = [r for r in found["types"] if r.get("beyond") is not None]
    read = bool(across and across.get("can_reach_alpha"))
    # A median of 0 is not gathering, however small its p: a few samples with patches put it there.
    passing = [r for r in scored if read and r.get("p_adjusted") is not None and r["p_adjusted"] < ALPHA
               and r["beyond"] > 0]
    contract.update(p_read=read, across_images=across, fixed=found["fixed"], gathers=[r["key"] for r in passing],
                    beyond={r["key"]: r["beyond"] for r in scored})
    notes = [{"text": _patch_said(found, within), "kind": "caveat"},
             {"text": f"Chance: the {sample_word}'s cell types laid out at random over its own cells"
                      + (f", {_and([feature_name(f, column) for f in found['fixed']])} held in place."
                         if found["fixed"] else ". Types kept out of a structure, such as tumor nests, are crowded into "
                         "the rest and form patches for that alone: set Held in place to leave that out."),
              "kind": "caveat"}]
    if not across:
        notes.append({"text": f"Against chance is one value per {sample_word}; a test needs 3 or more.", "kind": "caveat"})
    elif not read:
        notes.append({"text": f"With {across['n']} {plural(across['n'], across['unit'])} the test cannot reach "
                              f"p < {ALPHA:g}: this describes them.", "kind": "caveat"})
    if not scored:
        return {"headline": {"strong": f"No {sample_word} holds enough cells of a type to compare its patches with "
                                       "chance", "rest": "."}, "contract": contract, "notes": notes}
    # Told as what was seen, the type furthest above chance first: patches set against chance inside an image pass a
    # test across them for a type that is only kept out of a structure (`seen_against`). The table keeps the p.
    lead = max(scored, key=lambda r: r["beyond"])
    above = [r for r in scored if r["beyond"] > 0]
    of = f"{_points(lead['beyond'])} points more of its cells are in a patch than chance gives"
    strong = f"{_capital(name(lead))} is furthest above chance"
    rest = f": {of}" + (f", the median across {lead['n']} {plural(lead['n'], across['unit'])}." if read and lead.get("n")
                        else f", the median of {count(lead['scored'], sample_word)}." if lead["scored"] > 1 else ".")
    if lead["beyond"] <= 0:
        strong, rest = "No cell type is in patches more than chance gives", "."
    elif read and len(scored) > 1:
        rest += f" {len(above)} of {count(len(scored), 'cell type')} {plural(len(above), 'is', 'are')} above chance."
    if read:
        if above:
            seen_against(contract, LAYOUT, name(lead), f"{_points(lead['beyond'])} points above chance", above=len(above))
        else:
            seen_against(contract, LAYOUT, "Cell types", "none above chance")
        notes.append({"text": INSIDE_SAID, "kind": "caveat"})
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract, "notes": notes}


def _points(share) -> str:
    """A share's difference in points of a hundred: "9.0", "13"."""
    size = 100 * float(share)
    return f"{size:.0f}" if abs(size) >= 9.95 else f"{size:.1f}"


def _patch_said(found, within) -> str:
    """What counts as a patch at these settings."""
    least = found["least"]
    many = f"{least} or more neighboring cells, each" if least > 1 else "neighboring cells, each"
    return f"A patch: {many} with a neighborhood{within} that is at least {found['purity']:g}% one cell type."


def hotspot_rank(rows) -> list:
    """`[(feature, {hot, cold, cells, shares})]`, the share of hot cells highest first: the order the Hotspots
    headline names them in, and the one its tissue map opens on (`results.hotspots_top`)."""
    pooled = {}
    for r in rows:
        p = pooled.setdefault(str(r["feature"]), {"hot": 0, "cold": 0, "cells": 0, "shares": []})
        p["hot"] += int(r.get("hot") or 0)
        p["cold"] += int(r.get("cold") or 0)
        p["cells"] += int(r.get("cells") or 0)
        if r.get("cells"):
            p["shares"].append(int(r.get("hot") or 0) / int(r["cells"]))
    return sorted(pooled.items(), key=lambda kv: (-(kv[1]["hot"] / kv[1]["cells"] if kv[1]["cells"] else 0),
                                                 -kv[1]["cold"]))


def _meet_words(row, across) -> str:
    """How often hotspots meet against chance, and what the test across the replicates says of it."""
    return f"{times(row['log2'])} as often as chance gives"


def _shared_said(shared, named, sample_word) -> tuple:
    """`(strong, rest, notes, contract)` of the part of a Hotspots headline about several at once.
    `shared`: `results.hotspots_shared`."""
    across, whole, pairs = shared.get("across"), shared.get("whole"), shared.get("pairs") or []
    tested = across is not None and across.get("can_reach_alpha")
    over = (f" across {across['n']} {plural(across['n'], across['unit'])}" if across else "")
    more = [r for r in pairs if r.get("log2") is not None and r["log2"] > 0]
    more.sort(key=lambda r: -r["log2"])
    readable = [r for r in more if not {str(r["a"]).lower(), str(r["b"]).lower()} & NOT_A_TYPE] or more
    contract = {"across_images": across, "pairs": len(pairs), "pairs_more": len(more) if tested else None,
                "p_read": bool(tested)}
    model = PLACED if shared.get("marker") else SLID
    median = f", the median{over}" if across else ""
    strong, rest = None, ""
    least, members = shared.get("least"), shared.get("members") or []
    if members:
        held = shared["set"]
        names = _and([named(m) for m in members])
        what = names if least == len(members) else f"at least {least} of {names}"
        contract.update(together=shared["name"], together_images=held["images_with"],
                        together_share=held["share"], together_log2=(whole or {}).get("log2"))
        n = held["images"]
        if held["images_with"]:
            where = (f" in {held['images_with']} of {count(n, sample_word)}" if n > 1 else "")
            strong = _capital(f"{what} are concentrated together{where}")
            rest = f", {_share(held['share'])} of cells."
        else:
            strong = f"No place where {what} are concentrated together"
            rest = "."
        if tested and whole and whole.get("log2") is not None:
            rest += f" Their hotspots meet {_meet_words(whole, across)}{median}."
            seen_against(contract, model, "Their hotspots", _meet_words(whole, across), above=int(whole["log2"] > 0),
                         line=f"Hotspots of {names} meet {_meet_words(whole, across)}")
        if len(members) > 2 and tested and readable[:2]:
            two = readable[:2]
            rest += (" Of the pairs, " + _and([f"{named(r['a'])} with {named(r['b'])}" for r in two])
                     + f" {plural(len(two), 'meets', 'meet')} most: " + _and([times(r["log2"]) for r in two]) + ".")
    elif tested and pairs:
        rest = (f" Hotspots meet more often than chance gives in {len(more)} of {count(len(pairs), 'pair')}{median}"
                + (f", most {named(readable[0]['a'])} with {named(readable[0]['b'])} ({times(readable[0]['log2'])})"
                   if readable else "") + ".")
        lead = readable[0] if readable else None
        seen_against(contract, model, f"{named(lead['a'])} with {named(lead['b'])}" if lead else "Hotspots",
                     _meet_words(lead, across) if lead else "no more often than chance gives", above=len(more),
                     line=(f"Hotspots of {named(lead['a'])} and {named(lead['b'])} meet {_meet_words(lead, across)}"
                           if lead else "No two cell types' hotspots meet more often than chance gives"))
    notes = []
    if members:
        notes.append("Together: a cell counts when it is hot for " + (
            "every one" if least == len(members) else f"at least {least}")
            + ", by the weakest of their p-values, with the same false discovery rate. All on one map marks cells hot "
              "for each on its own, which are more.")
    if pairs:
        notes.append(("Chance: each map slid over the others inside its image, so hotspots keep their size and the "
                      "types still compete for room" if not shared.get("marker") else
                      "Chance: hotspots of these sizes placed independently")
                     + f"; one value per {sample_word}, tested{over}." if across else
                     f"Against chance is one value per {sample_word}; a test needs 3 or more.")
        if across and not tested:
            floor = across.get("min_p")
            notes.append(f"With {across['n']} {plural(across['n'], across['unit'])} the test cannot reach "
                         f"p < {ALPHA:g}" + (f" (smallest possible p {floor:.3g})" if floor is not None else "")
                         + ": this describes them.")
        elif tested:
            notes.append(INSIDE_SAID)
        if not shared.get("marker"):
            notes.append(f"{_and([named(f) for f in shared['fixed']])} kept in place when chance was measured."
                         if shared.get("fixed") else
                         "Types kept out of one structure, such as tumor nests, share what is left and meet more for "
                         "that alone: set Held in place to leave that out.")
    return strong, rest, notes, contract


def hotspots(rows, *, alpha=ALPHA, reach="", marker=False, sample_word="image", column=None, shared=None) -> dict:
    """Hotspots: the cell type or marker most often called hot (Getis-Ord, each cell against the rest of its
    own image, the false discovery rate applied per image), its hot and cold cells, and the next ones.
    `rows`: `[{feature, image, hot, cold, cells}]`. `shared` (`results.hotspots_shared`): where several are hot at
    once and whether their hotspots meet more than by chance; several looked for together lead the line."""
    ranked = hotspot_rank(rows)
    # In the rows' own order (the contract's names), not the ranking's.
    pooled = {name: dict(ranked)[name] for name in dict.fromkeys(str(r["feature"]) for r in rows)}
    contract = {"alpha": alpha, "names": list(pooled), "p_read": True, "unit": "cell",
                "hot": {k: v["hot"] for k, v in pooled.items()}, "cold": {k: v["cold"] for k, v in pooled.items()}}
    # The headline says the calls (computed); what hot means, the method and why calls appear anyway are notes.
    what_hot = "high" if marker else "concentrated"
    what_cold = "low" if marker else "sparse"
    notes = [f"Hot: cells where it is {what_hot} among their neighbors; cold: where it is {what_cold} "
             f"(Getis-Ord, false discovery rate {alpha:g} within each {sample_word}{reach}).",
             f"Relative to each {sample_word}: tissue with no structure still gives some calls, and neighbors "
             "share neighbors, so calls are not independent."]
    out_notes = [{"text": t, "kind": "caveat"} for t in notes]
    if not ranked or not any(v["hot"] or v["cold"] for _, v in ranked):
        what = "the marker" if marker else ("the cell type" if len(pooled) == 1 else f"{len(pooled)} cell types")
        return {"headline": {"strong": f"No hot or cold cells for {what}", "rest": "."},
                "contract": contract, "notes": out_notes}

    def named(feature):
        return str(feature) if marker else feature_name(feature, column)

    said = None
    if shared:
        strong, said, more_notes, extra = _shared_said(shared, named, sample_word)
        contract.update(extra)
        out_notes += [{"text": t, "kind": "caveat"} for t in more_notes]
        if strong:
            return {"headline": {"strong": strong, "rest": said}, "contract": contract, "notes": out_notes}
    name, lead = ranked[0]
    share = f" ({_share(lead['hot'] / lead['cells'])})" if lead["cells"] else ""
    strong = f"{_capital(named(name))}: {count(lead['hot'], 'hot cell')}{share}"
    rest = f" and {lead['cold']:,} cold" if lead["cold"] else ""
    if len(lead["shares"]) > 1:
        rest += f", {_share(min(lead['shares']))} to {_share(max(lead['shares']))} by {sample_word}"
    rest += "."
    more = [f"{named(k)} ({_share(v['hot'] / v['cells'])})" for k, v in ranked[1:3] if v["cells"] and v["hot"]]
    if more:
        rest += f" Then {_and(more)}."
    rest += said or ""
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract, "notes": out_notes}


#: Why a p over the cells of one image is never read, in the step's own words.
CELLS_NOT_SAMPLES = "cells of one image are not independent"


def not_tested(n_images, sample_word="image") -> str:
    """What a step that measured inside each image says where no test across them ran."""
    if 1 < int(n_images or 0) < ACROSS_MIN:
        return f"No test: {CELLS_NOT_SAMPLES}, and a test across {sample_word}s needs {ACROSS_MIN}."
    return f"No test: {CELLS_NOT_SAMPLES}."


def gradient_rank(records) -> list:
    """Distance gradients' markers, the largest median trend first. `[(feature, [rows])]`, each row
    `{feature, image, rho, cells}`. A p over the cells of an image ranks nothing: with many cells it is small for a
    trend of no size."""
    per = {}
    for r in records:
        per.setdefault(str(r["feature"]), []).append(r)

    def key(item):
        rhos = [v for v in (_finite(r.get("rho")) for r in item[1]) if v is not None]
        return (-abs(_median(rhos)) if rhos else 0.0, item[0])

    return sorted(per.items(), key=key)


def gradients(records, reference, *, far="", left_out=(), min_cells=None, sample_word="image",
              feature_word="marker", column=None) -> dict:
    """Distance gradients with no test across patients (fewer than three images): the marker whose trend with distance
    from the structure is largest (a Spearman trend per image), and the next ones. It describes: cells are not
    independent samples, so no p is read. `records`: `[{feature, image, rho, cells}]`; `left_out`: the images with no
    result."""
    ranked = gradient_rank(records)
    images = sorted({str(r["image"]) for r in records})
    ref = feature_name(reference, column) if reference not in (None, "") else "the structure"
    contract = {"reference": reference, "p_read": False, "describes": True, "tested": False, "unit": "cell",
                "test": None, "names": [f for f, _ in ranked], "n_images": len(images), "left_out": list(left_out)}
    notes = [f"Spearman trend in each {sample_word} on its own{far}.",
             f"Steady rise or fall only: a {feature_word} that peaks partway out scores near zero (see the profile)."]
    gone = ""
    if left_out:
        why = f"too few {ref} cells" + (f", or fewer than {int(min_cells):,} others" if min_cells else "")
        gone = f" Left out: {_and(list(left_out)[:4])}{' and more' if len(left_out) > 4 else ''} ({why})."
    out_notes = [{"text": t, "kind": "caveat"} for t in notes]
    untested = " " + not_tested(len(images), sample_word)

    def middle(rows):
        rhos = [v for v in (_finite(r.get("rho")) for r in rows) if v is not None]
        return _median(rhos) if rhos else 0.0

    if not ranked:
        return {"headline": {"strong": f"No trend measured with distance from {ref}", "rest": "." + gone},
                "contract": contract, "notes": out_notes}
    name, rows = ranked[0]
    med = middle(rows)
    near = "higher near it" if med < 0 else "lower near it"
    over = f", the median of {count(len(rows), sample_word)}" if len(rows) > 1 else ""
    rest = f" (Spearman ρ {med:+.2f}{over}; {near})."
    more = [f"{f} ({middle(rws):+.2f})" for f, rws in ranked[1:3]]
    if more:
        rest += f" Then {', '.join(more)}."
    contract.update(lead=name, rho=med)
    return {"headline": {"strong": f"Largest trend with distance from {ref}: {name}", "rest": rest + untested + gone},
            "contract": contract, "notes": out_notes}


def trend_rank(trends, alpha=ALPHA) -> list:
    """Distance gradients' trends, tested across the patients, the one to name first: those that pass, never first one
    that could be the structure's own light; inside the cells that carry the marker (`carrier`) before the others,
    where a neighbor's light can make one, and any cell type before all cells, which also carry the mix; then the
    surest, the largest among equals. `trends`: `[{marker, cells, n, median, p, near, far, light, carrier}]`."""
    most = max((t["n"] for t in trends), default=0)
    typed = any(t["cells"] != "all" for t in trends)

    def key(t):
        passes = t["p"] is not None and t["p"] < alpha
        return (not passes, bool(t["light"]), t["n"] * 2 < most, typed and t["cells"] == "all",
                typed and not t.get("carrier"),
                t["p"] if t["p"] is not None else 1.0, -abs(t["median"]), t["marker"], t["cells"])

    return sorted(trends, key=key)


def trends(found, reference, *, n, unit="image", min_p=None, reach="", left_out=(), min_cells=None, column=None,
           types=None, feature_word="marker", sample_word="image", alpha=ALPHA) -> dict:
    """Distance gradients over three images or more: the surest trend across the patients, inside a cell type where
    the step read them, with how many patients agree. Notes name what a trend can be instead: the structure's own
    light, or the mix of cells."""
    ref = feature_name(reference, column) if reference not in (None, "") else "the structure"
    ranked = trend_rank(found, alpha)
    kept = [t for t in ranked if t["p"] is not None and t["p"] < alpha]
    many = plural(2, unit)

    def named(t):
        return t["marker"] + ("" if t["cells"] == "all" and not types else " in all cells" if t["cells"] == "all"
                              else f" in {feature_name(t['cells'], types)}")

    contract = {"reference": reference, "alpha": alpha, "p_read": True, "across": True, "unit": unit, "n": n,
                "test": "signed-rank", "names": list(dict.fromkeys(t["marker"] for t in ranked)), "tested": len(found),
                "passed": len(kept), "left_out": list(left_out)}
    gone = ""
    if left_out:
        why = f"too few {ref} cells" + (f", or fewer than {int(min_cells):,} others" if min_cells else "")
        gone = f" Left out: {_and(list(left_out)[:4])}{' and more' if len(left_out) > 4 else ''} ({why})."
    notes = [{"text": f"Each {sample_word} gives one trend for each {feature_word}"
              + (" in each cell type" if types else "") + f" (Spearman{reach}); the test asks if the {many} agree "
              f"(signed-rank, each {unit} counted once, adjusted over all {len(found):,}).", "kind": "caveat"}]
    if min_p is not None and min_p >= alpha:
        notes.append({"text": f"With {count(n, unit)} the smallest possible p is {min_p:.3g}: nothing can pass.",
                      "kind": "warning"})
    light = list(dict.fromkeys(t["marker"] for t in kept if t["light"]))
    if light:
        notes.append({"text": f"{_and(light[:4])}{' and more' if len(light) > 4 else ''} "
                              f"{'falls' if len(light) == 1 else 'fall'} with distance and "
                              f"{'is' if len(light) == 1 else 'are'} brighter in {ref} itself than in the cells beside "
                              "it: light from it could look the same.", "kind": "warning"})
    by = {(t["marker"], t["cells"]): t for t in found}
    mixed, opposite = [], []
    for t in kept:
        if t["cells"] != "all" or not types:
            continue
        inside = [v for (m, g), v in by.items() if m == t["marker"] and g != "all"]
        held = [v for v in inside if v["p"] is not None and v["p"] < alpha]
        turned = next((v for v in held if v.get("carrier") and v["median"] * t["median"] < 0), None)
        if turned:
            opposite.append((t, turned))
        elif inside and not any(v["median"] * t["median"] > 0 for v in held):
            mixed.append(t)
    if opposite:
        t, v = opposite[0]
        way = ("rises", "falls") if t["median"] > 0 else ("falls", "rises")
        notes.append({"text": f"{t['marker']} {way[0]} over all cells but {way[1]} inside "
                              f"{feature_name(v['cells'], types)}, the cells that carry it: over all cells you read "
                              "which cells are there, not how they change.", "kind": "caveat"})
    if mixed:
        way = "rises or falls" if len(mixed) > 1 else "rises" if mixed[0]["median"] > 0 else "falls"
        notes.append({"text": f"{_and([t['marker'] for t in mixed[:4]])} {way} "
                              "over all cells but not the same way inside any cell type: that is which cells are there, "
                              "not cells that change.", "kind": "caveat"})
    if not kept:
        strong = f"No {feature_word} rises or falls with distance from {ref} across the {many}"
        rest = f" ({count(len(found), 'trend')}, {count(n, unit)})."
        # Few patients over many genes cannot pass, however well they agree: that is not the same as no change.
        most = max((t["n"] for t in found), default=0)
        same = sorted((t for t in found if t["n"] == most >= 3 and not t["light"] and most in (t["near"], t["far"])),
                      key=lambda t: (not t.get("carrier"), -abs(t["median"])))
        if same and min_p is not None and min_p * len(found) >= alpha * len(same):
            strong = f"No {feature_word}'s change with distance from {ref} can be proven with {count(n, unit)}"
            rest = (f": over {len(found):,} trends none can pass, however well the {many} agree. {len(same):,} go the same "
                    f"way in all {most}, first " + _and([f"{named(t)} ({'falls' if t['median'] < 0 else 'rises'}, median "
                                                         f"{t['median']:+.2f})" for t in same[:3]]) + ".")
            notes.append({"text": f"Test fewer {feature_word}s, chosen before looking at these, to be able to tell.",
                          "kind": "caveat"})
        return {"headline": {"strong": strong, "rest": rest + gone}, "contract": contract, "notes": notes}
    lead = kept[0]
    way = "falls" if lead["median"] < 0 else "rises"
    agree = lead["near"] if lead["median"] < 0 else lead["far"]
    contract.update(lead=lead["marker"], cells=lead["cells"], rho=lead["median"], agree=agree)
    strong = f"{named(lead)} {way} with distance from {ref} in {agree} of {lead['n']} {many}"
    rest = (f" ({'higher' if way == 'falls' else 'lower'} near it; median trend {lead['median']:+.2f}, adjusted p "
            f"{p_text(lead['p'])}).")
    seen, more = {lead["marker"]}, []
    for t in kept[1:]:
        if t["marker"] not in seen and not t["light"] and len(more) < 2:
            seen.add(t["marker"])
            more.append(f"{named(t)} {'falls' if t['median'] < 0 else 'rises'}")
    if more:
        rest += f" Then {_and(more)}."
    rest += f" {len(kept):,} of {len(found):,} trends hold across the {many}."
    return {"headline": {"strong": strong, "rest": rest + gone}, "contract": contract, "notes": notes}


def boundary(records, per_image, *, composition=None, regions="", reach="", foreign=None,
             sample_word="image", labels=None, below=None) -> dict:
    """Boundaries: the share of cells on an interface between regions, the largest interface (the region, the
    one it faces, its cells) and with cell labels what that interface is mostly made of; the range by image, the
    share of the region and the settings are notes. Nothing is tested. `records`: `[{image, region, faces, cells,
    share}]`; `per_image`: `{image: (interface cells, cells)}`; `composition`: `[{region, faces, phenotype,
    share}]`; `regions`: the regions column; `labels`: the cell labels column (a region of aggregates is named by
    its cell type); `below`: the value of cells outside every aggregate."""
    n_in = sum(int(i) for i, _ in per_image.values())
    n = sum(int(t) for _, t in per_image.values())
    pairs = {}
    for r in records:
        p = pairs.setdefault((str(r["region"]), str(r["faces"])), {"cells": 0, "shares": []})
        p["cells"] += int(r.get("cells") or 0)
        if _finite(r.get("share")) is not None:
            p["shares"].append(float(r["share"]))
    contract = {"p_read": False, "test": None, "interface": n_in / n if n else 0.0,
                "pairs": {f"{a} → {b}": v["cells"] for (a, b), v in pairs.items()}}
    aggregates = _name_base(regions) == "aggregates"

    def region_name(value):
        if below is not None and str(value) == str(below):
            return "cells outside aggregates" if aggregates else str(value)
        if aggregates:
            return f"{feature_name(value, labels)} aggregates"
        return feature_name(value, regions)

    within = f" {reach.lstrip(', ')}" if reach else ""
    share = f"at least {100 * float(foreign):g}% of its" if isinstance(foreign, (int, float)) else "some"
    notes = [f"An interface cell has {share} neighbors{within} in another region.",
             "No test: two regions that meet along a long line always have many interface cells."]
    what = (f" between {column_title(regions)}" if _name_base(regions) else f" between {regions} regions") if regions \
        else " between regions"
    if not n_in or not pairs:
        return {"headline": {"strong": f"No cell sits on an interface{what}",
                             "rest": ". A larger radius or a lower share makes interfaces thicker."},
                "contract": contract, "notes": [{"text": t, "kind": "caveat"} for t in notes if t]}
    (region, faces), lead = max(pairs.items(), key=lambda kv: (kv[1]["cells"], kv[0]))
    strong = f"{_share(n_in / n)} of cells sit on an interface{what}"
    rest = f"; the largest: {region_name(region)} facing {region_name(faces)}, {count(lead['cells'], 'cell')}"
    made = [c for c in composition or () if str(c.get("region")) == region and str(c.get("faces")) == faces]
    if made:
        top = max(made, key=lambda c: _finite(c.get("share")) or 0.0)
        rest += f", mostly {feature_name(top['phenotype'], labels)} ({_share(_finite(top.get('share')) or 0.0)})"
        contract["makeup"] = {str(c["phenotype"]): _finite(c.get("share")) for c in made}
    rest += "."
    if lead["shares"]:
        word = "a median " if len(lead["shares"]) > 1 else ""
        said = region_name(region)
        whose = f"the {said}" if said.startswith("cells ") else f"the cells of {said}"
        notes.insert(0, f"The largest interface holds {word}{_share(_median(lead['shares']))} of {whose}.")
    shares = [i / t for i, t in per_image.values() if t]
    if len(shares) > 1:
        notes.insert(0, f"From {_share(min(shares))} to {_share(max(shares))} of cells by {sample_word}.")
    # The lead and its make-up in words, for "In your result" ("cells outside aggregates facing cluster 8
    # aggregates", never "non-significant facing 8").
    contract.update(lead=f"{region} → {faces}", lead_cells=lead["cells"],
                    lead_said=[region_name(region), region_name(faces)])
    if made:
        contract["makeup_said"] = {str(c["phenotype"]): feature_name(c["phenotype"], labels) for c in made}
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract,
            "notes": [{"text": t, "kind": "caveat"} for t in notes if t]}


def _edge_said(row, focus, labels, first=False) -> str:
    """One cell type at one place around a region: "fewer CD4 T cells just outside Tumor (0.53x expected)"."""
    many = "more" if row["log_ratio"] > 0 else "fewer"
    where = {"outer edge": f"just outside {focus}", "inner edge": f"just inside {focus}",
             "inside": f"inside {focus} as a whole"}.get(row["place"], row["place"])
    name = feature_name(row["type"], labels)
    said = f"{many} {name}{'' if name.endswith('s') else 's'} {where} ({times(row['log_ratio'])} expected"
    return (said[:1].upper() + said[1:] if first else said) + ")"


def region_edge(rows, across, *, focus, shares=(), reach="", foreign=None, sample_word="image", left_out=(),
                labels=None) -> dict:
    """Boundaries around one region: the cell types that stand on either side of its edge more or less than their
    share of that side. `rows`: `[{type, place, log_ratio, more, fewer, n, p_adjusted}]`; `across`: the test across
    images or patients (`{n, unit, n_tested, hits, can_reach_alpha, min_p}`) or None; `shares`: the share of the
    region's cells on its inner edge, per image; `left_out`: the types the region is made of."""
    share = f"at least {100 * float(foreign):g}% of its" if isinstance(foreign, (int, float)) else "some"
    contract = {"p_read": bool(across and across.get("n_tested")), "test": "signed-rank" if across else None,
                "across": across, "focus": focus, "edge_share": _median(list(shares)) if shares else None}
    notes = []
    at = [r for r in rows if r["place"] in ("outer edge", "inner edge")]
    hits = sorted((r for r in at if r.get("p_adjusted") is not None and r["p_adjusted"] < ALPHA),
                  key=lambda r: (str(r["type"]).lower() in NOT_A_TYPE, r["p_adjusted"], -abs(r["log_ratio"])))
    units = ""
    if across and across.get("n_tested"):
        units = f"{int(across['n'])} {plural(int(across['n']), across.get('unit') or sample_word)}"
    if not at:
        headline = {"strong": f"Too few cells at the edge of {focus} to compare its cell types", "rest": "."}
    elif hits:
        lead = hits[0]
        # The other side of the edge next, when something passes there: the two sides are two answers.
        second = next((r for r in hits[1:] if r["place"] != lead["place"]), None)
        agree = lead["more"] if lead["log_ratio"] > 0 else lead["fewer"]
        rest = f", in {agree} of {lead['n']} {plural(lead['n'], across.get('unit') or sample_word)}"
        if second:
            rest += f"; {_edge_said(second, focus, labels)}"
        n_types = len({r["type"] for r in hits})
        rest += (f". {n_types} cell {plural(n_types, 'type')} {plural(n_types, 'differs', 'differ')} at the edge across "
                 f"{units} (adjusted p < {ALPHA:g}).")
        headline = {"strong": _edge_said(lead, focus, labels, first=True), "rest": rest}
        contract.update(lead=[lead["type"], lead["place"]])
    elif units and across.get("can_reach_alpha"):
        headline = {"strong": f"No cell type stands at the edge of {focus} more or less than expected",
                    "rest": f" across {units} (adjusted p < {ALPHA:g}); that does not show they are spread evenly."}
    else:
        lead = max(at, key=lambda r: abs(r["log_ratio"]))
        headline = {"strong": _edge_said(lead, focus, labels, first=True),
                    "rest": f", the largest difference at the edge in "
                            f"{'this ' + sample_word if lead['n'] == 1 else str(lead['n']) + ' ' + sample_word + 's'}. "
                            f"Not tested: a test across {sample_word}s needs {ACROSS_MIN}."}
        if units and across.get("min_p") is not None:
            headline["rest"] = (f", the largest difference at the edge. With {units} the smallest possible p is "
                                f"{across['min_p']:.3g}, so none can pass.")
    if shares:
        span = (f" (from {_share(min(shares))} to {_share(max(shares))} by {sample_word})" if len(shares) > 1 else "")
        word = "A median " if len(shares) > 1 else ""
        notes.append(f"{word}{_share(_median(list(shares)))} of the cells of {focus} are on its inner edge{span}.")
    if left_out:
        named = ", ".join(feature_name(v, labels) for v in left_out)
        notes.append(f"{named} {plural(len(left_out), 'is', 'are')} left out of the shares: {focus} is made of "
                     f"{plural(len(left_out), 'it', 'them')}.")
    notes.append(f"A cell is at the edge when it has {share} neighbors{(' ' + reach.lstrip(', ')) if reach else ''} on "
                 "the other side. Another radius moves the line.")
    notes.append("Standing at an edge is a place, not a cause: it does not say a cell is held there.")
    return {"headline": headline, "contract": contract, "notes": [{"text": t, "kind": "caveat"} for t in notes]}


#: What `tl.mixedModel`'s `test` column says of a feature it fitted (else `insufficient` or `failed`).
MIXED_FITTED = ("randomIntercept", "varianceComponents")


def _mixed_effect(row, composition) -> tuple:
    """`(effect, interval)` of a mixed-model row in words: a share in points (the model fits the proportion), a
    spatial result in its own unit."""
    e, lo, hi = (_finite(row.get(k)) for k in ("effect", "ci_low", "ci_high"))
    if composition:
        said = f"{100 * e:+.1f} points of share"
        interval = f"95% interval {100 * lo:+.1f} to {100 * hi:+.1f}" if lo is not None and hi is not None else None
    else:
        said = plain(e)
        interval = f"95% interval {plain(lo)} to {plain(hi)}" if lo is not None and hi is not None else None
    return said, interval


def mixed_model(rows, params, *, groups=None, images=None, per_patient=None, composition=True, column=None,
                hand=False, sample_word="image", pairs=None) -> dict:
    """Mixed model: the feature that differs most clearly between the groups (lowest adjusted p, then the largest
    effect), its effect against the reference with its interval, the patients and images behind each arm, and its
    adjusted p; then what was not fitted and why. `rows`: `tl.mixedModel`'s rows as dicts; `groups`: `{group:
    patients}`; `images`: `{group: images}`; `per_patient`: `[fewest, most]` images per patient."""
    params = params or {}
    patient = str(params.get("nestedIn") or "patient")
    one, many = _replicate_word(patient, sample_word)
    reference = str(params.get("reference") or "")
    groups, images = dict(groups or {}), dict(images or {})
    noun = "cell types" if composition else _tested_noun("result", pairs)
    fitted = [r for r in rows if str(r.get("test")) in MIXED_FITTED and _finite(r.get("effect")) is not None]
    ranked = sorted(fitted, key=lambda r: (*_by_p(r), -abs(_finite(r.get("effect")) or 0.0)))
    short = [r for r in rows if str(r.get("test")) == "insufficient"]
    least = params.get("minGroups") or 3
    contract = {"effect": "coefficient", "reference": reference, "groups": list(groups), "patient": one,
                "per_group": list(groups.values()), "n_tests": len(fitted), "p_read": not hand,
                "describes": bool(hand), "drawn_by_hand": bool(hand), "alpha": ALPHA,
                "images": params.get("nImages"), "random_effects": params.get("randomEffects"),
                "not_fitted": len(rows) - len(fitted)}
    spread, notes = "", []
    if per_patient and len(per_patient) == 2:
        lo_n, hi_n = int(per_patient[0]), int(per_patient[1])
        contract["balanced"] = lo_n == hi_n
        if lo_n == hi_n:
            spread = (f" Every {one} has {count(lo_n, sample_word)}: Compare groups with Count each {patient} gives the "
                      f"same answer more simply.")
        else:
            notes.append(f"{lo_n} to {count(hi_n, sample_word)} per {one}, all kept: the {sample_word}s of one {one} "
                         f"share a baseline.")
    if not ranked:
        why = f" Fewer than {least} {many} in a group for {len(short)} of them." if short else ""
        return {"headline": {"strong": f"No model could be fitted for {len(rows)} {noun}",
                             "rest": "." + why + spread}, "contract": contract}
    lead = ranked[0]
    other = str(lead.get("group") or "")
    said, interval = _mixed_effect(lead, composition)
    name = feature_name(lead.get("feature"), column)
    strong = f"{name}: {said} in {other} vs {reference}" if reference else f"{name}: {said} in {other}"
    extra = [interval] if interval else []
    if other in groups and reference in groups:
        tally = f"{groups[other]} vs {groups[reference]} {many}"
        if other in images and reference in images:
            tally += f", {images[other]} vs {images[reference]} {sample_word}s"
        extra.append(tally)
    p_adj = _finite(lead.get("pval_adj"))
    if p_adj is not None and not hand:
        extra.append(f"adjusted p {p_text(p_adj)}")
    rest = f" ({'; '.join(extra)})" if extra else ""
    passed = [r for r in ranked if _finite(r.get("pval_adj")) is not None and _finite(r["pval_adj"]) < ALPHA]
    if not passed and not hand and p_adj is not None:
        # A lead in bold that did not pass read as the finding: that nothing passes first, then the largest.
        noun = noun if len({str(r.get("feature")) for r in rows}) == len(rows) else "comparisons"
        contract["passing"] = 0
        strong, rest = _no_pattern_differs(name, strong, extra, fitted, noun, {"note": None, "alpha": ALPHA}, many)
        rest += spread
        return {"headline": {"strong": strong, "rest": rest + _mixed_left(short, least, many)}, "contract": contract,
                "notes": _mixed_notes(fitted, notes, contract, column, one, sample_word)}
    bits = []
    for r in ([r for r in passed if r is not lead] if passed else ranked[1:])[:2]:
        e = _finite(r.get("effect"))
        bits.append(f"{feature_name(r.get('feature'), column)} " + (f"{100 * e:+.1f} points" if composition
                                                                    else plain(e))
                    + (f" in {r.get('group')}" if len(groups) > 2 else ""))
    if bits:
        rest += "; then " + ", ".join(bits)
    rest += "."
    if hand:
        rest += " " + HAND_NOTE
    else:
        contract["passing"] = len(passed)
        noun = noun if len({str(r.get("feature")) for r in rows}) == len(rows) else "comparisons"
        rest += some_pass(len(passed), len(fitted), noun, ALPHA) if passed else ""
    rest += spread + _mixed_left(short, least, many)
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract,
            "notes": _mixed_notes(fitted, notes, contract, column, one, sample_word)}


def _mixed_left(short, least, many) -> str:
    return f" {len(short)} not fitted: fewer than {least} {many} in a group." if short else ""


def _mixed_notes(fitted, notes, contract, column, one, sample_word) -> list:
    """A mixed model's notes: how many images a patient gave, the features whose patients did not differ beyond their
    own images, and the ones whose fit did not settle, by name."""
    def names(key, wanted):
        return list(dict.fromkeys(feature_name(r.get("feature"), column) for r in fitted
                                  if str(r.get(key)).lower() in wanted))

    def said(which):
        return _and(which[:4]) + (f" and {len(which) - 4} more" if len(which) > 4 else "")
    flat, open_ = names("singular", ("true", "1")), names("converged", ("false", "0"))
    if flat:
        contract["singular"] = len(flat)
        notes = [*notes, f"{said(flat)}: two {sample_word}s of one {one} are no more alike than two of different "
                         f"{one}s."]
    if open_:
        contract["unconverged"] = len(open_)
        notes = [*notes, f"The fit did not settle for {said(open_)}: read {'it' if len(open_) == 1 else 'them'} with care."]
    return [{"text": t, "kind": "caveat"} for t in notes]


def untested(by, tally) -> dict:
    """The fact of groups of samples set side by side with no test between them: the column, how many samples each
    group holds, and whether a test across them could run (`ACROSS_MIN` a group). The headline says it, and the
    assistant is told it as it stands."""
    tally = {str(g): int(n) for g, n in (tally or {}).items()}
    return {"by": by, "groups": tally, "testable": len(tally) >= 2 and min(tally.values()) >= ACROSS_MIN}


def fold_change(rows, params, *, pooled=False, sample_word="image", column=None, tally=None) -> dict:
    """Fold change: the largest ratio of shares among cell types common enough to read (KIND_FLOOR's share in both
    the sample and the reference, when shares are known), which way and by how much, with the two shares; the
    next two; the cell types absent from the reference (no ratio); and that it is one against another, no test.
    `rows`: `[{sample, feature, ratio, share, reference}]` (shares as fractions, the reference's None when not
    known)."""
    params = params or {}
    refs = [str(v) for v in params.get("fromGroup") or ()]
    words = fold_words(params.get("imageId"), {str(r["sample"]) for r in rows}, refs) if pooled else {}
    said = [words.get(v, v) for v in refs]
    reference = (", ".join(said[:2]) + (f" and {len(refs) - 2} more" if len(refs) > 2 else "")) if refs else \
        "the reference"
    normalize = bool(params.get("normalize", True))
    what = "the share" if normalize else "the count"
    samples = sorted({str(r["sample"]) for r in rows})
    finite = [r for r in rows if _finite(r.get("ratio")) is not None and r["ratio"] > 0]
    absent = sorted({str(r["feature"]) for r in rows if r.get("ratio") is not None and r["ratio"] == math.inf})
    floor = KIND_FLOOR["share"] / 100.0
    common = [r for r in finite if (_finite(r.get("share")) or 0.0) >= floor
              and (_finite(r.get("reference")) or 0.0) >= floor] if normalize else finite
    ranked = sorted(common or finite, key=lambda r: -abs(math.log2(r["ratio"])))
    contract = {"effect": "share ratio" if normalize else "count ratio", "p_read": False, "describes": True,
                "tested": False, "reference": refs, "samples": samples, "absent_in_reference": absent}
    notes = [f"The cells of each {params.get('imageId')} value's {sample_word}s are pooled." if pooled else None,
             "A ratio of one against another: no test and no p-value; Compare groups tests the shares across "
             "samples."]
    notes = [{"text": t, "kind": "caveat"} for t in notes if t]
    if not ranked:
        return {"headline": {"strong": f"No ratio against {reference} could be taken",
                             "rest": "." + (f" Absent from the reference: {_and(absent[:4])}." if absent else "")},
                "contract": contract, "notes": notes}
    lead = ranked[0]
    many = len(samples) > 1
    name = feature_name(lead["feature"], column)
    strong = f"{_capital(name)}: {times(math.log2(lead['ratio']))} {what} in {words.get(str(lead['sample']), lead['sample'])} vs {reference}"
    extra = []
    share, ref_share = _finite(lead.get("share")), _finite(lead.get("reference"))
    if normalize and share is not None and ref_share is not None:
        extra.append(f"{_share(share)} vs {_share(ref_share)}")
    rest = f" ({'; '.join(extra)})" if extra else ""
    # The next two cell types, each named once (its largest ratio), never the lead again in another sample.
    named, nxt = {str(lead["feature"])}, []
    for r in ranked[1:]:
        if str(r["feature"]) not in named and len(nxt) < 2:
            named.add(str(r["feature"]))
            nxt.append(r)
    bits = [f"{feature_name(r['feature'], column)}{' in ' + words.get(str(r['sample']), str(r['sample'])) if many else ''} "
            f"{times(math.log2(r['ratio']))}" for r in nxt]
    if bits:
        rest += "; then " + ", ".join(bits)
    rest += "."
    # In the sentence itself: a ratio between two groups reads as a finding unless it says no test was made.
    rest += f" Not tested: {'the cells of each group are pooled' if pooled else f'one {sample_word} against another'}."
    if pooled and tally:
        contract["not_tested"] = untested(params.get("imageId"), tally)
    if absent:
        rest += (f" Absent from the reference, so no ratio: {_and(absent[:4])}"
                 + (f" and {len(absent) - 4} more" if len(absent) > 4 else "") + ".")
    contract.update(lead=str(lead["feature"]), lead_sample=str(lead["sample"]), lead_ratio=lead["ratio"])
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract, "notes": notes}


def _and(items) -> str:
    items = [str(i) for i in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def markers(tops, scores, n_groups, column, *, measure="AUROC", hand=False, weak=(), shared=None,
            word="marker", method=None, across=None, sample_word="image") -> dict:
    """Find markers: each group's top markers by AUROC (logFC shown, never
    ranked on; COMPUTATIONAL-R4-08). Cells are the observations: it describes.

    One statistic named everywhere (INTERPRETATION-R5-08, UX-R5-18): the list is ranked by `measure`, the
    `method` only made the scores. A feature leading more than 3 groups is said first (BIOLOGIST-R5-06), and
    groups no feature sets apart (best AUROC under 0.6) are named (BEGINNER-R5-13).

    `across`: the test across patients (`results._markers_across`), each group against the rest inside every one:
    which groups have no marker that holds in it, and which too few patients hold to say."""
    shown = []
    for group, features in list(tops.items())[:4]:
        if features:
            f = features[0]
            v = scores.get((group, f))
            shown.append(f"{feature_name(group, column)}: {f}" + (f" ({v:.2f})" if v is not None else ""))
    lead = "; ".join(shown)
    more = f"; and {n_groups - 4} more" if n_groups > 4 and shown else ""
    # What AUROC is, which statistic ranks and that nothing is tested: notes under the headline.
    notes = []
    if measure == "AUROC":
        notes.append("AUROC is the chance a cell of the group is higher than a cell of the rest (0.5 = no "
                     "difference).")
    if method and measure == "AUROC":
        notes.append(f"Ranked by {measure}; the {method} only made the scores.")
    if across and across.get("n_tested") and not hand:
        one, many = _replicate_word(across.get("unit"), sample_word)
        notes.append(f"The ranking counts cells, so with many cells nearly every {word} passes a test: read the AUROC. "
                     f"Adjusted p in the table counts {many}: is the {word} higher in the group than in the rest, "
                     f"inside each {one}?")
    elif not hand:
        notes.append("They describe the groups; they do not test them.")
    if _name_base(column) in ("leiden", "kmeans", "cluster"):
        notes.append(f"The clusters were made from these same {word}s, so each one always has some that stand out. "
                     "That names a cluster; it does not show the cluster is real.")
    groups_word = (((column_word(column) if n_groups == 1 else column_title(column))) if column and _name_base(column)
                   else plural(n_groups, "group"))
    warn = []
    if shared:
        warn.append(f"{shared['feature']} leads {len(shared['groups'])} groups: a technical {word} or one "
                    "population split; see Clustering.")
    if weak:
        noun = "clusters" if len(weak) > 1 else "cluster"
        warn.append(f"No {word} sets {noun} {_and(weak)} apart (best AUROC under 0.6): "
                    + ("they may not be distinct cell types." if len(weak) > 1 else "it may not be a distinct cell type."))
    warn += _markers_unsure(across, weak, column, word, sample_word) if across and not hand else []
    strong = f"Top markers of {n_groups} {groups_word} by {measure}"
    # The warnings come right after the list they qualify.
    rest = (f": {lead}{more}." if lead else ".") + "".join(" " + w for w in warn)
    return {"headline": {"strong": strong, "rest": rest},
            "contract": {"effect": measure.lower(), "ranked_by": measure.lower(),
                         "p_read": bool(across and across.get("n_tested")), "describes": not across,
                         "drawn_by_hand": bool(hand), **({"across": across, "test": "signed-rank"} if across else {}),
                         **({"shared_leader": shared["feature"]} if shared else {}),
                         **({"weak_groups": list(weak)} if weak else {})},
            "notes": [{"text": t, "kind": "caveat"} for t in notes]}


def _markers_unsure(across, weak, column, word, sample_word) -> list:
    """The groups whose markers do not rest on the patients: held by too few of them to be compared across, or with
    no marker that passes the test across them. The first few by name; a group no marker sets apart is said already."""
    one, many = _replicate_word(across.get("unit"), sample_word)
    n, scored = across.get("n") or 0, across.get("scored") or {}

    def named(groups):
        more = len(groups) - 3
        return _and([feature_name(g, column) for g in groups[:3]] + ([f"{more} more"] if more > 0 else []))

    out = []
    few = [g for g, k in scored.items() if k < ACROSS_MIN]
    if few:
        most = max(scored[g] for g in few)
        held = "no " + one if not most else f"{'only ' if len(few) == 1 else 'at most '}{most} of {n} {many}"
        out.append(f"{_capital(named(few))} {plural(len(few), 'has', 'have')} enough cells in {held}: too few to say "
                   f"{plural(len(few), 'its', 'their')} markers hold across {many}.")
    none = [g for g, k in (across.get("holds") or {}).items() if not k and g not in few and g not in set(weak)]
    if none and across.get("can_reach_alpha"):
        out.append(f"{_capital(named(none))} {plural(len(none), 'has', 'have')} no {word} that holds across the {many}.")
    return out


#: The adjusted p below which SCIMAP Pro marks a feature as patterned in one image (`pl.spatiallyVariableFeatures`'s
#: `pVal=0.05`, its "passed the threshold" red; `sp.spatiallyVariableFeatures` logs how many pass `pval_adj < 0.05`).
SVG_PATTERNED_P = 0.05


def svg(tops, values, word, params, n_rows, *, features="genes", n_images=1, patterned=None) -> dict:
    """Spatially variable genes: the strongest patterns by the statistic
    itself; the most patterned control probe is a floor, not a null
    (INTERPRETATION-11, COMPUTATIONAL-10, R4-11). p is not read: cells are
    the observations. `tops` in order, `values` each one's median over the `n_images` images."""
    params = params or {}
    lead = ", ".join(f"{f} ({values[f]:.2g})" if values.get(f) is not None else f for f in tops[:5])
    if lead and n_images > 1:
        lead += f" (medians over {n_images} images)"
    floors = [_finite(v) for v in (params.get("controlFloor") if params.get("controlFloor") is not None else [])]
    floors = [v for v in floors if v is not None]
    above = params.get("nAboveControls")
    above = [int(v) for v in above] if above is not None and len(above) else []
    n_controls = int(params.get("nControls") or 0)
    contract = {"effect": word, "ranked_by": word, "p_read": False, "describes": True,
                "n_controls": n_controls, "control_floor": floors, "n_above_controls": above}
    if floors:
        images = len(floors)
        # A sum over images counted a gene once per image: "3,965 of 980 genes".
        where = "" if images == 1 else f" (the median of {images} samples)"
        floor = max(floors) if word != "Geary's C" else min(floors)
        typical = int(_median(above)) if above else 0
        rest = (f". {typical:,} of {n_rows:,} {features} are more patterned than the most patterned control probe "
                f"({word} {floor:.2g}){where}; that floor is background, not a test.")
    else:
        rest = f". No control probes: ranked by {word} alone, with no cut-off between patterned and not."
    # BIOLOGIST-14 (WP32): a gene that marks a cell type is patterned wherever that type clusters.
    within = params.get("groupBy")
    if within:
        rest += f" Within each {within}: each type's mean was taken out first."
        contract["within"] = str(within)
    else:
        rest += (" Genes that mark a cell type are patterned wherever that type clusters." if features == "genes" else
                 f" A {features[:-1] if features.endswith('s') else features} specific to a cell type is patterned "
                 "wherever that type clusters.")
    strong = f"Strongest spatial pattern: {lead}" if lead else f"Ranked by {word}"
    if patterned == 0 and tops and values.get(tops[0]) is not None:
        # Moran's I of 0.004 was headlined "Strongest spatial pattern". A random layout scores I ~ 0 (Geary's C ~ 1;
        # pl.spatiallyVariableFeatures' STATISTICS), and SCIMAP Pro calls a feature patterned only below an adjusted
        # p of 0.05 in its image. With cells as the observations that p is generous, so none passing in any image
        # means no clear pattern: the top is named as the most patterned, not as a pattern.
        one = features[:-1] if features.endswith("s") else features
        median = ", the median over images" if n_images > 1 else ""
        strong = f"No {one} shows a clear spatial pattern"
        rest = (f" (most patterned: {tops[0]}, {word} {values[tops[0]]:.2g}{median}; none passes an adjusted p below "
                f"{SVG_PATTERNED_P:g} in any image)" + rest)
        contract["patterned"] = 0
    elif patterned is not None:
        contract["patterned"] = int(patterned)
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract}


#: Moran's I a gene loses within the cell types before the headline says its cell type drew its pattern: half of it.
SVG_FOLLOWS = 0.5


def svg_cohort(frame, word, params, across, *, features="genes", n_images=1, unit="image", n_units=1, beside=None,
               sample_word="image") -> dict:
    """Spatially variable genes over a cohort: the strongest patterns by the statistic itself, and how many genes are
    past the control probes in every patient's tissue, by the test across them. A p is never read from the cells.
    `frame`: one row per gene (value, n, passes, pastControls, pval_adj); `beside`: the same with the cell types left
    in, for a run within them."""
    params = params or {}
    geary = word == "Geary's C"
    one = features[:-1] if features.endswith("s") else features
    tops = [str(f) for f in frame.index[:3]]
    said = ", ".join(f"{f} ({frame['value'][f]:.2g})" for f in tops)
    n_controls = int(params.get("nControls") or 0)
    total = len(frame)
    within = params.get("groupBy")
    contract = {"effect": word, "ranked_by": word, "p_read": bool(across and across.get("n_tested")),
                "test": "signed-rank" if across else None, "across": across, "describes": not across,
                "n_controls": n_controls, "n_features": total,
                "control_floor": [v for v in (_finite(v) for v in _listed(params.get("controlFloor"))) if v is not None]}
    if within:
        contract["within"] = str(within)
    units = f"{n_units} {plural(n_units, unit)}"
    than = "every control probe" if n_controls else "chance"
    median = f" (the median of {units})" if n_units > 1 else ""
    where = " within each cell type" if within else ""
    if across and across.get("hits"):
        strong = f"Strongest patterns{where}: {said}"
        rest = (f"{median}. {across['hits']:,} of {total:,} {features} are more patterned than {than} across "
                f"{units} (adjusted p < {ALPHA:g}).")
    elif across and across.get("can_reach_alpha"):
        strong = f"No {one} is more patterned than {than}{where}"
        rest = f" across {units} (adjusted p < {ALPHA:g}). The highest: {said}."
    else:
        strong = f"Strongest patterns{where}: {said}" if tops else f"Ranked by {word}"
        rest = f"{median}."
        if n_controls and "pastControls" in frame:
            held = int((frame["pastControls"] >= frame["n"]).sum())
            rest += (f" {held:,} of {total:,} {features} are more patterned than every control probe"
                     + (f" in all {units}." if n_units > 1 else "."))
        if across and across.get("min_p") is not None:
            rest += f" With {units} the smallest possible p is {across['min_p']:.3g}, so none can pass."
        elif n_units < ACROSS_MIN and n_units > 1:
            rest += f" Not tested: {units}, and a test across them needs {ACROSS_MIN}."
    notes = []
    if not n_controls:
        notes.append(f"This data has no control probes: a {one} is held against random placement alone, which nearly "
                     "every one beats.")
    if beside is not None:
        lost = _svg_followers(frame, beside, geary)
        contract["followers"] = lost
        if lost:
            shown = [f"{f} ({beside['value'][f]:.2g} to {frame['value'][f]:.2g})" for f in lost[:3]]
            notes.append(f"{_and(shown)} {plural(len(shown), 'loses', 'lose')} most of the pattern within the cell "
                         f"types: {plural(len(shown), 'it', 'they')} mostly {plural(len(shown), 'draws', 'draw')} where "
                         f"a cell type sits.")
        notes.append("What is left can also be spill: transcripts of one crowded type counted in the cells beside it.")
    else:
        notes.append(f"A {one} made by one cell type is patterned wherever that type gathers. Within each cell type "
                     "shows what is left without it.")
    notes.append(f"{word} runs from {'1 (random) down to 0' if geary else '0 (random) to 1'}"
                 f" (a perfect pattern). It moves with the neighbors chosen: compare runs made the same way.")
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract,
            "notes": [{"text": t, "kind": "caveat"} for t in notes]}


def _listed(values) -> list:
    return [] if values is None else list(values)


def _svg_followers(frame, beside, geary, n=10) -> list:
    """Of the `n` genes most patterned with every cell as it is, and past the controls there, those that lose more
    than `SVG_FOLLOWS` of the pattern once each cell type's mean is out, the largest loss first."""
    beside = beside["value"][beside["passes"].astype(bool)]
    order = beside.sort_values(ascending=geary).index[:n]
    pattern = (lambda v: 1.0 - v) if geary else (lambda v: v)
    lost = [(pattern(beside[f]) - pattern(frame["value"][f]), str(f)) for f in order
            if f in frame.index and pattern(beside[f]) > 0
            and pattern(frame["value"][f]) < (1.0 - SVG_FOLLOWS) * pattern(beside[f])]
    return [f for _, f in sorted(lost, reverse=True)]


def cells_of(name) -> str:
    """The cells of a kind: "cluster 2 cells", "T cells" (a "T cell" label), "B cells" as it is."""
    name = str(name)
    low = name.lower()
    if low.endswith("cells"):
        return name
    if low.endswith(" cell") or low == "cell":
        return name + "s"
    return f"{name} cells"


def _pair_name(a, b):
    return f"{a} next to {b}"


def interaction(pairs, *, n_images, symmetric, hand=False, across=None, kinds=None, floor=None,
                column=None, pieces=False, model=LABEL_SHUFFLE) -> dict:
    """Cell-cell interaction: the most enriched and most avoided pairs by
    observed over expected, pairs under the count floor left unread, the
    null said plainly, and with several images the per-image agreement
    (COMPUTATIONAL-01/02, R4-03/04/05/06, BIOLOGIST-07, D8).

    `pairs`: dicts with `from`, `to`, `log_ratio` (median over images of
    log2((o+1)/(e+1))), `observed`, `expected` (medians), `n_images`, `above`
    (images with log_ratio > 0), `absent` (images where none was seen) and
    `floored` (fewer than 3 expected).

    `kinds`: `{kind: {"cells": total, "large": bool}}`. The headline names
    pairs only between large kinds, with both counts, and says when the most
    extreme pair involves a smaller one (INTERPRETATION-R5-01). A pair never
    seen where chance expected some is named as such (COMPUTATIONAL-R5-01).
    """
    floor = {**KIND_FLOOR, **(floor or {})}
    kinds = kinds or {}
    readable = [p for p in pairs if not p["floored"] and p["log_ratio"] is not None]
    floored = len(pairs) - len([p for p in pairs if not p["floored"]])

    def large(p):
        return all((kinds.get(k) or {}).get("large", True) for k in (p["from"], p["to"]))

    pool = [p for p in readable if large(p)]
    # Many small images: no type fills one, and the test across them still reads the pair.
    few = not pool
    pool = pool or [p for p in readable if _finite(p.get("p")) is not None]
    passed = {id(p) for p in _across_hits(readable, across)}

    def lead_of(sign):
        """The strongest pair one side of chance: one the test across images finds before one it does not, and two
        different types before a type with itself."""
        side = [p for p in pool if p["log_ratio"] * sign > 0]
        return max(side, default=None, key=lambda p: (id(p) in passed, two_types(p["from"], p["to"]),
                                                      p["log_ratio"] * sign))

    up, down = lead_of(1), lead_of(-1)
    small = sorted({k for p in readable if not large(p) for k in (p["from"], p["to"])
                    if not (kinds.get(k) or {}).get("large", True)})
    contract = {"effect": "log2 observed/expected", "p_read": False, "describes": True, "count_floor": COUNT_FLOOR,
                "floored": floored, "n_pairs": len(pairs), "symmetric": bool(symmetric), "n_images": n_images,
                "kind_floor": {**floor, "below": small},
                "never_seen": [[p["from"], p["to"]] for p in readable if _never(p)],
                "across_images": ({"n": across["n"], "unit": across["unit"], "min_p": across["min_p"],
                                   "can_reach_alpha": across["can_reach_alpha"], "tested": bool(across.get("n_tested")),
                                   "test": across.get("test")} if across else
                                  {"n": n_images, "min_p": 2.0 / 2 ** n_images if n_images else None,
                                   "can_reach_alpha": bool(n_images and 2.0 / 2 ** n_images <= ALPHA),
                                   "tested": False}),
                "null": INTERACTION_NULL, "chance_model": model, "drawn_by_hand": bool(hand)}
    if across and across.get("n_tested"):
        # p is read only across replicates, never over pairs within an image.
        contract["p_read"] = bool(across.get("can_reach_alpha"))
        contract["describes"] = not contract["p_read"]

    def kind(k):
        cells = (kinds.get(k) or {}).get("cells")
        said = feature_name(k, column)
        return f"{said} ({count(int(cells), 'cell')})" if isinstance(cells, (int, float)) else said

    def name(p):
        if p["from"] == p["to"]:
            # "cluster 2 cells next to each other (1,306 cells)", never "cluster 2 next to cluster 2".
            cells = (kinds.get(p["from"]) or {}).get("cells")
            size = f" ({count(int(cells), 'cell')})" if isinstance(cells, (int, float)) else ""
            return f"{cells_of(feature_name(p['from'], column))} next to each other{size}"
        return f"{kind(p['from'])} next to {kind(p['to'])}"

    def avoided(p):
        """'A and B are never neighbors in 6 of 6 images; about 2,500 expected'."""
        pair = (f"{kind(p['from'])} cells are never neighbors of each other" if p["from"] == p["to"]
                else f"{kind(p['from'])} and {kind(p['to'])} are never neighbors")
        n = int(p.get("n_images") or 1)
        where = f" in {p.get('absent', n)} of {n} {'pieces of tissue' if pieces else 'images'}" if n_images > 1 else ""
        return f"{pair}{where}; about {_about(p.get('expected'))} expected"

    if up is None and down is None:
        strong = ("No pair stands out from chance" if not small else
                  f"No pair of kinds with at least {int(floor['cells'])} cells stands out from chance")
        rest = ""
    elif up is not None:
        strong = f"{_capital(name(up))}: {times(up['log_ratio'])} chance"
        if down is None:
            rest = ""
        elif _never(down):
            rest = f"; least: {avoided(down)}"
        else:
            rest = f"; least: {name(down)}, {times(down['log_ratio'])}"
    else:
        strong = _capital(avoided(down)) if _never(down) else f"Least: {name(down)}, {times(down['log_ratio'])} chance"
        rest = ""
    lead = up or down
    if up is not None:
        contract["lead"] = [up["from"], up["to"]]
    if lead is not None and n_images > 1 and not (lead is down and _never(down)):
        # How many images agree, said with the lead: "1.2x chance, above it in 3 of 4 images".
        agree = lead["above"] if lead is up else lead["n_images"] - lead["above"]
        k = int(lead["n_images"])
        rest = (f", {'above' if lead is up else 'below'} it in {agree} of {k} "
                + (f"{plural(k, 'piece')} of tissue" if pieces else plural(k, "image"))
                + (" with both" if k < n_images else "") + rest)
    rest += "."
    # The headline says the effect, and the test only when it found pairs (computed); why the test cannot
    # say more, what is left unread and what chance means go to the fold under it, as notes.
    notes = []
    across_said = _across_line(readable, across, n_images, column, model=model).strip()
    if _across_hits(readable, across):
        # What was measured, and why it is not a finding under this chance model (shuffled labels: what makes it
        # without any relation between the two types): the pairs that pass are in the notes, never the finding.
        rest += " " + chance_said(model)
        notes.append(across_said)
    elif lead is not None and contract["p_read"]:
        # No pair passes the test across them: still what was seen, and still no finding either way under this model.
        rest += " " + chance_said(model)
        notes.append(across_said)
    elif across_said:
        notes.append(across_said)
    extreme = max(readable, key=lambda p: abs(p["log_ratio"]), default=None)
    if few and pool:
        notes.append(_few_cells(floor))
    elif extreme is not None and not large(extreme):
        notes.append(f"The most extreme pairs involve kinds under {int(floor['cells'])} cells; see the matrix.")
    if floored:
        notes.append(f"{floored} of {len(pairs)} pairs rest on fewer than {COUNT_FLOOR:.0f} expected "
                     "neighbors and are not read.")
    notes.append(INTERACTION_NULL)
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract,
            "notes": [{"text": t, "kind": "caveat"} for t in notes]}


def _few_cells(floor) -> str:
    """Said where the line names small types because no pair is of two large ones."""
    return (f"No pair of cell types with at least {int(floor['cells'])} cells in a typical image: "
            "read what holds across images, not one image.")


def _never(p) -> bool:
    """A pair chance expected but nobody saw: none observed in a typical image."""
    o = _finite(p.get("observed"))
    return o is not None and o == 0 and bool(p.get("absent"))


def _about(value) -> str:
    """A count to two significant figures: 2477.7 -> "2,500", 48.3 -> "48"."""
    v = _finite(value)
    if v is None:
        return "some"
    if v < 10:
        return f"{v:.0f}"
    digits = int(math.floor(math.log10(v))) - 1
    return f"{round(v, -digits):,.0f}"


#: Images (or replicates) the cross-image interaction test needs: under it the step runs no test (tools reads it).
ACROSS_MIN = 3


def _across_hits(readable, across) -> list:
    """The pairs the cross-image test puts below ALPHA (adjusted), largest effect first; none when the test
    did not run or cannot reach ALPHA."""
    if not across or not across.get("n_tested") or not across.get("can_reach_alpha"):
        return []
    return sorted((p for p in readable if p.get("p_adjusted") is not None and p["p_adjusted"] < ALPHA),
                  key=lambda p: -abs(p["log_ratio"]))


def _across_line(readable, across, n_images=0, column=None, named=True, model=LABEL_SHUFFLE) -> str:
    """The cross-image test in words, p read only as a gate: the pairs that
    differ from chance across the replicates, or why the test cannot say.
    Under ACROSS_MIN images the step makes no test, and says so. `named` false: how many of the tested pairs, for a
    line that has named its pairs already."""
    if not across:
        n = int(n_images or 0)
        if 1 < n < ACROSS_MIN:
            return f" With {n} {plural(n, 'image')} there are too few to test across them: this describes the images."
        return ""
    n, unit = int(across.get("n") or 0), str(across.get("unit") or "image")
    units = f"{n} {plural(n, unit)}"
    if not across.get("n_tested"):
        # The test ran on too few replicates to give any pair a p (COMPUTATIONAL-R5-03).
        return f" With {units} there are too few to test across them: this describes the images."
    if not across.get("can_reach_alpha"):
        floor = across.get("min_p")
        return (f" Across {units} the test cannot reach p < {ALPHA:g}"
                + (f" (smallest possible p {floor:.3g})" if floor is not None else "")
                + ": this describes the images, and does not show the pairs are like chance.")
    # What was seen, counted without the p: inside images that p is below 0.05 for nearly every pair of real tissue,
    # related or not, so "k pairs differ from chance at an adjusted p below 0.05" read as k findings.
    return " " + pairs_seen(readable, units, model, near=not named)


def pairs_seen(readable, units, model=LABEL_SHUFFLE, near=False) -> str:
    """"Across 12 images, 9 of 28 pairs are neighbors more often than with shuffled labels and 19 less often."; of
    distances, "closer" and "farther"."""
    tested = [p for p in readable if p.get("p_adjusted") is not None and p.get("log_ratio") is not None]
    up, down = sum(1 for p in tested if p["log_ratio"] > 0), sum(1 for p in tested if p["log_ratio"] < 0)
    than = "with shuffled labels" if str(model or LABEL_SHUFFLE) == LABEL_SHUFFLE else "under the chance model"
    first, second = (down, up) if near else (up, down)
    return (f"Across {units}, {first:,} of {len(tested):,} pairs are {'closer' if near else 'neighbors more often'} than "
            f"{than} and {second:,} {'farther' if near else 'less often'}.")


#: The fewest cells of the target kind an image needs for a distance pair to be read there: SCIMAP Pro's
#: `pl.spatialDistance(minCells=)` default, which the views pass (`views.DISTANCE_MIN_CELLS`). Three cells in one
#: corner of a slide put every other cell ~10,000 px from them: the distance says how sparse that kind is.
DISTANCE_MIN_CELLS = 20


def sparse_targets_note(left_out, min_cells, n_images=1) -> str | None:
    """The note under a distance headline when pairs lost an image to too few cells of the target kind."""
    n = int(left_out or 0)
    if not n:
        return None
    if (n_images or 1) > 2:
        # "1,600 pairs left out" of 1,600 read as no result: each is still read in its other images.
        return (f"{n:,} {plural(n, 'pair')} {plural(n, 'leaves', 'leave')} out the images with under "
                f"{int(min_cells)} cells of the target type.")
    return f"{n} {plural(n, 'pair')} left out: under {int(min_cells)} cells of the target type in an image."


def _distance_words(value) -> str:
    """A distance to three significant figures, written out: "32.1", "8,780" (never "8.78e+03")."""
    v = float(value)
    if abs(v) < 1000:
        return f"{v:,.3g}"
    return f"{round(v, 2 - int(math.floor(math.log10(abs(v))))):,.0f}"


def distance(pairs, *, unit, null, hand=False, kinds=None, floor=None, column=None, left_out=0,
             min_cells=DISTANCE_MIN_CELLS, across=None, n_images=1, model=LABEL_SHUFFLE) -> dict:
    """Spatial distance. With the label-shuffle null: each pair against the
    distance expected by chance (BEGINNER-09, COMPUTATIONAL-14). Without it:
    the closest and farthest medians, and that rare types look far partly
    because there are few of them.

    `kinds` (`{kind: {cells, large}}`, `results._kind_sizes`): the headline
    names pairs only between kinds above the size floor, with their counts,
    and says when the most extreme pair involves a smaller kind
    (INTERPRETATION-R5-01, as Cell-cell interaction since WP25). What chance
    is and what is left unread are notes under it.

    `pairs` come with an image already left out of a pair's value where it
    holds fewer than `min_cells` cells of the target kind (`results.distance`):
    a nearest distance to three cells says how sparse they are. `left_out`
    counts the pairs that lost an image, said in one note.

    Against chance the line names two different types (nearly every type is
    closest to its own), says how many images agree, and with `across`
    (`results._across_images`) how many pairs the test across them finds."""
    sparse = sparse_targets_note(left_out, min_cells, n_images)
    floor = {**KIND_FLOOR, **(floor or {})}
    kinds = kinds or {}

    def large(p):
        return all((kinds.get(k) or {}).get("large", True) for k in (p["from"], p["to"]))

    def kind(k):
        cells = (kinds.get(k) or {}).get("cells")
        name = feature_name(k, column)
        return f"{name} ({count(int(cells), 'cell')})" if isinstance(cells, (int, float)) else name

    contract = {"effect": "log2 observed/expected distance" if null else "distance", "unit": unit,
                "null": DISTANCE_NULL if null else None, "chance_model": model if null else None, "p_read": False,
                "describes": True, "drawn_by_hand": bool(hand)}
    if null:
        contract["across_images"] = (
            {"n": across["n"], "unit": across["unit"], "min_p": across["min_p"],
             "can_reach_alpha": across["can_reach_alpha"], "tested": bool(across.get("n_tested")),
             "test": across.get("test")} if across else
            {"n": n_images, "min_p": 2.0 / 2 ** n_images if n_images else None,
             "can_reach_alpha": bool(n_images and 2.0 / 2 ** n_images <= ALPHA), "tested": False})
        if across and across.get("n_tested"):
            contract["p_read"] = bool(across.get("can_reach_alpha"))
            contract["describes"] = not contract["p_read"]
    key = "log_ratio" if null else "distance"
    measured = [p for p in pairs if p.get(key) is not None]
    small = sorted({k for p in measured if not large(p) for k in (p["from"], p["to"])
                    if not (kinds.get(k) or {}).get("large", True)})
    contract["kind_floor"] = {**floor, "below": small}
    contract["min_cells"] = int(min_cells)

    def out(strong, rest, notes):
        notes = list(notes)
        if sparse:
            # After the kinds left out of the line, before the unit and what chance is.
            first = 1 if notes and "under" in notes[0] and "cells" in notes[0] else 0
            notes.insert(first, sparse)
        return {"headline": {"strong": strong, "rest": rest}, "contract": contract,
                "notes": [{"text": t, "kind": "caveat"} for t in notes]}

    if not measured:
        return out("No pair measured", ".", [])
    under = f"The most extreme pairs involve kinds under {int(floor['cells'])} cells; see the matrix."
    if null:
        pool = [p for p in measured if large(p)]
        few = not pool
        pool = pool or [p for p in measured if _finite(p.get("p")) is not None]
        if few and pool:
            under = _few_cells(floor)
        if not pool:
            return out(f"No pair of kinds with at least {int(floor['cells'])} cells to read", ".",
                       [under, DISTANCE_NULL])
        two = [p for p in pool if str(p["from"]) != str(p["to"])]
        named = [p for p in two if not {str(p["from"]).lower(), str(p["to"]).lower()} & NOT_A_TYPE]
        # Two different types when any two are closer than chance; else a type's own cells, which nearly always are.
        # The pairs the test across images finds lead, where it finds any.
        proven = {(p["from"], p["to"]) for p in _across_hits(measured, across)}
        held = [[p for p in some if (p["from"], p["to"]) in proven] for some in (named, two)]
        near = min(next((some for some in (*held, named, two) if any(p["log_ratio"] < 0 for p in some)), pool),
                   key=lambda p: p["log_ratio"])
        far = max(next((some for some in held if any(p["log_ratio"] > 0 for p in some)), named or two or pool),
                  key=lambda p: p["log_ratio"])

        def agree(p):
            k = int(p.get("n_images") or 1)
            if n_images < 2 or k < 2 or "below" not in p:
                return ""
            up = p["log_ratio"] > 0
            return f", {'farther' if up else 'closer'} in {p['above' if up else 'below']} of {k} images"

        def nearest(p):
            # A kind to its own kind is to the nearest *other* cell of it.
            to = feature_name(p["to"], column)
            return f"the nearest other {to}{'' if to.lower().endswith(('cell', 'cells')) else ' cell'}" if str(p["from"]) == str(p["to"]) else f"the nearest {to}"

        strong = (f"{_capital(kind(near['from']))} to {nearest(near)}: "
                  f"{times(near['log_ratio'])} the distance expected by chance")
        across_said = _across_line(measured, across, n_images, column, named=False, model=model).strip()
        hits = bool(_across_hits(measured, across))
        if far["log_ratio"] < math.log2(1.1):
            # "farthest against chance: ..., 1x" read as a finding where every pair is within 1.1x of chance (the
            # line "In your result" draws too: reading.CLEAR).
            rest = f"{agree(near)}; no pair sits clearly farther apart than chance."
        else:
            rest = (f"{agree(near)}; farthest against chance: {kind(far['from'])} to {nearest(far)}, "
                    f"{times(far['log_ratio'])}{agree(far)}.")
        shuffled = hits    # under any chance model: the pairs that pass are a note, never the finding
        if shuffled:
            rest += " " + chance_said(model)
        elif (across or {}).get("n_tested") and across.get("can_reach_alpha"):
            rest += " " + chance_said(model)    # no pair passes: still what was seen, as in Cell-cell interaction
        extreme = max(measured, key=lambda p: abs(p["log_ratio"]))
        return out(strong, rest, ([under] if few or not large(extreme) else [])
                   + ([across_said] if across_said and (shuffled or not hits) else []) + [DISTANCE_NULL])
    rated = [p for p in measured if p["from"] != p["to"]] or measured
    pool = [p for p in rated if large(p)]
    small_out = bool(pool) and bool(small)
    pool = pool or rated
    near = min(pool, key=lambda p: p["distance"])
    far = max(pool, key=lambda p: p["distance"])
    strong = (f"Closest: {kind(near['from'])} to the nearest {feature_name(near['to'], column)}, "
              f"{_distance_words(near['distance'])} {unit}")
    rest = (f"; farthest: {kind(far['from'])} to {feature_name(far['to'], column)}, "
            f"{_distance_words(far['distance'])} {unit} (medians).")
    notes = [f"Kinds under {int(floor['cells'])} cells are left out of this line; see the matrix."] if small_out else []
    notes.append("No shuffled baseline: rare types look far partly because there are few of them. Add shuffles in "
                 "the step's settings to compare with chance.")
    return out(strong, rest, notes)


def _floored(row) -> bool:
    """Too few expected to read: on the expected count only, never the observed
    (COMPUTATIONAL-R5-01)."""
    e = _finite(row.get("expected"))
    return e is not None and e < COUNT_FLOOR


def region_enrichment(rows, roi, *, hand=False, too_small=None, min_cells=None, pooled=None,
                      split_hint=None, column=None, reference=None) -> dict:
    """Cell types by region: most over- and under-represented by observed
    over expected; p ranks pairs within an image, so it is not read
    (BIOLOGIST-04, QA-DATA-20). Pairs under the count floor are not read.
    `split_hint`: how to compare pooled named regions one by one (Cell composition: "Split by ROI_name").
    `reference`: the region the others are set against, when it is not the whole image."""
    against = f"what {reference} holds" if reference else "expected"
    readable = [r for r in rows if _finite(r.get("log2Ratio")) is not None and not _floored(r)]
    floored = sum(1 for r in rows if _floored(r))
    up = max((r for r in readable if r["log2Ratio"] > 0), key=lambda r: r["log2Ratio"], default=None)
    down = min((r for r in readable if r["log2Ratio"] < 0), key=lambda r: r["log2Ratio"], default=None)
    contract = {"effect": "log2 observed/expected", "p_read": False, "describes": True, "count_floor": COUNT_FLOOR,
                "floored": floored, "drawn_by_hand": bool(hand)}

    def name(r):
        image = f" ({r['image']})" if r.get("image") not in (None, "") else ""
        return f"{feature_name(r.get('feature'), column)} in {r.get('roi')}{image}"

    if up is None and down is None:
        strong, rest = f"No cell type stands out in {roi}", "."
    elif up is not None:
        strong = f"Most over-represented: {name(up)}, {times(up['log2Ratio'])} {against}"
        rest = f"; most under-represented: {name(down)}, {times(down['log2Ratio'])}." if down is not None else "."
    else:
        strong, rest = f"Most under-represented: {name(down)}, {times(down['log2Ratio'])} {against}", "."
    # Owner, 2026-12-05 (minimal text): the headline is the finding. Pairs not read and regions left out
    # for size are named under "In your result" (reading.py, from the contract), not here.
    small = [str(x) for x in (too_small if too_small is not None else [])]
    if small:
        # QA-DATA-20: a region dropped for size is named, never silently gone (reading.py says it).
        contract["too_small"] = small
    rest += " Each image on its own."
    if pooled:
        # BIOLOGIST-R5-12: a category holding several named regions is pooled; say so and how to split it.
        cat, names = next(iter(pooled.items()))
        hint = split_hint or "Set Compare by to ROI name"
        rest += f" {cat} pools {len(names)} named ROIs: {hint[0].lower() + hint[1:]} to see each."
        contract["pooled_names"] = {k: list(v) for k, v in pooled.items()}
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract}


#: What the values of a split are made from, by what one is called: a difference in that is the making, not a finding.
_MADE_FROM = {"ROI": "An ROI drawn around a cell type holds more of it because of the drawing.",
              "neighborhood": "Neighborhoods are found from the cell types around each cell, so they differ in them by "
                              "how they are made.",
              "aggregate": "Aggregates are found from chosen cell types, so they hold more of those by how they are "
                           "made."}


def regions_across(rows, across, *, noun="ROI", reference=None, measure="share", omit=(), sample_word="image",
                   too_small=None, column=None) -> dict:
    """Cell composition split by regions, tested across the images: which cell types each region holds more or less
    of than `reference` (None: the whole image), each patient counted once. `rows`: `[{region, type, log_ratio,
    higher, lower, n, p_adjusted}]`; `across`: `{n, unit, n_tested, hits, can_reach_alpha, min_p}`."""
    contract = {"effect": "log2 ratio", "p_read": bool(across.get("n_tested") and across.get("can_reach_alpha")),
                "test": "signed-rank", "across": across, "reference": reference, "measure": measure}
    unit = across.get("unit") or sample_word
    units = count(int(across["n"]), unit)
    tested = [r for r in rows if r.get("p_adjusted") is not None]
    hits = sorted((r for r in tested if r["p_adjusted"] < ALPHA),
                  key=lambda r: (str(r["type"]).lower() in NOT_A_TYPE, -abs(r["log_ratio"])))
    beside = reference or "the whole image"
    what = "the cells per mm²" if measure == "density" else "the share"
    several = len({r["region"] for r in rows}) > 1
    things = "comparison" if several else "cell type"

    def said(r):
        return (f"{feature_name(r['type'], column)}: {times(r['log_ratio'])} {what} in "
                f"{feature_name(r['region'])} vs {beside}")

    if not tested:
        headline = {"strong": f"Too few {unit}s hold enough cells to compare {_ROLE_MANY.get(noun, noun + 's')}",
                    "rest": "."}
    elif hits:
        lead = hits[0]
        agree = lead["higher"] if lead["log_ratio"] > 0 else lead["lower"]
        headline = {"strong": said(lead),
                    "rest": f", {'higher' if lead['log_ratio'] > 0 else 'lower'} in {agree} of "
                            f"{count(lead['n'], unit)}. {len(hits)} of {count(len(tested), things)} "
                            f"{plural(len(hits), 'differs', 'differ')} (adjusted p < {ALPHA:g})."}
        contract.update(lead=[lead["region"], lead["type"]], passing=len(hits))
    elif across.get("can_reach_alpha"):
        headline = {"strong": f"No cell type differs against {beside}",
                    "rest": f" across {units} (adjusted p < {ALPHA:g}); that does not show they are alike."}
        contract["passing"] = 0
    else:
        lead = max(tested, key=lambda r: abs(r["log_ratio"]))
        headline = {"strong": said(lead),
                    "rest": f", the largest difference. With {units} the smallest possible p is "
                            f"{across.get('min_p') or 1:.3g}, so none can pass."}
    notes = []
    if omit:
        named = ", ".join(feature_name(v, column) for v in omit)
        notes.append(f"{named} left out of the count.")
    if _MADE_FROM.get(noun):
        notes.append(_MADE_FROM[noun])
    if measure != "density":
        notes.append("Shares add to 100%: one type's share falls when another's rises. Per mm² does not.")
    if too_small:
        contract["too_small"] = [str(v) for v in too_small]
    return {"headline": headline, "contract": contract, "notes": [{"text": t, "kind": "caveat"} for t in notes]}


_ROLE_MANY = {"ROI": "ROIs", "neighborhood": "neighborhoods", "aggregate": "aggregates"}


def region_expression(rows, target, reference, params, *, hand=False) -> dict:
    """Expression between regions: the largest log fold change first, then
    what p may say (pseudobulk per replicate)."""
    params = params or {}
    ranked = sorted((r for r in rows if _finite(r.get("logFC")) is not None), key=lambda r: -abs(r["logFC"]))
    g = gate(params, hand=hand)
    # SCIMAP Pro's logFC is a difference of natural logs (log1p CPM of summed counts, or the mean of a log1p
    # intensity layer, WP31): read as a multiple with e, not 2.
    mean = str(params.get("aggregate") or "") == "mean"
    contract = {"effect": "difference of mean log intensity" if mean else "log fold change (natural log)",
                "reference": reference, "target": target, "paired": bool(params.get("paired")), **g}
    kinds = str(params.get("cellType") or "")
    contract["within"] = kinds or None
    if not ranked:
        return {"headline": {"strong": "No marker measured", "rest": "."}, "contract": contract}
    # Under the house minimum no test is read, whatever ran: two patients give a p, and it rests on nothing.
    n = _finite(params.get("nReplicates"))
    few = n is not None and n < ACROSS_MIN
    read = (not g["drawn_by_hand"] and g["note"] is None and not few
            and any(_finite(r.get("pval_adj")) is not None for r in ranked))
    contract.update(p_read=read, describes=not read)
    hits = [r for r in ranked if (_finite(r.get("pval_adj")) if _finite(r.get("pval_adj")) is not None else 1.0)
            < g["alpha"]] if read else []
    if read and not hits:
        # A difference that did not pass is not led with.
        contract["passing"] = 0
        return {"headline": {"strong": f"No marker differs between {target} and {reference}",
                             "rest": f" at an adjusted p below {g['alpha']:g}; that does not show they are alike."},
                "contract": contract}
    lead = (hits or ranked)[0]
    held = lead.get(kinds) if kinds else lead.get("cellType")
    within = f" in {held}" if held not in (None, "", "nan") else ""
    what = " mean intensity" if mean else ""
    strong = (f"{lead.get('feature')}{within}: {times(float(lead['logFC']) / math.log(2))}{what} in {target} "
              f"vs {reference}")
    rest = "."
    unit = _replicate_word(params.get("unitOfReplication"), "image")[0]
    if few and not g["drawn_by_hand"]:
        rest += f" Not tested: {count(int(n), unit)}, and a test across them needs {ACROSS_MIN}."
        contract["tested"] = False
    elif g["note"]:
        rest += " " + g["note"]
    elif read:
        of = "marker and cell type pairs" if kinds else "markers"
        rest += (f" {len(hits)} of {len(rows)} {of} {plural(len(hits), 'differs', 'differ')} (adjusted p < "
                 f"{g['alpha']:g})" + (f" across {count(int(n), unit)}" if n else "") + ".")
        contract["passing"] = len(hits)
    notes = []
    if mean and kinds and hits:
        # Imaging: a marker that goes the same way in many cell types follows what is beside them, not one of them.
        everywhere = {}
        for r in hits:
            everywhere.setdefault((str(r.get("feature")), r["logFC"] > 0), set()).add(str(r.get(kinds)))
        types = len({str(r.get(kinds)) for r in rows})
        # The most cell types first, then the largest difference.
        found = sorted((k for k, held in everywhere.items() if len(held) >= max(3, types / 3)),
                       key=lambda k: -len(everywhere[k]))
        contract["everywhere"] = [[m, "higher" if up else "lower", len(everywhere[(m, up)])] for m, up in found]
        led = (str(lead.get("feature")), lead["logFC"] > 0)
        if led in found:
            # The marker in the title is one of them: said beside it, not in the notes.
            rest += (f" It is {'higher' if led[1] else 'lower'} in {len(everywhere[led])} of {types} cell types: a "
                     "cell catches some of the signal of the cells beside it.")
        for way, up in (("higher", True), ("lower", False)):
            named = [m for m, u in found if u is up and (m, u) != led]
            if named:
                held = len(everywhere[(named[0], up)])
                also = f", and {', '.join(named[1:4])} in several" if len(named) > 1 else ""
                notes.append(f"{named[0]} is {way} in {held} of {types} cell types in {target}{also}: a cell catches "
                             "some of the signal of the cells beside it.")
    return {"headline": {"strong": strong, "rest": rest}, "contract": contract,
            **({"notes": [{"text": t, "kind": "caveat"} for t in notes]} if notes else {})}


def share_text(count, total) -> str:
    """A share as a percent, with the count when the percent would round to 0.0% (PR-5: "the smallest
    0.0%" hid a 24-cell cluster)."""
    cells = f"{count:,} {plural(count, 'cell')}"  # BIOLOGIST-R5-10: "1 cell", never "1 cells"
    if not total:
        return cells
    pct = 100.0 * count / total
    if count and pct < 0.05:
        return f"{cells} (<0.1%)"
    return f"{pct:.1f}%"


def labels(body, tool) -> dict:
    """Clusters, cell types, names, neighborhoods: how many, and how even."""
    noun = {"neighborhoods": "neighborhoods", "cluster": "clusters", "celltypes": "cell types"}.get(tool, "groups")
    groups = body.get("groups") or []
    bare = body.get("unnamed") or {}
    if tool == "celltypes" and bare.get("cells") and len(groups) > 1:
        # The cells with no type are not a type: "10 cell types, the largest 47%" was the Unknown ones.
        named = [g for g in groups if str(g["id"]) != str(body.get("unnamed_as", "Unknown"))]
        top = max(named, key=lambda g: g.get("count") or 0)
        n = body.get("n_cells") or 0
        return {"headline": {"strong": f"{len(named)} cell {'type' if len(named) == 1 else 'types'}",
                             "rest": f" across {n:,} cells. The largest is {top['id']}, {share_text(top['count'], n)}; "
                                     f"{share_text(bare['cells'], n)} have no type."},
                "contract": {"effect": None, "p_read": False, "describes": True}}
    if len(groups) == 1:
        more = " Raise the resolution to look for more." if tool == "cluster" else ""
        return {"headline": {"strong": f"One {noun[:-1]}", "rest": f" holds every cell ({body.get('n_cells', 0):,}).{more}"},
                "contract": {"effect": None, "p_read": False, "describes": True}}
    rest = f" across {body.get('n_cells', 0):,} cells."
    if groups and body.get("largest_pct") is not None:
        smallest = min(groups, key=lambda g: g.get("count") or 0)
        small = (share_text(smallest["count"], body.get("n_cells") or 0) if smallest.get("count") is not None
                 else f"{body['smallest_pct']:.1f}%")
        rest += f" The largest holds {body['largest_pct']:.1f}% of cells, the smallest {small}."
    return {"headline": {"strong": f"{len(groups)} {noun}", "rest": rest},
            "contract": {"effect": None, "p_read": False, "describes": True}}


#: QA-R5-08: when a clustering is likely over-split. More than this share of
#: clusters under SMALL_CLUSTER cells, or fewer markers or cells than these.
SMALL_CLUSTER, SMALL_SHARE, FEW_MARKERS, FEW_CELLS = 10, 0.05, 3, 200


def cluster_warnings(groups, n_cells, n_markers, noun="markers") -> list[str]:
    """The over-splitting warnings a clustering's headline carries (QA-R5-08)."""
    out = []
    small = [g for g in groups or () if (g.get("count") or 0) < SMALL_CLUSTER]
    if len(groups or ()) > 1 and len(small) / len(groups) > SMALL_SHARE:
        out.append(f"{len(small)} of {len(groups)} clusters hold under {SMALL_CLUSTER} cells: "
                   "likely over-split; try a lower resolution.")
    if n_markers is not None and n_markers < FEW_MARKERS:
        out.append(f"Clustered on {count(n_markers, noun[:-1], noun)}: too few to tell cell types apart.")
    if n_cells is not None and n_cells < FEW_CELLS:
        out.append(f"Only {n_cells:,} cells: too few for stable clusters.")
    return out


_BOTH = re.compile(r"^Cannot separate (.+?) from (.+?) in this cluster")
_FITS_NONE = re.compile(r"^.+ high, but no cell type fits the full profile")
#: Types too broad to be a cluster's name: a cluster that is only this holds several.
_WHOLE = frozenset({"immune", "lymphoid", "lymphocyte", "stromal"})
_PART = re.compile(r".+-\d+")


def two_kinds(body) -> dict:
    """`{cluster: the kinds, in words}` of the clusters whose markers say more than one kind of cell, by tl.nameClusters'
    own notes. Not two of one family (monocytes and macrophages: "Myeloid" is their name), nor a part of a cluster that
    was split already."""
    out = {}
    for row in (body or {}).get("names") or []:
        if not isinstance(row, dict) or _PART.fullmatch(str(row.get("cluster"))):
            continue
        first = (row.get("candidates") or [{}])[0]
        kind = row.get("type") or first.get("type")
        if kind and str(kind) not in _WHOLE:
            continue
        for note in map(str, row.get("notes") or []):
            both = _BOTH.match(note)
            if both:
                out[str(row.get("cluster"))] = f"{both[1]} and {both[2]}"
                break
            if kind and _FITS_NONE.match(note):
                out[str(row.get("cluster"))] = f"{str(first.get('name') or kind).lower()} cells of no single type"
    return out


def short_names(names, joiner=None) -> str:
    """"domain_0, 1, 2 and 4" (or with `joiner` "+", "domain_0+1+2+4"): the shared prefix said once
    (BEGINNER-R5-09)."""
    names = [str(n) for n in names]
    if not names:
        return ""
    head, _, _ = names[0].rpartition("_")
    prefix = head + "_" if head and all(n.startswith(head + "_") for n in names) else ""
    shown = [names[0]] + [n[len(prefix):] for n in names[1:]]
    if joiner is not None:
        return joiner.join(shown)
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


def near_duplicate_domains(sets, n_groups=None) -> list[str]:
    """Neighborhoods holding nearly the same mix (WP32, BEGINNER-R5-09, BIOLOGIST-13); "All 6" when one set
    holds every neighborhood."""
    return [f"All {len(members)} neighborhoods hold nearly the same mix: likely one compartment."
            if n_groups and len(members) >= n_groups > 1 else
            f"Neighborhoods {short_names(members)} hold nearly the same mix: likely one compartment."
            for members in sets or ()]


#: Pairs of clusters a headline names at most (WP32, BIOLOGIST-R5-06).
NEAR_PAIRS = 3


def near_duplicate_clusters(pairs) -> list[str]:
    """Clusters that agree but for one feature (WP32, BIOLOGIST-R5-06): "3 and 12 differ only by MTRNR2L11:
    probably one cell type." Pairs that agree on every feature hold "nearly the same profile"."""
    out = []
    for pair in list(pairs or ())[:NEAR_PAIRS]:
        a, b = pair["groups"]
        # "Clusters 3 and 12", never a bare "3 and 12" (named groups are said as they are).
        both = f"Clusters {a} and {b}" if all(re.fullmatch(r"-?\d+", str(g)) for g in (a, b)) else f"{a} and {b}"
        if pair.get("left_out") and not pair.get("same_without"):
            out.append(f"{both} differ only by {pair['left_out']}: probably one cell type.")
        else:
            out.append(f"{both} hold nearly the same profile: probably one cell type.")
    if len(pairs or ()) > NEAR_PAIRS:
        out.append(f"{count(len(pairs) - NEAR_PAIRS, 'more pair')} alike.")
    return out


def _doubted(found) -> list:
    """The clusters a stability check doubts by name: not re-found on a reseed, or between others."""
    from plexora.plugins.scimap.server import results

    found = found or {}
    names = {*(found.get("loose") or ()), *(found.get("between") or ())}
    return sorted(names, key=results._natural)  # noqa: SLF001


def _named(found, names) -> str:
    from plexora.plugins.scimap.server import results

    return results._named(list(names), (found or {}).get("groups") or "clusters")  # noqa: SLF001


def stability_words(found) -> str | None:
    """The quick stability check's verdict, in one short sentence for the headline (QA-R5-08), naming the
    clusters it doubts when it has them per cluster."""
    found = found or {}
    verdict, ari, sep = found.get("verdict"), found.get("seed_ari"), found.get("separation")
    loose, between, doubted = found.get("loose") or [], found.get("between") or [], _doubted(found)
    if verdict == "separated":
        said = f"Stable: reseeds agree (ARI {ari:g}) and the groups separate {sep:g}x better than shuffled markers."
        if doubted:
            said += f" {_capital(_named(found, doubted))} {'do' if len(doubted) > 1 else 'does'} not hold up."
        return said
    if verdict == "unstable":
        who = _named(found, loose) if loose else "many cells"
        return f"Not reproducible: a reseed regroups {who} (ARI {ari:g})."
    if verdict == "continuum":
        said = (f"Separation is {sep:g}x shuffled markers: possibly a continuum or one population cut "
                "into pieces.")
        if between:
            many = len(between) > 1
            said += f" {_capital(_named(found, between))} {'sit' if many else 'sits'} between others."
        if loose:
            many = len(loose) > 1
            said += f" {_capital(_named(found, loose))} {'do' if many else 'does'} not survive a reseed."
        return said
    return None


def _capital(text) -> str:
    """First letter raised when the text starts with a plain word ("cluster 3"), never a name as written
    ("pSTAT3", "tonsil_LSP1"), as `reading._cap`."""
    first = str(text).split(" ", 1)[0] if text else ""
    return text[:1].upper() + text[1:] if first.isalpha() and first.islower() else text


#: Said when the checks doubt the clusters and cannot say which.
DOUBT_ALL = "These clusters may not be distinct cell types: check them before naming any."

#: Clustering's suggested names (tl.nameClusters): one short line, an interpretation and never a result.
NAMES_INFERRED = "Suggested names are inferred from markers; check them before use."


def doubt_sentence(found) -> str:
    """The hypothesis when the checks doubt a clustering: the clusters to check by name, and the ones that
    hold up, when the stability check has them per cluster; the blanket sentence otherwise, or when every
    cluster is doubted."""
    found = found or {}
    doubted, held = _doubted(found), found.get("held") or []
    every = {c.get("name") for c in found.get("clusters") or []}
    if not doubted or (every and set(doubted) >= every):
        return DOUBT_ALL
    many = len(doubted) > 1
    said = f"Check {_named(found, doubted)} before naming {'them' if many else 'it'}: " \
           f"{'they may not be distinct cell types' if many else 'it may not be a distinct cell type'}."
    if held:
        said += f" {_capital(_named(found, held))} {'hold' if len(held) > 1 else 'holds'} up."
    return said


def _niche_names(rows) -> str:
    """"domain_2 (Tumour)", "domain_1 (T + B) and 4 (Stroma)": each neighborhood with its suggested name."""
    if not rows:
        return ""
    names = [str(r["id"]) for r in rows]
    head, _, _ = names[0].rpartition("_")
    prefix = head + "_" if head and all(n.startswith(head + "_") for n in names) else ""
    ids = [names[0]] + [n[len(prefix):] for n in names[1:]]  # the shared prefix said once, as short_names
    shown = [f"{i} ({r['name']})" if r.get("name") and r["name"] != r["id"] else i for i, r in zip(ids, rows)]
    return _and(shown)


def niche_verdicts(niches) -> tuple[list, list]:
    """The neighborhoods whose signals agree that they hold up, and those that are doubtful
    (`results.niche_calls`)."""
    rows = (niches or {}).get("rows") or []
    return ([r for r in rows if r.get("verdict") == "Holds up"], [r for r in rows if r.get("verdict") == "Doubtful"])


def niche_sentence(niches) -> str | None:
    """For the headline: which neighborhoods hold up and which are doubtful, by name; None when no verdict
    agrees (the signals are shown side by side in the table either way)."""
    held, doubtful = niche_verdicts(niches)
    total = len((niches or {}).get("rows") or [])
    # Past three names the line is a list: how many, and the table under it says which.
    said = [(_niche_names(rows) if len(rows) <= 3 else f"{len(rows)} of {total}", rows) for rows in (held, doubtful)]
    out = []
    if held:
        out.append(f"{said[0][0]} {'hold' if len(held) > 1 else 'holds'} up")
    if doubtful:
        out.append(f"{said[1][0]} {'are' if len(doubtful) > 1 else 'is'} doubtful")
    if out:
        out[0] = _capital(out[0])
    return "; ".join(out) + "." if out else None


def niche_hypothesis(niches) -> str | None:
    """The hypothesis line once verdicts agree: the neighborhoods that may be compartments the tissue forms,
    and those to check before naming; phrased on recurrence image after image, never on a p-value."""
    held, doubtful = niche_verdicts(niches)
    if not held and not doubtful:
        return None
    out = []
    if held:
        many = len(held) > 1
        out.append(f"{_capital(_niche_names(held))} may be {'compartments' if many else 'a compartment'} the "
                   f"tissue forms: stable when regrouped, found in most {(niches or {}).get('words') or 'images'}, holding the "
                   f"same kinds of cell {(niches or {}).get('word') or 'image'} after "
                   f"{(niches or {}).get('word') or 'image'}.")
    if doubtful:
        many = len(doubtful) > 1
        word = (niches or {}).get("words") or "images"
        out.append(f"Check {_niche_names(doubtful)} before naming {'them' if many else 'it'}: "
                   f"{'they' if many else 'it'} may come from the grouping or from few {word} rather than the "
                   f"tissue.")
    return " ".join(out)


def niche_one(niches) -> dict | None:
    """The neighborhoods most of whose cells come from one image or patient, as one note; None when there is none.
    "In 20 of 33 patients" alone hides it: a few cells in each count as much as thousands in one."""
    rows = [r for r in (niches or {}).get("rows") or [] if r.get("mostly_one")]
    if not rows:
        return None
    word = (niches or {}).get("word") or "image"
    said = [f"{r['id']}" + (f" ({r['name']})" if r.get("name") and r["name"] != r["id"] else "")
            + f": {100 * r['top']['share']:.0f}% from {r['top']['name']}" for r in rows[:4]]
    more = f" and {len(rows) - 4} more" if len(rows) > 4 else ""
    return {"kind": "warning", "text": f"Half or more of the cells come from one {word}: {'; '.join(said)}{more}. "
                                       f"Look at that {word} before calling it a neighborhood of this tissue."}


def depth(held, target, work) -> dict:
    """Normalize: how many counts the cells held, in a sentence, and a note when the total is far above them."""
    from plexora.plugins.scimap.server import countfigs, lexicon

    w = lexicon.words((work or {}).get("data_mode"))
    images, middle = held["images"], held["all"]["p50"]
    out = {"middle": middle, "said": f"The middle {w['unit']} held {middle:,.0f}"}
    if len(images) > 1:
        most, least = max(images, key=lambda i: images[i]["p50"]), min(images, key=lambda i: images[i]["p50"])
        out.update(most=[most, images[most]["p50"]], least=[least, images[least]["p50"]])
        out["said"] += f", from {images[least]['p50']:,.0f} in {least} to {images[most]['p50']:,.0f} in {most}"
    out["said"] += "."
    if middle > 0 and target >= countfigs.FAR * middle:
        out["notes"] = [{"kind": "caveat", "text":
                         f"{target:,.0f} is {target / middle:,.0f} times what the middle {w['unit']} held. That far up, one "
                         f"molecule in a small {w['unit']} reads as a high value, and how much was read can stay in the "
                         f"result. PCA & neighbors checks it. If it does, use about {countfigs.near(middle):,}."}]
    return out


def depth_left(found, middle, work, total=None) -> list:
    """PCA & neighbors: whether a leading component still follows the counts per cell, as one note, and what to do about it:
    a lower total, or, when `total` is already near what the cells held, fewer of the cells with hardly any counts."""
    from plexora.plugins.scimap.server import countfigs, lexicon

    w = lexicon.words((work or {}).get("data_mode"))
    r, at = abs(found["r"]), f"Component {found['component']}"
    if r < countfigs.FOLLOWS:
        return [{"kind": "caveat", "text": f"None of the first {countfigs.LEADING} components follows the counts per {w['unit']} "
                                         f"closely. The nearest is {at.lower()}, {r:.2f} on a scale from 0 to 1."}]
    if total and middle and float(total) <= 2 * middle:
        do = (f" The total is already near what they held: leave the {w['units']} with the fewest counts out in Check quality "
              "and run this again.")
    else:
        do = f" Normalize to about {countfigs.near(middle):,} and run this again." if middle else " Check the total in Normalize."
    return [{"kind": "follows", "text": f"{at} follows the counts per {w['unit']}: {r:.2f} on a scale from 0 to 1. "
                                        f"{w['units'].capitalize()} still group by how much was read of them, not only by what "
                                        f"they are." + do}]


def with_cluster_checks(headline, warnings, stability) -> dict:
    """`headline` with the stability verdict and the over-splitting warnings after its text."""
    stable = stability_words(stability)
    if (stability or {}).get("verdict") == "separated" and any(
            "too few" in w for w in (*(warnings or ()), (headline or {}).get("rest") or "")):
        stable = None  # "Stable" beside "too few cells for stable clusters" said both at once
    extra = [w for w in [stable, *(warnings or ())] if w]
    if not extra or not isinstance(headline, dict):
        return headline
    return {**headline, "rest": (headline.get("rest") or "").rstrip() + " " + " ".join(extra)}


def composition(body, sample_word="image", column=None) -> dict:
    """Cell composition: the kinds and the largest share. On a dataset with sample metadata it says that the
    images are only described ("No test: 2 reactive vs 1 hyperplasia images (describes only)", BIOLOGIST-R5-11);
    with a scale, the range of cells per mm² and what the area is (BIOLOGIST-10)."""
    cats, images = body.get("categories") or [], body.get("images") or []
    pooled = body.get("pooled_pcts") or []
    lead = ""
    if cats and pooled:
        i = max(range(len(cats)), key=lambda k: pooled[k])
        lead = f" The largest share: {feature_name(cats[i], column)}, {pooled[i]:.1f}% of cells."
    contract = {"effect": "share", "p_read": False, "describes": True}
    if body.get("split"):
        # Split by another column: its values stand where the images stand ("across 3 ROIs").
        rows = body.get("rows") or []
        rest = (f" across {count(len(rows), body.get('split_noun') or 'group')} ({body['split']}) in "
                f"{count(len(images), sample_word)}, {body.get('n_cells', 0):,} cells.{lead}")
        contract["split"] = body["split"]
    else:
        rest = f" in {count(len(images), sample_word)}, {body.get('n_cells', 0):,} cells.{lead}"
    groups = body.get("image_groups") or {}
    if groups:
        tally = {}
        for g in groups.values():
            tally[g] = tally.get(g, 0) + 1
        said = " vs ".join(f"{n} {g}" for g, n in sorted(tally.items(), key=lambda kv: (-kv[1], kv[0])))
        rest += f" No test: {said} {plural(sum(tally.values()), sample_word)} (describes only)."
        contract["by"] = body.get("by")
        contract["not_tested"] = untested(body.get("by"), tally)
    density = body.get("density") or {}
    every = [row[0] for row in density.get("per_mm2") or [] if row and row[0] is not None]
    if every:
        lo, hi = min(every), max(every)
        span = f"{lo:,.0f}" if round(lo) == round(hi) else f"{lo:,.0f} to {hi:,.0f}"
        rest += (f" {span} cells per mm² of tissue, the area being the {density.get('bin_um', 50):g} µm squares "
                 "that hold a cell.")
        contract["density"] = True
    noun = (column_title(column) if len(cats) != 1 else column_word(column)) if column and _name_base(column) \
        else plural(len(cats), "group")
    out = {"headline": {"strong": f"{len(cats)} {noun}", "rest": rest}, "contract": contract}
    if body.get("density_ask"):
        out["notes"] = [{"text": body["density_ask"], "kind": "ask"}]
    if body.get("no_value"):
        out["notes"] = [*out.get("notes", ()), {"kind": "caveat", "text": f"{body['no_value']:,} cells have no value in "
                        f"{column_title(column) if column else 'this column'} and are left out of the shares."}]
    return out


#: A change in a batch measure smaller than this share of its range reads as "barely changed".
BATCH_STEP = 0.05
#: Batches mixed this well, against shuffled ones, before any correction: there is little to correct.
WELL_MIXED = 0.75
#: Batch correction methods in words (`pp.integrate`'s method).
BATCH_METHODS = {"harmony": "Harmony", "combat": "ComBat"}


def corrected_words(method) -> str:
    """What a batch correction wrote, in words: "the Harmony-corrected values", never its key."""
    name = BATCH_METHODS.get(str(method or "").lower())
    return f"the {name}-corrected values" if name else "the corrected values"


def batch(rows, n, by, work, *, method=None, labels=None, rep=None, lost=None, design=None, condition=None) -> dict:
    """Batch correction: SCIMAP Pro's `pp.batchMetrics` before and after `pp.integrate`. Leads with how many
    batches each cell's neighbors draw from (iLISI), then whether cell types stayed apart (when labels were
    given), then what Clustering and UMAP can use; what iLISI is and the small-n caveat are notes. Describes the
    batches read; never a test.

    `lost`: the cell type that lost the most of its own neighborhood (batchfigs). `design`: whether `condition`
    differs inside a batch (results.batch_design)."""
    sample = _words(work).get("sample") or "image"
    one, many = _replicate_word(by, sample)
    if many == one + "s" and one.endswith(("s", "x", "ch", "sh")):
        many = one + "es"
    found = {r.get("metric"): r for r in rows or ()}

    def pair(metric):
        r = found.get(metric) or {}
        b, a = _finite(r.get("before")), _finite(r.get("after"))
        return (b, a) if b is not None and a is not None else None

    # The headline says the measures (computed); what they mean and what they cannot say are notes under it.
    notes = []
    span = max(1.0, float(n) - 1.0)
    against, mixing = pair("batchMixing"), pair("iLISI")
    if against:
        # Against shuffled labels: "Image mixing rose: 31% → 57%", a scale that means the same for 4 or 400 images.
        b, a = against
        said = f"{100 * b:.0f}% → {100 * a:.0f}%"
        what = f"{_capital(one)} mixing" if one.isalpha() else "Mixing"
        if b >= WELL_MIXED:
            strong = f"{_capital(many)} were already well mixed: {said}"
        else:
            strong = f"{what} {'rose' if a - b > BATCH_STEP else 'fell' if b - a > BATCH_STEP else 'barely changed'}: {said}"
        rest = f" (100% = as if the {many} were shuffled)."
        if b >= WELL_MIXED:
            rest += f" Mixing of {100 * WELL_MIXED:.0f}% or more before correction is read as little to correct."
        notes.append(f"Mixing compares each cell's nearest neighbors with the same cells after the {many} are shuffled"
                     f"{' inside each cell type' if labels else ''}.")
    elif mixing:
        b, a = mixing
        # "Image mixing rose: 3.26 → 5.94 (12 = fully mixed)", not "Mixing barely changed (3.42 to 3.44) of 4 images".
        what = f"{_capital(one)} mixing" if one.isalpha() else "Mixing"
        if a - b > BATCH_STEP * span:
            strong = f"{what} rose: {b:.2f} → {a:.2f}"
        elif b - a > BATCH_STEP * span:
            strong = f"{what} fell: {b:.2f} → {a:.2f}"
        else:
            strong = f"{what} barely changed: {b:.2f} → {a:.2f}"
        rest = f" (of {n} {many}; iLISI)."
        notes.append(f"Mixing (iLISI) is how many {many} each cell's neighbors come from.")
    else:
        overlap = pair("batchSilhouette")
        strong = (f"Batch overlap {overlap[0]:.2f} before, {overlap[1]:.2f} after" if overlap
                  else "No batch measure was stored")
        rest = " (silhouette; 1 is full overlap)." if overlap else "."
    apart, own = pair("labelSilhouette"), pair("ownLabel")
    if labels and own:
        b, a = own
        said = f"{100 * b:.0f}% → {100 * a:.0f}% of a cell's neighbors are of its own type"
        rest += f" Cell types {'moved closer together' if b - a > BATCH_STEP else 'stayed apart'}: {said}."
        if lost:
            was, now = lost["own"]
            text = f"{feature_name(lost['name'])} lost the most of its own neighbors: {100 * was:.0f}% → {100 * now:.0f}%"
            share = lost.get("beside_share") or (None, None)
            if lost.get("beside") and share[1] is not None:
                text += f", with {feature_name(lost['beside'])} beside it instead (" + (
                    f"{100 * share[0]:.0f}% → " if share[0] is not None else "") + f"{100 * share[1]:.0f}%)"
            notes.append(text + ". See By cell type.")
    elif labels and apart:
        # The labels column is the step's own Cell labels field: the headline says the separation, not the key.
        b, a = apart
        if b - a > BATCH_STEP:
            rest += (f" Cell types moved closer together (separation {b:.2f} to {a:.2f}): the correction "
                     "may have removed biology too.")
        else:
            rest += f" Cell types stayed apart (separation {b:.2f} to {a:.2f})."
    elif not labels:
        notes.append("Choose Cell labels to check that cell types stay apart.")
    if rep:
        rest += f" Clustering and UMAP can use {corrected_words(method)}; the marker values are unchanged."
    given = f"With {n} {plural(n, one, many)}, this describes them, not a test."
    if design == "same":
        given += (f" {condition} is what you will compare: correcting it takes out the difference you are looking for. "
                  "Choose the slide, the run or the day.")
    elif design == "inside":
        given += (f" Each {one} holds one {condition}, so the correction takes out differences in {condition} too: "
                  "compare on the marker values.")
    elif design == "crossed":
        given += f" Some {many} hold more than one {condition}, which lets the correction tell the two apart."
    else:
        given += f" Where a condition differs between {many}, the correction removes it too."
    notes.append(given)
    return {"headline": {"strong": strong, "rest": rest},
            "contract": {"effect": "iLISI", "p_read": False, "describes": True, "n": n},
            "notes": [{"text": t, "kind": "caveat"} for t in notes]}


__all__ = ["ALPHA", "untested", "COUNT_FLOOR", "LABEL_SHUFFLE", "SHUFFLE_SAID", "EXPERIMENTAL_SAID", "chance_said", "chance_model", "chance_words", "not_tested", "DISTANCE_NULL", "DOUBT_ALL", "HAND_NOTE", "INTERACTION_NULL", "KIND_FLOOR", "association",
           "compare", "compare_described", "composition", "feature_name", "floored", "rank_compare", "step_words", "survival", "survival_groups",
           "count", "distance", "doubt_sentence", "gate", "interaction", "labels", "markers", "niche_hypothesis",
           "niche_sentence", "niche_verdicts", "p_text", "plural", "region_enrichment",
           "region_expression", "svg", "text", "times", "unit_line", "NO_P", "proximity", "polarization", "polarization_measured", "POLAR_UNIT", "POLAR_UNIT_ACROSS", "polar_alike", "outcome_adjusted", "outcome_higher",
           "POLAR_COLOR_NOTE", "polar_interface", "aggregates",
           "hotspots", "gradient_rank", "gradients", "trend_rank", "trends", "boundary", "mixed_model", "fold_change", "MIXED_FITTED",
           "DISTANCE_MIN_CELLS", "sparse_targets_note"]
