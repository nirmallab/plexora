"""The tissue a subset of the cells was found in, for cells per mm².

    around(document, work)                 `{path, where}` of the cells whose squares are the tissue, None: the data's own
    areas(found, microns, bin, columns)    `{image: mm²}` of it, by SCIMAP Pro's `tl.cellDensity`

The area is the squares that hold a cell. Of T cells kept alone those are the squares with a T cell, and 370 PD-1+ T cells per
mm² read as 530 to 1,870 (2026-12-30). A subset chosen by what the cells are (their type, a cluster, a marker) is therefore
counted over the tissue it came from; one chosen by where they are (an image, a region, what passed quality) is a tissue of
its own.
"""

from __future__ import annotations

import functools

from plexora.plugins.scimap.server.adapter import RunError

#: The roles of a column that says what a cell is. A neighborhood says where.
_KINDS = ("labels", "clusters")


def _is_kind(column, roles, columns) -> bool:
    name = str(column)
    if roles.get(name) in _KINDS or name.endswith(" status") or name.startswith("celltypes with"):
        return True
    return columns.get(name) == "number"    # an amount of the cell: a marker, a size, a count


def _split(where, roles, columns) -> tuple:
    """`(whether some of `where` says what the cells are, the part that says where they are)`; the second is None when
    the two cannot be told apart."""
    from plexora.plugins.scimap.server import subsets

    if not where:
        return False, {}
    if not subsets.is_expression(where):
        kinds = {c for c in where if _is_kind(c, roles, columns)}
        return bool(kinds), {c: v for c, v in where.items() if c not in kinds}
    read = [t.split(":", 1)[1] if t.startswith("obs:") else None for t in subsets.reads(where)]
    said = [c is None or _is_kind(c, roles, columns) for c in read]
    return any(said), {} if all(said) else None


def around(document, work) -> dict | None:
    from plexora.plugins.scimap.server import notebooks, tools

    here = (work or {}).get("data_id")
    if not here or here == notebooks.MAIN:
        return None
    roles = tools.column_roles(document, work)
    columns = {str(c["name"]): c.get("kind") for c in work.get("columns") or ()}
    found = None
    while here and here != notebooks.MAIN:
        held = notebooks.data_object(document, here) or {}
        kinds, place = _split(held.get("where"), roles, columns)
        source = notebooks.data_object(document, held.get("source") or notebooks.MAIN) or {}
        if not kinds or place is None or not source.get("path"):
            break
        found = {"path": str(source["path"]), "where": place}
        if place:
            break
        here = held.get("source")
    return found


def areas(found, microns, bin_um, image, x, y) -> dict:
    import json
    import os

    return dict(_areas(found["path"], os.path.getmtime(found["path"]), json.dumps(found.get("where") or {}, sort_keys=True),
                       json.dumps(microns, sort_keys=True), float(bin_um), image, x, y))


@functools.lru_cache(maxsize=32)
def _areas(path, _written, where, microns, bin_um, image, x, y) -> tuple:
    import json

    import anndata
    import numpy as np
    import pandas as pd

    from plexora.plugins.scimap.server import results
    from plexora.plugins.scimap.server.adapter import scimappro

    where = json.loads(where)
    obs = pd.DataFrame({name: results.obs_column(path, name) for name in (image, x, y)})
    keep = np.ones(len(obs), dtype=bool)
    for column, rule in where.items():
        values = pd.Series(results.obs_column(path, column))
        rule = rule if isinstance(rule, dict) else {"in": rule}
        if rule.get("in"):
            keep &= values.astype(str).isin([str(v) for v in rule["in"]]).to_numpy()
        if rule.get("not"):
            keep &= ~values.astype(str).isin([str(v) for v in rule["not"]]).to_numpy()
        for side, passes in (("min", np.greater_equal), ("max", np.less_equal)):
            if rule.get(side) is not None:
                keep &= passes(pd.to_numeric(values, errors="coerce").to_numpy(float), float(rule[side]))
    obs = obs[keep].reset_index(drop=True)
    if not len(obs):
        raise RunError("invalid_input", "No cell of the tissue around these cells is left to measure its area by.")
    obs[image] = pd.Categorical(obs[image].astype(str))
    obs["any"] = pd.Categorical(["cell"] * len(obs))
    obs.index = [str(i) for i in range(len(obs))]
    adata = anndata.AnnData(obs=obs)
    scimappro().tl.cellDensity(adata, phenotype="any", imageId=image, xCoordinate=x, yCoordinate=y, micronsPerUnit=json.loads(microns),
                               binSize=bin_um, label="tissue", verbose=False, progress=False)
    held = adata.uns["tissue"]
    return tuple(held.groupby(image, observed=True)["tissueAreaMm2"].first().astype(float).rename(str).items())


__all__ = ["areas", "around"]
