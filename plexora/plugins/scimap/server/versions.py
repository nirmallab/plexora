"""A step's versions on disk: what each run asked for, and the result of a run
a newer one replaced.

Every run of a step is a version (its record is in the notebook's database).
Its folder, `<notebook>/<NN-step>/v<N>/`, always holds `params.json` -- the
settings and the exact call -- and, once a newer run of the step overwrites
its result in the working file, the result itself:

    elements.h5       every element it wrote, copied as stored: obs columns,
                      obsm, obsp graphs, layers, uns tables and records
    manifest.json     which elements those are, the cells they belong to, and
                      Scimap Pro's ledger entry for the label -- or, when the
                      file no longer held what the run wrote, `restorable:
                      false` and why (nothing is copied then)

Versions kept before (`results.parquet` + `uns.h5`) are still put back.

Nothing is copied twice: the working file holds the current version's result,
and only a replaced one is written out. "Make current" writes a saved version
back into the working file -- the ledger entry too, so Scimap Pro's own cache
sees exactly the result it recorded and reports a rerun of it as identical.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

MANIFEST = "manifest.json"
PARAMS = "params.json"
PARQUET = "results.parquet"
UNS = "uns.h5"
ELEMENTS = "elements.h5"


def step_folder(notebook_dir: Path, cell: dict, position: int) -> str:
    """`NN-step`, named once (on the step's first run) and kept: moving a step
    does not rename its folder."""
    if cell.get("folder"):
        return cell["folder"]
    from plexora.plugins.scimap.server import store, tools

    name = store.slug(tools.TOOLS.get(cell["tool"], {}).get("name") or cell["tool"], "step")
    base, i = f"{position + 1:02d}-{name}", 2
    candidate = base
    while (Path(notebook_dir) / candidate).exists():
        candidate, i = f"{base}-{i}", i + 1
    return candidate


def version_dir(notebook_dir: Path, folder: str, version: int) -> Path:
    return Path(notebook_dir) / folder / f"v{int(version)}"


def write_params(dest: Path, run: dict) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    body = {k: run.get(k) for k in ("version", "parent", "tool", "params", "effective",
                                    "started_at", "software", "licence")}
    (dest / PARAMS).write_text(json.dumps(body, indent=1, default=str))


def is_saved(dest: Path) -> bool:
    """Whether `dest` holds a result that can be put back."""
    manifest = _manifest(dest)
    return manifest is not None and manifest.get("restorable", True) is not False


def refused(dest: Path) -> str | None:
    """Why a version's result was not kept (ARCHITECT-R4-06), or None."""
    manifest = _manifest(dest)
    if manifest is not None and manifest.get("restorable") is False:
        return manifest.get("reason") or "Its result was changed before it could be kept."
    return None


def refuse(dest: Path, label, reason) -> None:
    """Record that a version's result is not restorable, and copy nothing."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    (dest / MANIFEST).write_text(json.dumps({"label": label, "restorable": False, "reason": reason}, indent=1))


def _manifest(dest) -> dict | None:
    try:
        return json.loads((Path(dest) / MANIFEST).read_text())
    except (OSError, ValueError):
        return None


def size(dest: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(dest):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


#: Kinds a version keeps, as `kind:name` specs (the ledger's spelling; `layer`
#: and the bridge's `layers` are the same).
_KINDS = {"obs": "obs", "obsm": "obsm", "obsp": "obsp", "uns": "uns", "layer": "layers", "layers": "layers",
          "varm": "varm"}

#: Records every SCIMAP Pro call keeps in passing; the ledger is kept on its own.
_PASSING = ("uns:scimappro", "uns:spatialbridge", "uns:plexora_analysis")

#: A version larger than this is not kept (`PLEXORA_KEEP_LIMIT_GB`).
KEEP_LIMIT_GB = 8.0


def element_of(spec) -> str | None:
    """A spec's path in the h5ad: `obs:x` -> `obs/x`, `layer:log` -> `layers/log`,
    `layer:X` and `X` -> `X`. None for anything a version does not keep."""
    text = str(spec or "").lstrip("~")
    if text == "X":
        return "X"
    kind, _, name = text.partition(":")
    if kind in ("layer", "layers") and name == "X":
        return "X"
    kind = _KINDS.get(kind)
    if not kind or not name or "{" in name or f"{kind}:{name}" in _PASSING:
        return None
    return f"{kind}/{name}"


def section_of(spec) -> str | None:
    """A spec in the bridge's spelling (`layers:log`, `X`)."""
    element = element_of(spec)
    return None if element is None else element.replace("/", ":", 1)


def spec_of(section) -> str:
    """A bridge section as a spec `drop_elements` takes."""
    return str(section)


def sections_of(dest) -> list:
    """The bridge sections putting `dest` back writes."""
    manifest = _manifest(dest) or {}
    if manifest.get("format") == 2:
        return [e.replace("/", ":", 1) for e in manifest.get("elements") or []]
    return ([f"obs:{n}" for n in manifest.get("obs") or []] + [f"obsm:{n}" for n in manifest.get("obsm") or {}]
            + [f"uns:{n}" for n in manifest.get("uns") or []])


def specs_of(run: dict) -> list:
    """The elements a run's result is: what its ledger named, what the
    bridge saw it write (layers and graphs included, ARCHITECTURE-05), plus
    the `_params`/`_samples` records Scimap Pro keeps beside a label."""
    label = (run.get("effective") or {}).get("label")
    specs = [s for s in run.get("outputs") or [] if isinstance(s, str) and not s.startswith("~")]
    lin = run.get("lineage") or {}
    for token in lin.get("writes") or [] if lin.get("recorded") else []:
        slot, name = token.get("slot"), token.get("name")
        specs.append("X" if slot == "X" else f"{slot}:{name}")
    if label and (run.get("effective") or {}).get("key"):
        specs += [f"uns:{label}_params", f"uns:{label}_samples"]
        eff = run.get("effective") or {}
        if eff.get("key") == "sp.spatialDistance" and (eff.get("kwargs") or {}).get("nPerms"):
            specs.append(f"uns:{label}_null")  # the label-shuffle expectation (A7)
    return [s for s in dict.fromkeys(specs) if element_of(s) is not None]


def _index(root):
    import anndata.io as aio

    obs = root["obs"]
    name = obs.attrs.get("_index", "_index")
    if isinstance(name, bytes):
        name = name.decode()
    return [str(v) for v in aio.read_elem(obs[name])]


def _fingerprint(names) -> str:
    digest = hashlib.sha1()
    for name in names:
        digest.update(name.encode())
        digest.update(b"\0")
    return digest.hexdigest()


def _ledger(root) -> dict:
    import anndata.io as aio

    if "uns" not in root or "scimappro" not in root["uns"] or "results" not in root["uns/scimappro"]:
        return {}
    try:
        value = aio.read_elem(root["uns/scimappro/results"])
        return json.loads(value) if isinstance(value, str) else {}
    except Exception:  # noqa: BLE001 -- an unreadable ledger is an empty one
        return {}


def _bytes_of(node) -> int:
    import h5py

    if isinstance(node, h5py.Dataset):
        try:
            return int(node.id.get_storage_size())
        except Exception:  # noqa: BLE001
            return int(node.nbytes)
    return sum(_bytes_of(node[k]) for k in node)


def _limit() -> float:
    try:
        return float(os.environ.get("PLEXORA_KEEP_LIMIT_GB") or KEEP_LIMIT_GB)
    except ValueError:
        return KEEP_LIMIT_GB


def save(path, specs, label, dest: Path) -> dict:
    """Copy one result out of the working file into `dest`: every element as
    it is stored (obs columns, obsm, obsp graphs, layers, uns), byte for
    byte, so putting it back restores the same content stamps. Returns
    `{saved: [specs], bytes, missing}`; elements no longer in the file are
    listed under `missing`. A result above the keep limit is refused."""
    import h5py

    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with h5py.File(str(path), "r") as root:
        names = _index(root)
        elements, missing = [], []
        for spec in specs:
            element = element_of(spec)
            if element is None or element in elements:
                continue
            (elements if element in root else missing).append(element if element in root else spec)
        total = sum(_bytes_of(root[e]) for e in elements)
        if total > _limit() * 1e9:
            refuse(dest, label, f"Its result ({total / 1e9:.1f} GB) is larger than the keep limit.")
            return {"saved": [], "bytes": 0, "missing": missing, "refused": True}
        ledger = _ledger(root).get(label) if label else None
        if elements:
            with h5py.File(str(dest / ELEMENTS), "w") as out:
                for element in elements:
                    group, _, name = element.rpartition("/")
                    root.copy(root[element], out.require_group(group) if group else out, name=name)
    manifest = {"format": 2, "label": label, "elements": elements, "missing": missing, "ledger": ledger,
                "n_obs": len(names), "cells": _fingerprint(names)}
    (dest / MANIFEST).write_text(json.dumps(manifest, indent=1, default=str))
    return {"saved": [e.replace("/", ":", 1) for e in elements], "bytes": size(dest), "missing": missing}


class Mismatch(ValueError):
    """The saved result belongs to other cells (the data was prepared again)."""


def _put_ledger(root, manifest):
    import anndata.io as aio

    label, entry = manifest.get("label"), manifest.get("ledger")
    if label and entry and "uns" in root and "scimappro" in root["uns"]:
        ledger = _ledger(root)
        ledger[label] = entry
        group = root["uns/scimappro"]
        if "results" in group:
            del group["results"]
        aio.write_elem(group, "results", json.dumps(ledger))


def restore(path, dest: Path) -> list:
    """Write a saved result back into the working file, replacing what is
    there under the same names. Returns the elements written (as specs)."""
    import h5py

    dest = Path(dest)
    manifest = _manifest(dest)
    if manifest is None or manifest.get("restorable") is False:
        raise Mismatch(refused(dest) or "This version's result is not kept.")
    if manifest.get("format") != 2:
        return _restore_v1(path, dest, manifest)
    written = []
    with h5py.File(str(path), "r+") as root:
        names = _index(root)
        if len(names) != manifest["n_obs"] or _fingerprint(names) != manifest["cells"]:
            raise Mismatch("This version was computed on cells the working file no longer holds "
                           "(the data was prepared again). Run it again instead.")
        obs = root["obs"]
        order = [c.decode() if isinstance(c, bytes) else str(c) for c in obs.attrs.get("column-order", [])]
        if manifest.get("elements"):
            with h5py.File(str(dest / ELEMENTS), "r") as saved:
                for element in manifest["elements"]:
                    group, _, name = element.rpartition("/")
                    parent = root.require_group(group) if group else root
                    if name in parent:
                        del parent[name]
                    saved.copy(saved[element], parent, name=name)
                    if group == "obs" and name not in order:
                        order.append(name)
                    written.append(element.replace("/", ":", 1))
        obs.attrs["column-order"] = order
        _put_ledger(root, manifest)
    return written


def _restore_v1(path, dest, manifest) -> list:
    """A version kept before elements were copied as stored (results.parquet)."""
    import anndata.io as aio
    import h5py
    import pandas as pd

    table = pd.read_parquet(dest / PARQUET) if (dest / PARQUET).is_file() else None
    written = []
    with h5py.File(str(path), "r+") as root:
        names = _index(root)
        if len(names) != manifest["n_obs"] or _fingerprint(names) != manifest["cells"]:
            raise Mismatch("This version was computed on cells the working file no longer holds "
                           "(the data was prepared again). Run it again instead.")
        obs = root["obs"]
        order = [c.decode() if isinstance(c, bytes) else str(c) for c in obs.attrs.get("column-order", [])]
        for name in manifest.get("obs") or []:
            values = table[name]
            values = values.array if isinstance(values.dtype, pd.CategoricalDtype) else values.to_numpy()
            if name in obs:
                del obs[name]
            aio.write_elem(obs, name, values)
            if name not in order:
                order.append(name)
            written.append(f"obs:{name}")
        obs.attrs["column-order"] = order
        for name, width in (manifest.get("obsm") or {}).items():
            values = table[[f"{name}__{i}" for i in range(int(width))]].to_numpy()
            group = root.require_group("obsm")
            if name in group:
                del group[name]
            aio.write_elem(group, name, values)
            written.append(f"obsm:{name}")
        if manifest.get("uns"):
            uns = root.require_group("uns")
            with h5py.File(str(dest / UNS), "r") as saved:
                for name in manifest["uns"]:
                    if name in uns:
                        del uns[name]
                    aio.write_elem(uns, name, aio.read_elem(saved[name]))
                    written.append(f"uns:{name}")
        _put_ledger(root, manifest)
    return written


def labels(path, dest: Path | None, label):
    """One categorical result as an array in the working file's cell order:
    from a saved version when `dest` holds one (None if it belongs to other
    cells), else from the working file."""
    import anndata.io as aio
    import h5py
    import numpy as np
    import pandas as pd

    with h5py.File(str(path), "r") as root:
        manifest = _manifest(dest) if dest is not None else None
        if manifest is not None and manifest.get("format") == 2:
            if _fingerprint(_index(root)) != manifest.get("cells") or f"obs/{label}" not in manifest["elements"]:
                return None
            with h5py.File(str(Path(dest) / ELEMENTS), "r") as saved:
                return np.asarray(pd.Series(aio.read_elem(saved["obs"][label])).astype(str))
        if dest is not None and (Path(dest) / PARQUET).is_file():
            if _fingerprint(_index(root)) != (manifest or {}).get("cells"):
                return None
            table = pd.read_parquet(Path(dest) / PARQUET, columns=[label])
            return table[label].astype(str).to_numpy()
        if label not in root["obs"]:
            return None
        return np.asarray(pd.Series(aio.read_elem(root["obs"][label])).astype(str))


def remove(dest: Path) -> None:
    shutil.rmtree(dest, ignore_errors=True)
