"""What the work itself says, written into the investigation as it happens.

The investigation began as a ledger of what people asked and what runs
showed about it: a node only when a person asked a question or a plan's
findings were proposed. A session that ran the routine analysis and asked
nothing left it empty, although every run was journaled. This module is the
layer between, deterministic and idempotent, so the graph fills as the work
does -- while D4 still holds: nothing a model says is evidence.

    seedQuestion(store, ...)    one root question per dataset (its identity), by
                                the system for the baseline or by the person;
                                descriptive claims already made attach to it
    summaryOf(session, row)     a run's result in one line, from the data, in the
                                proposed names when there are some
    describe(tx, row, record)   a descriptive claim for one new evidence record,
                                supported by it (`descriptive_only`); a re-run
                                supersedes the claim the earlier run made
    proposeLabels(store, ...)   a model's names for clusters, one hypothesis
                                claim each, provisional until a person decides
    interpret(store, ...)       a model's reading of a wave: interpretations
                                kept beside the claims they rest on, hypotheses
                                as hypothesis claims with what would test them
    synthesis(store, ...)       a model's summary of the whole investigation,
                                one contribution about the question

Kinds stay apart: evidence is a journal row; a descriptive claim says what a
run computed and is supported by that row alone; an interpretation is a
contribution `about` a claim and moves no status; a hypothesis is a claim of
kind `hypothesis`, untested until a run tests it.
"""

from __future__ import annotations

from . import actions, propagate
from ._text import digest
from .store import actorOf, newId

SYSTEM = {"kind": "system", "name": "scimappro"}
#: A question the system asks for a dataset when nobody has asked one.
BASELINE = "What cell populations does {label} contain, and how are they arranged in the tissue?"
#: The same of cells without positions (dissociated cells say nothing of a tissue's arrangement): across its
#: samples when it has several, else what marks each population.
BASELINE_CELLS = "What cell populations does {label} contain, and how do they differ between its samples?"
BASELINE_ONE = "What cell populations does {label} contain, and what marks each?"


def baselineQuestion(facts: dict, label=None) -> str:
    """The question the system asks of a dataset nobody asked one of: where its cells sit when they have
    coordinates (`spatial`, or the validated facts' `coordinates`; unknown reads as before), else how its
    populations differ between its samples."""
    label = label or facts.get("label") or facts.get("dataset")
    spatial = facts.get("spatial", facts.get("coordinates"))
    if spatial is None or spatial:
        return BASELINE.format(label=label)
    samples = len(facts.get("sample_ids") or ()) or int(facts.get("n_samples") or 0)
    return (BASELINE_CELLS if samples >= 2 else BASELINE_ONE).format(label=label)
#: Levels of a categorical output named in a summary, and the most a column may have to be summarised.
TOP_LEVELS = 3
MAX_LEVELS = 300


# -- the question the work serves -------------------------------------------------------------------------------


def rootQuestion(reader, *, identity_fp=None, dataset=None) -> str | None:
    """The seeded question for a dataset, a person's before the baseline's."""
    found = []
    for node in reader.nodes("question"):
        props = node.get("props") or {}
        if not props.get("seeded") or node.get("state") in ("stopped", "retired"):
            continue
        if (identity_fp and props.get("identity_fp") == identity_fp) or (dataset and props.get("dataset") == dataset):
            found.append((props.get("kind") != "user", node.get("created_at") or "", node["id"]))
    return sorted(found)[0][2] if found else None


def seedQuestion(store, *, dataset: str, facts: dict, text: str | None = None, by=None, kind: str = "baseline"
                 ) -> dict:
    """One question per dataset identity and kind; the descriptive claims about
    that dataset already in the store are attached to it. `{question_id,
    created, revision}`."""
    identity_fp = facts.get("identity_fp") or dataset
    label = facts.get("label") or dataset
    text = str(text or baselineQuestion(facts, label)).strip()
    actor = actorOf(by or SYSTEM)

    def work(tx):
        for node in tx.nodes("question"):
            props = node.get("props") or {}
            if props.get("seeded") and props.get("identity_fp") == identity_fp and props.get("kind") == kind \
                    and node.get("text") == text:
                return {"question_id": node["id"], "created": False}
        question = actions.addQuestion(tx, text, by=actor, props={
            "seeded": True, "kind": kind, "dataset": dataset, "identity_fp": identity_fp,
            "modality": facts.get("modality")})
        attached = []
        for claim in tx.claims():
            if (claim.get("props") or {}).get("descriptive") and (claim.get("scope") or {}).get("dataset") == dataset:
                actions._edge(tx, question, claim["id"], "motivates")
                attached.append(claim["id"])
        diff = propagate.reassess(tx, attached, because={"kind": "question", "question_id": question}) \
            if attached else {"claims": [], "questions": []}
        diff.setdefault("nodes", []).append(question)
        if not diff.get("questions"):
            diff["questions"] = [{"id": question, "text": text, "before": "open", "after": "open"}]
        propagate.finish(tx, diff, {"kind": "question", "question_id": question, "seeded": kind},
                         raiseConsults=False)
        return {"question_id": question, "created": True}

    result, revision = store.transact(f"seed:{identity_fp}:{kind}:{digest(text, 4)}", work, actor=actor)
    if result is None:
        return {"question_id": rootQuestion(store, identity_fp=identity_fp), "created": False,
                "revision": store.revision()}
    return {**result, "revision": revision}


# -- what a run computed ------------------------------------------------------------------------------------------


def _argumentsLine(arguments: dict) -> str:
    shown = []
    for key, value in (arguments or {}).items():
        if key in ("adata", "label", "verbose", "outputDir", "path") or value in (None, "", [], {}):
            continue
        text = str(value)
        if len(text) > 40:
            continue
        shown.append(f"{key}={text}")
    return ", ".join(shown[:4])


def _naming(row: dict, labels: dict | None) -> tuple[dict, set]:
    """`(names, exclude)` for one run: cluster ids to their proposed names when
    it read the clusters, and the populations set aside (artefact, unclear,
    doublet) in the column it read -- names in the proposed column, ids in the
    clusters'. Nothing for a run on any other column."""
    if not labels:
        return {}, set()
    read = (row.get("arguments") or {}).get("phenotype")
    flagged = labels.get("flagged") or {}
    if read and read == labels.get("proposed"):
        return {}, {str(name) for name in flagged.values()}
    if read and read == labels.get("column"):
        return {str(k): str(v) for k, v in (labels.get("names") or {}).items()}, {str(k) for k in flagged}
    return {}, set()


def summaryOf(session, row: dict, *, labels: dict | None = None) -> str:
    """What one finished run computed, in one line, read from the data it
    wrote: a categorical column's levels and its largest ones, a result
    table's shape, the cells a filter kept. Never a model's words.

    `labels`: the clusters' proposed names (`{column, proposed, names,
    flagged}`), so a run on the clusters reads in names and the populations
    set aside are left out of the sentence (the table keeps them)."""
    names, exclude = _naming(row, labels)
    function = str(row.get("function") or "")
    if row.get("observation"):
        said = str(row.get("summary") or "").strip()
        return said[:300] or f"{function} looked at {row.get('label') or 'the data'}"
    parts = []
    dataset = row.get("dataset")
    try:
        table = session.tableFor(dataset) if dataset else None
    except Exception:  # noqa: BLE001 -- a closed dataset is described by its row
        table = None
    outputs = row.get("outputs") if isinstance(row.get("outputs"), list) else []
    before, after = row.get("n_obs_before"), row.get("n_obs_after")
    if before is not None and after is not None and before != after:
        parts.append(f"kept {after:,} of {before:,} cells")
    if function == "pp.imageQcMetrics" and table is not None:
        # One line of what the images are like and which stand out, not five table shapes.
        label = str((row.get("arguments") or {}).get("label") or "imageQc")
        try:
            said = _imageQuality(table, label) if table.hasUns(label) else None
        except Exception:  # noqa: BLE001 -- what cannot be read is left out
            said = None
        if said:
            parts.append(said)
            outputs = []
    for output in outputs[:6]:
        kind, _, name = str(output).partition(":")
        if table is None or not name:
            continue
        try:
            if kind == "obs" and table.hasObs(name):
                parts.append(_levels(table, name, names=names if name == (labels or {}).get("column") else None))
                if table.hasUns(f"{name}_count"):
                    parts.append(_profiles(table, name, table.uns(f"{name}_count"), names=names, exclude=exclude))
            elif kind == "uns" and table.hasUns(name):
                value = table.uns(name)
                if function == "sc.labelTransfer" and name.endswith("_params"):
                    parts.append(_transferred(value))
                    continue
                params = table.uns(f"{name}_params") if table.hasUns(f"{name}_params") else None
                parts.append(_cohortRows(value, name, function, params if isinstance(params, dict) else {},
                                         names=names, exclude=exclude)
                             or _highlights(value, name, names=names, exclude=exclude) or _shape(value, name))
            elif kind in ("obsm", "obsp", "layers", "varm"):
                parts.append(f"{kind} {name} computed")
        except Exception:  # noqa: BLE001 -- what cannot be read is left out
            continue
    parts = [p for p in parts if p]
    args = _argumentsLine(row.get("arguments") or {})
    head = f"{function}({args})" if args else function
    return f"{head}: {'; '.join(parts)}" if parts else f"{head} ran"


def _imageQuality(table, label) -> str | None:
    """`pp.imageQcMetrics` in one line: the images, their tissue coverage, and up to three flagged
    images by the flag that stands furthest out (its metric, marker, value and z)."""
    import numpy as np
    import pandas as pd

    images = pd.DataFrame(table.uns(label))
    flags = pd.DataFrame(table.uns(f"{label}_flags")) if table.hasUns(f"{label}_flags") else pd.DataFrame()
    parts = [f"{len(images):,} image" + ("s" if len(images) != 1 else "")]
    if "tissueFraction" in images.columns and images["tissueFraction"].notna().any():
        tf = images["tissueFraction"].astype(float)
        parts.append(f"tissue covers {tf.median():.2f} of it" if len(images) == 1 else
                     f"tissue covers {tf.min():.2f}-{tf.max():.2f} of an image (median {tf.median():.2f})")
    if not len(flags):
        parts.append("no image stands out")
        return f"{label}: " + "; ".join(parts)
    params = table.uns(f"{label}_params") if table.hasUns(f"{label}_params") else {}
    bar = float((params or {}).get("saturationBar") or 0.05)
    lead = []
    for image, rows in flags.groupby("image", sort=False):
        # A channel clipped past the bar leads: no tissue makes it, so it is what the image is set aside for.
        clipped = ((rows["metric"] == "saturation") & (pd.to_numeric(rows["value"], errors="coerce") >= bar))
        z = pd.to_numeric(rows["z"], errors="coerce").abs().fillna(0.0)
        order = np.lexsort((-z.to_numpy(), ~clipped.to_numpy()))
        row = rows.iloc[int(order[0])]
        marker = f" {row['marker']}" if str(row["marker"]) else ""
        zText = f", z {float(row['z']):.1f}" if pd.notna(row["z"]) else ", at the ceiling"
        lead.append(((bool(clipped.any()), float(z.max())), f"{image} {row['metric']}{marker} "
                                                           f"{float(row['value']):.3g} ({row['direction']}{zText})"))
    lead.sort(key=lambda item: (not item[0][0], -item[0][1]))
    parts.append(f"{len(flags):,} flags on {flags['image'].nunique():,} images: "
                 + "; ".join(text for _, text in lead[:3]))
    return f"{label}: " + "; ".join(parts)


def _levels(table, column, names=None) -> str:
    import pandas as pd

    names = names or {}
    values = pd.Series(table.obsValues(column))
    if pd.api.types.is_numeric_dtype(values) and values.nunique() > MAX_LEVELS:
        described = values.describe()
        return f"{column}: median {described['50%']:.3g} (IQR {described['25%']:.3g}-{described['75%']:.3g})"
    counts = values.astype(str).value_counts()
    if len(counts) > MAX_LEVELS:
        return f"{column}: {len(counts):,} levels"
    total = int(counts.sum()) or 1
    top = ", ".join(f"{name}{' ' + names[name] if name in names else ''} {100 * n / total:.1f}%"
                    for name, n in counts.head(TOP_LEVELS).items())
    return f"{column}: {len(counts)} levels (largest {top})"


def _short(value) -> str:
    """A section's own name (`..._s1` -> `s1`); anything else as it is."""
    import re

    text = str(value)
    found = re.search(r"_(s\d+)$", text)
    return found.group(1) if found else text


def _placeNamer(values):
    """How a table names its places (sections, images): by their own short names (`s1`) while those stay
    distinct, else in full -- twelve images of one section each are `P00_img0_s1` ... `P05_img1_s1`, and `s1`
    for all twelve would read as one section."""
    values = {str(v) for v in values}
    shortened = {_short(v) for v in values}
    return _short if len(shortened) == len(values) else str


def _arms(rows, effect, params=None) -> tuple | None:
    """`(a, b)` when a two-group table's effect is a minus b: its two `mean_<arm>` columns, in the order its
    effects' signs agree with (most rows), so a claim says which way a difference points; with a `reference`
    (`mean_group`/`mean_reference`), the arm in `group` and the reference the run recorded. None otherwise."""
    import numpy as np

    means = [c for c in rows.columns if str(c).startswith("mean_")]
    if len(means) != 2 or effect not in rows.columns:
        return None
    reference = (params or {}).get("reference")
    if set(means) == {"mean_group", "mean_reference"}:
        groups = {str(g) for g in rows["group"]} if "group" in rows.columns else set()
        if len(groups) == 1 and isinstance(reference, str) and reference:
            return next(iter(groups)), reference
        return None
    a, b = means
    try:
        sign = np.sign(rows[effect].astype(float).to_numpy())
        gap = np.sign((rows[a].astype(float) - rows[b].astype(float)).to_numpy())
    except (TypeError, ValueError):
        return None
    agree, disagree = int(((sign * gap) > 0).sum()), int(((sign * gap) < 0).sum())
    if agree == disagree:
        return None
    first, second = (a, b) if agree > disagree else (b, a)
    return first[len("mean_"):], second[len("mean_"):]


def _pairedArms(rows) -> str | None:
    """`median paired difference, treated minus baseline` for a table holding one paired comparison of two arms
    (`tl.summarizeSamples(pairBy=)`: `group`, `reference` and `effectType` columns); None otherwise."""
    if not {"group", "reference", "effectType"} <= set(rows.columns) or not len(rows):
        return None
    kinds = {str(v) for v in rows["effectType"]}
    if rows["group"].nunique() != 1 or rows["reference"].nunique() != 1 \
            or not kinds <= {"medianPairedDifference", "meanPairedDifference",
                             "hodgesLehmannPaired"}:
        return None
    kind = ("mean paired difference" if kinds == {"meanPairedDifference"}
            else "paired shift (Hodges-Lehmann)" if kinds == {"hodgesLehmannPaired"}
            else "median paired difference")
    return f"{kind}, {rows['group'].iloc[0]} minus {rows['reference'].iloc[0]}"


def _cohortRows(frame, name, function, params, names=None, exclude=()) -> str | None:
    """A cohort test's result, read by code through its contract (`catalogue/tests.yaml`): how many features
    differ at the replicate, and the strongest, each with its effect, CI and adjusted p, at the unit and n the
    run recorded -- so the claim holds the numbers a reading of the cohort quotes. None for any other table."""
    import math

    from .._scimappro import _contracts

    contract = _contracts.forFunction(function) or {}
    columns = contract.get("columns") or {}
    if contract.get("tier") != "cohort" or not hasattr(frame, "columns") or not columns.get("effect") \
            or columns.get("q") not in frame.columns or columns["effect"] not in frame.columns:
        return None
    names = names or {}
    effect, q = columns["effect"], columns["q"]
    low, high = (list(columns.get("ci") or ()) + [None, None])[:2]
    feature = columns.get("feature") or "_index"
    group = columns.get("group") if columns.get("group") in frame.columns else None
    if group and frame[group].nunique() < 2:
        group = None                                            # one stratum ("all") says nothing
    data = frame.reset_index() if feature == "_index" else frame
    featureColumn = data.columns[0] if feature == "_index" else feature

    def finite(value):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    def parts(value):
        return str(value).split("::")

    def named(value):
        bits = parts(value)
        radius = f" at {finite(bits[-1]):g}" if len(bits) > 2 and finite(bits[-1]) is not None else ""
        return "-".join(names.get(b, b) for b in (bits[:-1] if radius else bits)) + radius

    rows = data[[finite(v) is not None for v in data[q]]]
    pairs = len(rows) and all(len(parts(v)) >= 2 for v in rows[featureColumn])
    if pairs:
        # A pair of different types, once (A-B and B-A are one pair at one radius), as a pair table reads.
        seen, keep = set(), []
        for index, value in zip(rows.index, rows[featureColumn]):
            bits = parts(value)
            key = (frozenset(bits[:2]), tuple(bits[2:]), rows.at[index, group] if group else None)
            if bits[0] != bits[1] and key not in seen:
                seen.add(key)
                keep.append(index)
        rows = rows.loc[keep]
    aside = [any(b in exclude for b in parts(v)) for v in rows[featureColumn]] if exclude else []
    setAside = sum(aside)
    if setAside:
        rows = rows[[not a for a in aside]]
    if not len(rows):
        return None
    significant = rows[rows[q].astype(float) < 0.05]
    order = significant.assign(_q=significant[q].astype(float),
                               _size=-significant[effect].map(lambda v: abs(finite(v) or 0.0)))
    strongest = order.sort_values(["_q", "_size"]).head(3)

    def said(row):
        out = f"{named(row[featureColumn])}" + (f" in {row[group]}" if group else "")
        value = finite(row[effect])
        if value is not None:
            out += f" {value:+.2f}"
        ci = [finite(row[c]) if c in row.index else None for c in (low, high)] if low and high else [None, None]
        qv = float(row[q])
        tail = [f"95% CI {ci[0]:+.2f} to {ci[1]:+.2f}"] if None not in ci else []
        tail.append("adjusted p < 0.001" if qv < 0.001 else f"adjusted p {qv:.3f}")
        return f"{out} ({', '.join(tail)})"
    unit, n = params.get("unitOfReplication"), params.get("nReplicates")
    at = f" across {n} {unit}{'s' if n != 1 and not str(unit).endswith('s') else ''}" if unit and n else ""
    if at and params.get("pairBy") and params.get("nPairs"):
        at += ", paired"
    metric = (contract.get("effect") or {}).get("metric") or "effect"
    compared = _pairedArms(rows)
    arms = None if compared else _arms(rows, effect, params)
    if compared:
        metric = compared
    elif arms:
        metric = f"{metric}, {arms[0]} vs {arms[1]}"
    noun = "pairs of different types" if pairs else "features"
    head = f"{name}: {len(significant):,} of {len(rows):,} {noun} differ{at} (adjusted p < 0.05)"
    if len(strongest):
        head += "; strongest " + ", ".join(said(r) for _, r in strongest.iterrows()) + f" ({metric})"
    return head + (f"; {setAside:,} with set-aside populations not shown" if setAside else "")


def _oncePerPair(rows, where):
    """A symmetric table says A-B and B-A: keep the first of each, per place."""
    seen, keep = set(), []
    for index, row in rows.iterrows():
        key = (frozenset((str(row["phenotype"]), str(row["neighbour_phenotype"]))), row[where] if where else None)
        if key not in seen:
            seen.add(key)
            keep.append(index)
    return rows.loc[keep]


def _highlights(frame, name, names=None, exclude=()) -> str | None:
    """A pair table's strongest rows, read by code: the most enriched and most
    depleted pairs of different types where the adjusted p says so (co-occurrence),
    or the largest neighbour fractions (composition). None for any other table.
    `names` translate cluster ids; pairs with a population in `exclude` (set
    aside as an artefact or unclear) are left out of the sentence and counted."""
    columns = list(getattr(frame, "columns", ()))
    if {"typeA", "typeB", "radius", "ratio"} <= set(columns):
        return _scales(frame, name, names or {}, exclude)
    if "phenotype" not in columns or "neighbour_phenotype" not in columns:
        return None
    names = names or {}
    where = next((c for c in ("group", "image") if c in columns), None)
    rows = frame[frame["phenotype"].astype(str) != frame["neighbour_phenotype"].astype(str)]
    aside = rows["phenotype"].astype(str).isin(exclude) | rows["neighbour_phenotype"].astype(str).isin(exclude) \
        if exclude else None
    setAside = 0
    if aside is not None and aside.any():
        setAside = len(_oncePerPair(rows[aside], where))
        rows = rows[~aside]

    def named(value):
        return names.get(str(value), str(value))

    place_ = _placeNamer(frame[where]) if where else None

    def said(row, column, fmt):
        place = f" in {place_(row[where])}" if where else ""
        return f"{named(row['phenotype'])}-{named(row['neighbour_phenotype'])} {fmt.format(row[column])}{place}"
    tail = f"; {setAside:,} pairs with set-aside populations not shown" if setAside else ""
    if "logRatio" in columns:
        q = next((c for c in ("pval_adj", "qval", "pval") if c in columns), None)
        significant = rows[rows[q] < 0.05] if q else rows
        significant = significant.dropna(subset=["logRatio"])
        def withQ(row):
            if not q:
                return said(row, "logRatio", "{:+.2f}")
            value, name = float(row[q]), {"pval_adj": "adjusted p", "qval": "q", "pval": "p"}.get(q, q)
            return said(row, "logRatio", "{:+.2f}") + (f" ({name} < 0.001)" if value < 0.001 else f" ({name} {value:.3f})")
        up = _oncePerPair(significant[significant["logRatio"] > 0].sort_values("logRatio", ascending=False),
                          where).head(3)
        down = _oncePerPair(significant[significant["logRatio"] < 0].sort_values("logRatio"), where).head(3)
        parts = [f"{name}: {len(_oncePerPair(significant, where)):,} of {len(_oncePerPair(rows, where)):,} pairs "
                 "of different types differ from chance"
                 + (f" ({q} < 0.05)" if q else "")]
        if len(up):
            parts.append("most enriched " + ", ".join(withQ(r) for _, r in up.iterrows()))
        if len(down):
            parts.append("most depleted " + ", ".join(withQ(r) for _, r in down.iterrows()))
        return "; ".join(parts) + " (log ratio)" + tail
    if "fraction" in columns:
        enough = rows[rows["nCells"] >= 50] if "nCells" in columns else rows
        top = enough.dropna(subset=["fraction"]).sort_values("fraction", ascending=False).head(4)
        if not len(top):
            return None
        # A domain of one image among several: both, so four images' rows never read as one repeated.
        image = _placeNamer(frame["image"]) if where == "group" and "image" in columns \
            and frame["image"].nunique() > 1 else None

        def at(r):
            return (f" in {place_(r[where])}" if where else "") + (f" of {image(r['image'])}" if image else "")
        return (f"{name}: largest neighbour fractions " +
                ", ".join(f"around {named(r['phenotype'])}: {named(r['neighbour_phenotype'])} {r['fraction']:.2f}"
                          + at(r) for _, r in top.iterrows())) + tail
    return None


def _scales(frame, name, names, exclude) -> str | None:
    """A colocalisation, read by code: for each pair, its ratio to shuffled
    labels at the shortest and the longest distance, in each section, with the
    adjusted p -- so contact is told apart from sharing a region."""
    q = next((c for c in ("pval_adj", "qval", "pval") if c in frame.columns), None)
    where = next((c for c in ("image", "group") if c in frame.columns), None)
    place = _placeNamer(frame[where]) if where else None
    said = []
    for (a, b), rows in frame.groupby(["typeA", "typeB"], sort=False):
        if str(a) in exclude or str(b) in exclude:
            continue
        ends = []
        for radius in sorted({float(r) for r in rows["radius"]}):
            if ends and radius != max(float(r) for r in rows["radius"]):
                continue
            at = rows[rows["radius"].astype(float) == radius]
            each = ", ".join(f"{float(r['ratio']):.2f}x" + (f" in {place(r[where])}" if where else "")
                             + (f" (adjusted p {float(r[q]):.3f})" if q else "") for _, r in at.iterrows())
            ends.append(f"at {radius:g} {each}")
        said.append(f"{names.get(str(a), a)}-{names.get(str(b), b)} against shuffled labels " + "; ".join(ends))
    return f"{name}: " + "; ".join(said[:4]) if said else None


def _profiles(table, column, counts, names=None, exclude=()) -> str | None:
    """Each group's two largest neighbour populations, from the per-cell
    neighbourhood counts a domain call wrote (`<label>_count`); a population
    set aside is not named, and a group it dominates says so."""
    import pandas as pd

    if not hasattr(counts, "shape") or counts.shape[0] != table.nObs:
        return None
    names = names or {}
    frame = pd.DataFrame(counts.to_numpy() if hasattr(counts, "to_numpy") else counts)
    if hasattr(counts, "columns"):
        frame.columns = [str(c) for c in counts.columns]
    frame = frame.div(frame.sum(axis=1).replace(0, 1), axis=0)
    frame["_g"] = pd.Series(table.obsValues(column)).astype(str).to_numpy()
    means = frame.groupby("_g").mean()
    said = []
    for group, row in means.iterrows():
        aside = float(row[[c for c in row.index if c in exclude]].sum()) if exclude else 0.0
        top = row.drop(labels=[c for c in row.index if c in exclude]).sort_values(ascending=False).head(2)
        text = f"{group}: " + ", ".join(f"{names.get(k, k)} {v:.0%}" for k, v in top.items())
        if aside >= 0.5:
            text += " (mostly set-aside cells)"
        said.append(text)
    return f"{column} neighbourhoods -- " + "; ".join(said[:12])


def _transferred(params) -> str | None:
    """`sc.labelTransfer`'s record in one clause: what was carried to how many
    cells, how many it left unassigned, and how well it labelled reference
    cells it was not shown."""
    if not isinstance(params, dict) or "nReference" not in params:
        return None
    text = (f"{len(params.get('referenceLabels', ())) or 'the'} labels from "
            f"{int(params['nReference']):,} reference cells to {int(params.get('nQuery') or 0):,}, "
            f"{100 * float(params.get('unassignedShare') or 0):.1f}% left unassigned")
    if int(params.get("heldOutN") or 0):
        text += (f"; {100 * float(params['heldOutAgreement']):.1f}% of "
                 f"{int(params['heldOutN']):,} held-out reference cells given their own label")
    return text


def _shape(value, name) -> str:
    shape = getattr(value, "shape", None)
    if shape is not None and len(shape) == 2:
        return f"{name}: {shape[0]:,} x {shape[1]:,} table"
    if isinstance(value, dict):
        return f"{name}: {len(value)} entries"
    return f"{name} stored"


def describe(tx, row: dict, record: dict, *, summary: str, superseded=()) -> str | None:
    """A descriptive claim for one newly registered evidence record, linked
    `supports` by that record; the claim, or None for a record that is not
    valid. It is about one dataset at one revision, so its required tier is
    descriptive (R10: a description, described)."""
    if record.get("validity") != "valid":
        return None
    dataset = row.get("dataset")
    subject = str(row.get("label") or row.get("function") or "result")
    text = f"{summary} [{record['execution_ref']}]"
    # One claim per analysis: the same analysis again is the same claim, other parameters another.
    fields = {"relation": "descriptive", "required_tier": "descriptive", "subject": subject,
              "estimand": record.get("analysis_fp") or record["execution_ref"],
              "scope": {"dataset": dataset} if dataset else {}}
    claim = actions.addClaim(tx, text, by=SYSTEM, fields=fields, kind="claim", props={
        "descriptive": True, "execution_ref": record["execution_ref"], "function": row.get("function"),
        "label": row.get("label"), "dataset_revision": row.get("dataset_revision_after"),
        "plan": record.get("record", {}).get("plan")})
    if not tx.links(claim=claim["id"], evidence=record["id"]):
        tx.emit("evidence.linked", {"id": f"ln_{digest([record['id'], claim['id']], 5)}",
                                    "evidence_id": record["id"], "claim_id": claim["id"], "role": "supports",
                                    "scope_fp": claim["scope_fp"], "feature": subject,
                                    "readout": {"transfer": "native", "reasons": ["descriptive"]}})
    question = rootQuestion(tx, dataset=dataset) if dataset else None
    if question and tx.edge(question, claim["id"], "motivates") is None:
        actions._edge(tx, question, claim["id"], "motivates")
    # What the label held before this run is history now: the newer description supersedes it.
    earlier = [c["id"] for c in tx.claims() if c["id"] != claim["id"] and (c.get("props") or {}).get("descriptive")
               and (c.get("props") or {}).get("label") == row.get("label") and row.get("label")
               and (c.get("scope") or {}).get("dataset") == dataset
               and not (c.get("props") or {}).get("superseded_by")]
    for old in dict.fromkeys([*superseded, *earlier]):
        if old != claim["id"] and tx.node(old) is not None and tx.edge(claim["id"], old, "supersedes") is None:
            actions._edge(tx, claim["id"], old, "supersedes")
            tx.emit("node.updated", {"id": old, "fields": {"props": {"superseded_by": claim["id"]}}})
    return claim["id"]


def current(reader, *, dataset=None) -> list:
    """The descriptive claims that still describe the data: none superseded."""
    return [c for c in reader.claims() if (c.get("props") or {}).get("descriptive")
            and not (c.get("props") or {}).get("superseded_by")
            and (dataset is None or (c.get("scope") or {}).get("dataset") == dataset)]


def describedBy(reader, evidence_id: str) -> list:
    """The descriptive claims one evidence record supports."""
    out = []
    for link in reader.links(evidence=evidence_id):
        claim = reader.claim(link["claim_id"])
        if claim and (claim.get("props") or {}).get("descriptive"):
            out.append(claim["id"])
    return out


# -- what a model proposed -------------------------------------------------------------------------------------


def proposeLabels(store, *, dataset: str, column: str, labels: list, question: str | None = None, by=None,
                  basis: str | None = None, key: str | None = None, prototype: str | None = None) -> dict:
    """One hypothesis claim per proposed label (`{cluster, label, lineage,
    confidence, markers}`), provisional: it says what a model read from the
    marker table, never what the cells are. `basis` is the descriptive claim
    of the run the labels were read from. `prototype`: the derived dataset the
    clusters were found and named on before `sc.labelTransfer` carried them to
    `dataset`; the claim's scope names it, its text says so, and its props keep
    what the carrying cost for that label (`uncertain`, `why_uncertain`,
    `confidence_median`). A claim made before this, or without a prototype,
    has neither, and reads as before."""
    actor = actorOf(by or {"kind": "model", "name": "annotate"})

    def work(tx):
        q = question or rootQuestion(tx, dataset=dataset)
        made = []
        for item in labels:
            cluster, name = str(item.get("cluster")), str(item.get("label") or "").strip()
            if not name:
                continue
            markers = [str(m) for m in item.get("markers") or ()][:8]
            size = []
            if item.get("cells") is not None:
                size.append(f"{int(item['cells']):,} cells")
            if item.get("share") is not None:
                size.append(f"{100 * float(item['share']):.1f}%")
            detail = "; ".join(x for x in (", ".join(markers), ", ".join(size)) if x)
            flag = item.get("flag") if item.get("flag") not in (None, "", "none") else None
            text = (f"{column} {cluster} in {dataset} is {name}" + (f" ({detail})" if detail else "")
                    + (f", set aside as {flag}" if flag else "")
                    + (f"; named on the prototype {prototype} and transferred" if prototype else ""))
            carried = ({"prototype": prototype, "transferred": True,
                        **{k: item.get(k) for k in ("uncertain", "why_uncertain", "confidence_median")
                           if item.get(k) is not None}} if prototype else {})
            claim = actions.addClaim(tx, text, by=actor, kind="hypothesis", fields={
                "relation": "descriptive", "required_tier": "descriptive", "subject": f"{column} {cluster}",
                "object": name, "scope": {"dataset": dataset, **({"prototype": prototype} if prototype else {})}},
                props={**carried,
                "role": "label", "provisional": True, "column": column, "cluster": cluster, "label": name,
                "lineage": item.get("lineage"), "confidence": item.get("confidence"), "markers": markers,
                "object_canonical": item.get("canonical_id"), "cl_id": item.get("cl_id"),
                "cl_label": item.get("cl_label"), "cl_consistent": item.get("cl_consistent"),
                "flag": flag, "cells": item.get("cells"), "share": item.get("share")})
            if q and tx.edge(q, claim["id"], "motivates") is None:
                actions._edge(tx, q, claim["id"], "motivates")
            if basis and tx.node(basis) is not None and tx.edge(claim["id"], basis, "relevant_to") is None:
                actions._edge(tx, claim["id"], basis, "relevant_to")
            made.append(claim["id"])
        diff = propagate.reassess(tx, made, because={"kind": "labels", "column": column}) if made else {
            "claims": [], "questions": []}
        diff.setdefault("nodes", []).extend(made)
        propagate.finish(tx, diff, {"kind": "labels", "column": column}, raiseConsults=False)
        return {"claim_ids": made, "question_id": q}

    result, revision = store.transact(key or f"labels:{dataset}:{column}:{digest(labels, 5)}", work, actor=actor)
    return {**(result or {"claim_ids": []}), "revision": revision}


#: A hypothesis's expected result, as the direction of a claim between its two populations.
EXPECT = {"enriched": "up", "closer": "up", "depleted": "down", "farther": "down"}
#: The analyses that test a difference between groups: a hypothesis naming one is a `difference` claim (a
#: share that differs between the arms), never a `proximity` one -- the same two populations sitting together
#: is another claim.
GROUP_DIFFERENCE = ("compare-composition", "differential-expression")


def nativeKind(claim: dict) -> str | None:
    """What kind of claim it is, as the analysis that would test it says. A
    store written before group differences had their own kind kept such a
    hypothesis as `proximity`; it is read as the `difference` it is."""
    relation = claim.get("relation")
    test = (claim.get("props") or {}).get("test")
    if relation == "proximity" and isinstance(test, dict) and test.get("analysis") in GROUP_DIFFERENCE:
        return "difference"
    return relation


def _hypothesisOf(sentence: dict, text: str) -> dict:
    """The `addHypothesis` item for a hypothesis sentence. A structured `test`
    (`{analysis, populations, expect, prediction}`) makes it a claim between
    its two populations -- `proximity` for how they sit, `difference` for a
    group comparison (`GROUP_DIFFERENCE`) -- so a result about them links to
    it; a free-text one is only its observable."""
    test = sentence.get("test")
    if not isinstance(test, dict):
        said = str(test or "").strip() or None
        return {"text": text, "kind": "mechanism", "observables": [said] if said else [], "prediction": said}
    said = str(test.get("prediction") or "").strip() or None
    populations = [str(p) for p in test.get("populations") or ()][:2]
    item = {"text": text, "kind": "mechanism", "observables": [said] if said else [], "prediction": said,
            "props": {"test": {k: test.get(k) for k in ("analysis", "populations", "expect", "prediction", "scale")
                               if k != "scale" or isinstance(test.get("scale"), dict)}}}
    if len(populations) == 2 and test.get("expect") in EXPECT and test.get("analysis") not in (None, "none"):
        item["fields"] = {"relation": "difference" if test.get("analysis") in GROUP_DIFFERENCE else "proximity",
                          "subject": populations[0], "object": populations[1], "direction": EXPECT[test["expect"]]}
    return item


def interpret(store, sentences: list, *, dataset: str | None = None, question: str | None = None, by=None,
              key: str | None = None, aliasesFor=None) -> dict:
    """A wave's reading, kept by kind. `computed` sentences are the claims
    themselves and add nothing; an `interpretation` is a contribution about
    the claims it cites; a `hypothesis` becomes a hypothesis claim on the
    question, relevant to what it cites, with its observable -- and, when it
    names two populations and what to expect, linked at once to the pair
    results already kept about them -- except the results it was read from
    (`generated_from`, the runs of the claims it cites): a hypothesis is never
    tested by the observation that suggested it."""
    actor = actorOf(by or {"kind": "model", "name": "interpret"})

    def work(tx):
        q = question or (rootQuestion(tx, dataset=dataset) if dataset else None)
        notes, hypotheses = [], []
        for sentence in sentences:
            kind, text = sentence.get("kind"), str(sentence.get("text") or "").strip()
            cites = [c for c in sentence.get("cites") or () if tx.node(c) is not None]
            if not text or kind not in ("interpretation", "hypothesis"):
                continue
            if kind == "interpretation":
                cid = newId("fb")
                tx.emit("contribution.created", {"id": cid, "type": "contribution", "title": text[:200], "text": text,
                                                 "kind": "interpretation", "by": actor,
                                                 "props": {"cites": cites, "basis": sentence.get("basis") or "statistic"}})
                for target in cites[:4]:
                    actions._edge(tx, cid, target, "about")
                notes.append(cid)
                continue
            if q is None:
                continue
            item = _hypothesisOf(sentence, text)
            # The runs whose results it was read from: they suggested it, so they cannot also test it.
            generated = sorted({str((tx.node(c) or {}).get("props", {}).get("execution_ref"))
                                for c in cites if (tx.node(c) or {}).get("props", {}).get("execution_ref")})
            if generated:
                item["props"] = {**(item.get("props") or {}), "generated_from": generated}
            made = actions.addHypothesis(tx, item, question=q, primary=None, by=actor, dataset=dataset)
            if made:
                for target in cites[:4]:
                    if target != made and tx.edge(made, target, "relevant_to") is None:
                        actions._edge(tx, made, target, "relevant_to")
                if item.get("fields"):
                    actions.linkExisting(tx, tx.claim(made), aliasesFor=aliasesFor)
                hypotheses.append(made)
        actions._alternatives(tx, hypotheses)
        diff = propagate.reassess(tx, hypotheses, because={"kind": "interpretation"}) if hypotheses else {
            "claims": [], "questions": []}
        diff.setdefault("nodes", []).extend([*notes, *hypotheses])
        propagate.finish(tx, diff, {"kind": "interpretation"}, raiseConsults=False)
        return {"contributions": notes, "hypotheses": hypotheses, "question_id": q}

    result, revision = store.transact(key or f"interpret:{digest(sentences, 6)}", work, actor=actor)
    return {**(result or {"contributions": [], "hypotheses": []}), "revision": revision}


def synthesis(store, text: str, *, cites=(), dataset: str | None = None, question: str | None = None, by=None,
              key: str | None = None) -> dict:
    """A model's summary of the whole investigation: one contribution of kind
    `synthesis` about the question and the claims it cites. Like an
    interpretation it moves no status; the numbers in it were checked against
    what it cites."""
    actor = actorOf(by or {"kind": "model", "name": "synthesise"})

    def work(tx):
        q = question or (rootQuestion(tx, dataset=dataset) if dataset else None)
        cid = newId("fb")
        targets = [c for c in cites if tx.node(c) is not None]
        tx.emit("contribution.created", {"id": cid, "type": "contribution", "title": str(text)[:200],
                                         "text": str(text), "kind": "synthesis",
                                         "props": {"cites": targets, "dataset": dataset}, "by": actor})
        for target in ([q] if q else []) + targets[:12]:
            actions._edge(tx, cid, target, "about")
        propagate.finish(tx, {"claims": [], "questions": [], "nodes": [cid]}, {"kind": "synthesis"},
                         raiseConsults=False)
        return {"contribution_id": cid, "question_id": q}

    result, revision = store.transact(key or f"synthesis:{digest(text, 6)}", work, actor=actor)
    return {**(result or {}), "revision": revision}
