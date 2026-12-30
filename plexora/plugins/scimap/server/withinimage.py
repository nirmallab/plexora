"""Two rows of one result compared with each other in the same images: "PD-1+ CD8 T cells are closer to macrophages
than PD-1- ones", "more T cells than B cells".

A comparison between groups asks whether samples differ from other samples. This asks whether two rows differ inside
each sample, so every sample is its own control: a step's value per image (`uns[label_samples]`, or the shares of
each image) is read for both rows, averaged over the images of one patient, and the pairs are tested by SCIMAP Pro's
paired test. The verdict is given by questions.py like any other."""

from __future__ import annotations

import functools

from plexora.plugins.scimap.server import resultpairs
from plexora.plugins.scimap.server.adapter import RunError

#: Results whose value per image is a distance: compared as a ratio.
_RATIO = frozenset({"distance"})
#: Results kept as log2 against something: their difference is a ratio too.
_LOGGED = frozenset({"interaction", "composition"})


def row(notebook_id, cell, body, names, than) -> dict | None:
    """The comparison in the form of `questions.tested_rows`: `names` against `than`, positive where `names` is
    higher. Raises RunError, in words for the person, where the result cannot answer it."""
    from plexora.plugins.scimap.server import notebooks, store

    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    document = store.load(notebook_id)
    found = _read(notebook_id, run.get("run_id"), cell["id"], tuple(names), tuple(than), _units(document, cell["id"]))
    return dict(found) if found else None


def _units(document, cell_id) -> tuple:
    """`(what one sample is called, ((image, patient), ...))`: the patient where several images share one."""
    from plexora.plugins.scimap.server import notebooks, tools

    work = notebooks.work_for(document, cell_id)
    image = work.get("image_column") or "imageid"
    replicate = tools.replicate_for(document, work, tools.column_roles(document, work))
    if replicate == image:
        return "image", ()
    rows = tools._sample_rows(document)  # noqa: SLF001
    return replicate, tuple((str(i), str((r or {}).get(replicate) or i)) for i, r in rows.items())


def _pick(columns, pairs, names) -> str | None:
    """The column a row's names mean: the same names in the same order, then in any, then the closest label."""
    from plexora.plugins.scimap.server import questions

    want = [str(n).casefold() for n in names]

    def parts(column):
        return [p.casefold() for p in str(column).split(resultpairs.SEPARATOR) if p.casefold() != resultpairs.EVERY]

    held = {c: parts(c) for c in columns}
    return next((c for c, p in held.items() if p == want), None) \
        or next((c for c, p in held.items() if sorted(p) == sorted(want)), None) \
        or (questions.find_row([{"label": resultpairs.name(c, pairs), "column": c} for c in columns], names)
            or {}).get("column")


def _values(notebook_id, cell_id, names, than):
    """`(first, second, tool, chance, labels)`: one value per image of each row."""
    import pandas as pd

    from plexora.plugins.scimap.server import notebooks, results, store, working

    document = store.load(notebook_id)
    cell = next(c for c in document["cells"] if c["id"] == cell_id)
    run = notebooks._shown_run(cell) or {}  # noqa: SLF001
    body = store.get_result(notebook_id, run["run_id"]) or {}
    if body.get("pcts") and body.get("images") and body.get("categories") and not body.get("split"):
        frame, pairs, chance = pd.DataFrame(body["pcts"], index=body["images"], columns=body["categories"]), {}, False
        tool = "share"
    else:
        work = notebooks.work_for(document, cell_id)
        label = (run.get("effective") or {}).get("label")
        tool = cell["tool"]
        pairs = resultpairs.describe(document, work, label, "distance")
        # Two targets differ in how common they are, and a common one is nearer by that alone: read against chance.
        chance = tool == "distance" and len(names) > 1 and [n.casefold() for n in names[1:]] != \
            [n.casefold() for n in than[1:]] and resultpairs.has_chance(work, label)
        try:
            with working.read_turn(work["path"]):
                frame = results._samples_frame(work["path"], f"{label}{resultpairs.CHANCE}" if chance else label)  # noqa: SLF001
        except (KeyError, TypeError):
            raise RunError("invalid_input", "This step keeps no value for each image, so two of its rows cannot be "
                                            "compared inside the same images.") from None
    columns = [str(c) for c in frame.columns]
    frame.columns, frame.index = columns, [str(i) for i in frame.index]
    picked = [_pick(columns, pairs, n) for n in (names, than)]
    for column, said in zip(picked, (names, than)):
        if column is None:
            raise RunError("invalid_input", f"The result has no value per image for {' and '.join(said)}.")
    if picked[0] == picked[1]:
        raise RunError("invalid_input", f"{' and '.join(names)} and {' and '.join(than)} are the same row.")
    first, second = (pd.to_numeric(frame[c], errors="coerce") for c in picked)
    return first, second, tool, chance, [resultpairs.name(c, pairs) for c in picked], pairs


@functools.lru_cache(maxsize=256)
def _read(notebook_id, run_id, cell_id, names, than, units):
    """Kept by the run it was read from: the page asks for the verdicts on every look."""
    import numpy as np
    import pandas as pd
    from scimappro._exact import hodgesLehmannOne
    from scimappro._stats import pairedTest

    first, second, tool, chance, labels, pairs = _values(notebook_id, cell_id, list(names), list(than))
    ratio = tool in _RATIO and not chance
    both = pd.DataFrame({"a": first, "b": second}).replace([np.inf, -np.inf], np.nan)
    if ratio:
        both = np.log2(both.where(both > 0))
    unit, patients = units
    if patients:
        named = dict(patients)
        both = both.dropna().groupby([named.get(i, i) for i in both.dropna().index]).mean()
    both = both.dropna()
    n = len(both)
    out = {"label": f"{labels[0]} against {labels[1]}", "n": n, "smallest": n, "unit": unit, "of": None}
    if n < 3:
        return {**out, "effect": 0.0, "p": None, "q": None, "scale": "difference", "size": "both are measured in "
                f"{n} {_many(unit, n)}"}
    differences = (both["a"] - both["b"]).to_numpy()
    tested, centre = pairedTest(both["a"].to_numpy(), both["b"].to_numpy()), hodgesLehmannOne(differences)
    p, effect = float(tested["pval"]), float(centre["shift"])
    logged = ratio or chance or tool in _LOGGED
    share = tool == "share" or resultpairs.is_share(pairs)
    if ratio:
        by, length = _length(notebook_id, cell_id)
        size = f"{2 ** effect:.2g}x the distance (median {by * 2 ** both['a'].median():.3g} against " \
               f"{by * 2 ** both['b'].median():.3g} {length})"
    elif logged:
        size = f"{2 ** effect:.2g}x as {'far' if tool == 'distance' else 'many'}, each against chance" \
            if tool != "composition" else f"{2 ** effect:.2g}x as many"
    elif share:
        by = 1.0 if tool == "share" else 100.0
        size = f"{both['a'].median() * by:.2g}% against {both['b'].median() * by:.2g}% (medians)"
    else:
        size = f"{both['a'].median():.3g} against {both['b'].median():.3g} (medians)"
    way = differences * (1 if effect >= 0 else -1) > 0
    size += f", {'higher' if effect >= 0 else 'lower'} in {int(way.sum())} of {n} {_many(unit, n)}"
    lo, hi = float(centre["ci_low"]), float(centre["ci_high"])
    return {**out, "effect": effect, "lo": lo if np.isfinite(lo) else None, "hi": hi if np.isfinite(hi) else None,
            "p": p, "q": p, "scale": "log2" if logged else "difference", "size": size}


def _many(unit, n) -> str:
    said = str(unit).replace("_", " ")
    return said if n == 1 or said.endswith(("s", "id", "ID")) else f"{said}s"


def _length(notebook_id, cell_id) -> tuple:
    """`(factor, unit)` a run's distances are said with: µm wherever the size of a pixel is known."""
    from plexora.plugins.scimap.server import notebooks, store, tools, views

    document = store.load(notebook_id)
    work = notebooks.work_for(document, cell_id)
    run = notebooks._shown_run(next(c for c in document["cells"] if c["id"] == cell_id)) or {}  # noqa: SLF001
    unit = tools._run_unit((run.get("effective") or {}).get("kwargs"), work)  # noqa: SLF001
    size = views._um_per_px(work) if unit == "px" else None  # noqa: SLF001
    return (size, "µm") if size else (1.0, unit)


__all__ = ["row"]
