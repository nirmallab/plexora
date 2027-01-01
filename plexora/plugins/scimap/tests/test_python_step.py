"""A Python script as a step (server/pystep.py): what it may leave, that what was in the data stays, that it is a step
like any other (versions, undo, outdated, removal), its packages, and what it cannot reach."""

from __future__ import annotations

import ast
import json
import os
import zipfile

import h5py
import numpy as np
import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

# The tests of this file share one dataset, and a script never writes over a column that is there: each test's names are
# its own.

from plexora import paths  # noqa: E402
from plexora.plugins.scimap.server import (  # noqa: E402
    agentsteps, export, notebooks, pyenvs, pystep, registry, results, store, tools, views)
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402,F401


def _work(world):
    return notebooks.work_of(store.load(world.id))


def _types(world):
    return next(c["name"] for c in _work(world)["columns"] if "B cell" in (c.get("categories") or []))


def _run(world, code, cell_id=None, **more):
    return agentsteps.analyze(world.id, None if cell_id else "python", {"code": code, **more}, cell_id=cell_id, confirm=True)


def _held(world, name):
    return results.obs_column(_work(world)["path"], name)


def _names(world):
    return {c["name"] for c in _work(world)["columns"]}


def _in_file(world, slot):
    with h5py.File(_work(world)["path"], "r") as root:
        return set(root[slot]) if slot in root else set()


def _state(world, cell_id):
    return {c["id"]: c["state"] for c in notebooks.view(world.id)["notebook"]["cells"]}[cell_id]


# -- what it leaves ---------------------------------------------------------------------------------


def test_columns_a_layer_an_embedding_tables_and_a_figure_in_one_step(world):
    column = _types(world)
    said = _run(world, (
        f'far = cells["x"] > cells["x"].median()\n'
        f'adata.obs["is_b"] = (adata.obs["{column}"] == "B cell") & far\n'
        'adata.obs["twice"] = cells["x"] * 2\n'
        'adata.layers["squared"] = np.asarray(adata.to_df()) ** 2\n'
        'adata.obsm["flat"] = cells[["x", "y"]].to_numpy()\n'
        'numbers = {"By image": cells.groupby("image", observed=True)["x"].mean(), "Whole": pd.DataFrame({"n": [len(cells)]})}\n'
        'plt.hist(cells["x"])\nprint("done", len(adata))'), title="All at once")
    assert said["status"] == "done" and said["name"] == "All at once", said
    assert said["made"]["in_the_data"] == ["column is_b", "column twice", "layer squared", "obsm flat"]
    assert said["printed"].startswith("done") and said["saved_as"] == "is_b"
    held = {c["name"]: c for c in _work(world)["columns"]}
    assert set(held["is_b"]["categories"]) == {"Yes", "No"} and held["twice"]["kind"] != "category"
    assert "squared" in _in_file(world, "layers") and "flat" in _in_file(world, "obsm")
    x = results.obs_column(_work(world)["path"], _work(world)["x_column"])
    wanted = (_held(world, column) == "B cell") & (x > np.median(x))
    assert ((_held(world, "is_b") == "Yes") == wanted).all()
    assert f"{int(wanted.sum()):,} cells are Yes" in said["result"]
    assert "image" in said["table"]["columns"] and {"Whole", "is_b", "twice"} <= set(said["other_tables"])
    assert any("did not check" in n for n in said["notes"])
    offered = {p["view"] for p in said["plots"]}
    assert "picture" in offered and offered & {"tissue", "overlay"} and "perimage" in offered
    for view, opts in (("picture", {}), ("tissue", {"made_column": "twice"}), ("perimage", {"made_group": "is_b"}),
                       ("spread", {"made_number": "twice"})):
        entry = notebooks.view_for(world.id, said["cell_id"], view, opts)
        assert not entry.get("error"), (view, opts, entry)
    data, _ = notebooks.figure_file(world.id, said["cell_id"], "picture", "png", view="picture")
    assert data.startswith(b"\x89PNG")
    assert "All at once" in export.report(store.load(world.id), _work(world))


def test_a_number_alone_is_mapped_and_shown_by_image(world):
    said = _run(world, 'adata.obs["alone"] = cells["x"] * 3\nadata.obs["alone_too"] = cells["y"]')
    offered = {p["view"] for p in said["plots"]}
    assert offered & {"tissue", "overlay"} and "spread" in offered and "perimage" not in offered, offered
    assert all(views.clean_opts({k: "x"}) == {k: "x"} for k in views.MADE)
    for view, control in (("tissue", "made_column"), ("spread", "made_number")):
        entry = notebooks.view_for(world.id, said["cell_id"], view, {control: "alone_too"})
        assert not entry.get("error") and "alone_too" in json.dumps(entry), entry


def test_scimap_pro_runs_in_a_script(world):
    column = _types(world)
    said = _run(world, f'sm.sc.rankFeatures(adata, groupBy="{column}", label="ranked")\nnumbers = pd.DataFrame({{"kept": ["ranked" in adata.uns]}})')
    assert said["status"] == "done" and "uns ranked" in said["made"]["in_the_data"], said
    assert "ranked" in _in_file(world, "uns")


def test_what_was_in_the_data_is_never_changed(world):
    column = _types(world)
    was, before = list(_held(world, column)), _in_file(world, "layers")
    said = _run(world, f'adata.obs["{column}"] = "x"\nadata.X = np.zeros(adata.shape)\nadata.obs["one"] = 1\n'
                       'adata = adata[:5].copy()')
    assert said["status"] == "done", said
    assert list(_held(world, column)) == was and _in_file(world, "layers") == before
    assert "one" in _names(world)
    told = " ".join(said["notes"])
    assert "make a Subset" in told and "Changed inside the step only" in told and column in told
    with h5py.File(_work(world)["path"], "r") as root:
        values = root["X"][()] if isinstance(root["X"], h5py.Dataset) else root["X"]["data"][()]
        assert np.any(values)


@pytest.mark.parametrize("code, says", [
    ("x = 1", "Nothing was left"),
    ('adata.obs["c"] = None', "blank for every cell"),
    ('adata.obs["c"] = ["c" + str(i) for i in range(len(adata))]', "different texts"),
    ('print("so far")\n\nadata.obs["c"] = cells["nope"]', "line 3"),
    ('print("so far")\nraise ValueError("no")', "so far"),
    ('adata.obs["a/b"] = 1', "cannot be a name"),
    ("import notthere_at_all", "packages")])
def test_a_script_that_fails_says_why_and_leaves_the_data_as_it_was(world, code, says):
    before = _names(world), open(_work(world)["path"], "rb").read()
    said = _run(world, code)
    assert said["status"] == "failed" and says in json.dumps(said), said
    assert (_names(world), open(_work(world)["path"], "rb").read()) == before


# -- a step like any other ---------------------------------------------------------------------------


def test_other_steps_read_every_column_it_makes_and_go_out_of_date_with_them(world):
    column = _types(world)
    code = 'adata.obs["first_other"] = cells["x"] > 50\nadata.obs["b_other"] = adata.obs["%s"] %s "B cell"'
    said = _run(world, code % (column, "=="))
    document = store.load(world.id)
    roles = tools.column_roles(document, _work(world))
    assert roles["b_other"] == roles["first_other"] == "custom"
    choices = tools.columns_for("labels", roles, _work(world))
    assert "b_other" in choices and tools.default_choice("labels", choices, roles, document) not in ("b_other", "first_other")
    only = agentsteps.analyze(world.id, "composition", {"source": column}, only={"b_other": ["Yes"]}, confirm=True)
    assert only["status"] == "done", only
    kept = next(d for d in store.load(world.id)["data"] if d.get("kind") == "subset")
    assert kept["n_cells"] == int((_held(world, column) == "B cell").sum())
    shares = agentsteps.analyze(world.id, "composition", {"source": "b_other"}, confirm=True)
    assert shares["status"] == "done"
    _run(world, code % (column, "!="), cell_id=said["cell_id"])
    assert _state(world, shares["cell_id"]) == "outdated"


def test_a_rerun_takes_out_what_it_no_longer_makes_and_a_version_brings_it_back(world):
    said = _run(world, 'adata.obs["mine_rerun"] = cells["x"] > 50\nadata.layers["was_rerun"] = adata.to_df().to_numpy()')
    was = list(_held(world, "mine_rerun"))
    again = _run(world, 'assert "mine_rerun" not in adata.obs\nadata.obs["other_rerun"] = cells["x"] > 50', cell_id=said["cell_id"])
    assert again["status"] == "done", again
    assert "other_rerun" in _names(world) and "mine_rerun" not in _names(world) and "was_rerun" not in _in_file(world, "layers")
    notebooks.make_current(world.id, said["cell_id"], 1)
    assert list(_held(world, "mine_rerun")) == was and "other_rerun" not in _names(world) and "was_rerun" in _in_file(world, "layers")
    notebooks.make_current(world.id, said["cell_id"], 2)
    assert "other_rerun" in _names(world) and "mine_rerun" not in _names(world)


def test_a_step_that_only_makes_a_table_keeps_its_versions_too(world):
    said = _run(world, 'numbers = pd.DataFrame({"n": [1]})')
    assert said["status"] == "done" and said["table"]["rows"] == [[1]] and "saved_as" not in said, said
    _run(world, 'numbers = pd.DataFrame({"n": [2]})', cell_id=said["cell_id"])
    notebooks.make_current(world.id, said["cell_id"], 1)
    assert notebooks.summary(world.id, said["cell_id"])["table"]["rows"] == [[1]]


def test_deleting_the_step_with_its_result_takes_all_of_it_out(world):
    from plexora.plugins.scimap.server import runner

    said = _run(world, 'adata.obs["mine_gone"] = 1\nadata.obs["also_gone"] = 2\nadata.obsm["flat_gone"] = cells[["x", "y"]].to_numpy()')
    notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": said["cell_id"], "drop_column": True}])
    for job in [j for j in runner._jobs.values() if j.notebook_id == world.id]:  # noqa: SLF001
        runner.wait(job.id, 60)
    assert not {"mine_gone", "also_gone"} & _names(world) and "flat_gone" not in _in_file(world, "obsm")


def test_it_goes_out_of_date_with_what_it_reads(world):
    column = _types(world)
    first = _run(world, f'adata.obs["a_reads"] = adata.obs["{column}"] == "B cell"')
    second = _run(world, 'adata.obs["b_reads"] = adata.obs.a_reads == "Yes"')
    assert second["status"] == "done", second
    _run(world, f'adata.obs["a_reads"] = adata.obs["{column}"] != "B cell"', cell_id=first["cell_id"])
    assert _state(world, second["cell_id"]) == "outdated"


# -- what it cannot reach ------------------------------------------------------------------------------


@pytest.mark.parametrize("code, says", [
    ("import requests", "no internet"), ("import subprocess", "no other programs"), ("from urllib import request", "no internet"),
    ("import ctypes", "libraries"), ("import biocognia", "data only"), ("print(sm.license.status())", "data only"),
    ("x = ", "Line 1")])
def test_it_is_said_before_it_runs(code, says):
    with pytest.raises(ValueError, match=says):
        pystep.check(code)


def test_the_process_is_shut_to_files_programs_and_the_internet(world, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("hidden")
    (pystep.files_of(world.id) / "given.csv").write_text("a\n7\n")
    said = _run(world, (
        'import os, importlib\n'
        'def tried(what):\n'
        '    try:\n        what(); return "got through"\n'
        '    except Exception as e:\n        return type(e).__name__\n'
        f'print("read", tried(lambda: open({str(secret)!r}).read()))\n'
        f'print("write", tried(lambda: open({str(tmp_path / "new.txt")!r}, "w")))\n'
        f'print("data", tried(lambda: open({_work(world)["path"]!r}, "r+b")))\n'
        'print("program", tried(lambda: os.system("true") and None))\n'
        'net = importlib.import_module("sock" + "et")\n'
        'print("web", tried(lambda: net.create_connection(("127.0.0.1", 9), 1)))\n'
        'print("files", int(pd.read_csv(files / "given.csv")["a"][0]))'))
    told = dict(line.split(" ", 1) for line in said["printed"].splitlines())
    assert told.pop("files") == "7"
    assert set(told) == {"read", "write", "data", "program", "web"} and "got through" not in told.values(), told
    assert not (tmp_path / "new.txt").exists()


def test_the_website_says_where_it_runs(world, monkeypatch):
    from plexora import _work as work

    monkeypatch.setattr(work, "mode", lambda: "cooperative")
    with pytest.raises(ValueError, match="on your computer"):
        pystep.plan({"code": "x = 1"}, _work(world), store.load(world.id), None)


# -- packages --------------------------------------------------------------------------------------------


def test_packages_are_names_and_versions_only():
    assert pyenvs.named("scvelo igraph==0.11, numpy>=2,<3") == ["scvelo", "igraph==0.11", "numpy>=2,<3"]
    assert pyenvs.named(["squidpy[extra]", " scvelo "]) == ["squidpy[extra]", "scvelo"]
    for bad in ("--index-url=http://x", "git+https://x/y", "../here", "a@http://x", "/tmp/x.whl", "x;rm"):
        with pytest.raises(ValueError):
            pyenvs.named([bad])


def _wheel(folder, name, body):
    """A package as an index serves it, ready to use."""
    at = folder / f"{name}-1.0-py3-none-any.whl"
    with zipfile.ZipFile(at, "w") as z:
        z.writestr(f"{name}.py", body)
        z.writestr(f"{name}-1.0.dist-info/METADATA", f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n")
        z.writestr(f"{name}-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(f"{name}-1.0.dist-info/RECORD", "")


def test_a_package_is_installed_for_the_step_alone(world, tmp_path, monkeypatch):
    _wheel(tmp_path, "tinypackage", "def seven():\n    return 7\n")
    monkeypatch.setenv("PIP_NO_INDEX", "1")
    monkeypatch.setenv("PIP_FIND_LINKS", str(tmp_path))
    said = _run(world, 'import tinypackage\nadata.obs["seven"] = tinypackage.seven()', packages="tinypackage")
    assert said["status"] == "done", said
    assert said["made"]["installed"] == {"tinypackage": "1.0"} and set(_held(world, "seven")) == {7}
    assert str(pyenvs.folder(["tinypackage"])).startswith(str(paths.data_root()))
    with pytest.raises(ImportError):
        __import__("tinypackage")
    assert "tinypackage==1.0" in export.script(store.load(world.id), _work(world))
    # The same packages again are not installed again.
    stamp = os.stat(pyenvs.folder(["tinypackage"])).st_mtime_ns
    _run(world, 'import tinypackage\nadata.obs["eight"] = tinypackage.seven() + 1', packages=["tinypackage"])
    assert os.stat(pyenvs.folder(["tinypackage"])).st_mtime_ns == stamp
    lost = _run(world, "x = 1", packages="nosuchpackage")
    assert lost["status"] == "failed" and "nosuchpackage" in json.dumps(lost), lost


# -- where it is written down ---------------------------------------------------------------------------


def test_the_exported_script_makes_the_same_columns(world):
    column = _types(world)
    _run(world, f'adata.obs["b_exported"] = cells["{column}"] == "B cell"\nadata.obs["double_exported"] = cells["x"] * 2')
    document, work = store.load(world.id), _work(world)
    cell = document["cells"][-1]
    lines = pystep.script(cell["run"]["effective"], work, {})
    ast.parse("\n".join(lines))
    import anndata as ad
    import pandas as pd

    adata = ad.read_h5ad(work["path"])
    was = list(adata.obs["b_exported"].astype(str))
    del adata.obs["b_exported"], adata.obs["double_exported"]
    exec("\n".join(lines), {"adata": adata, "pd": pd, "ROOT": __import__("pathlib").Path(".")})  # noqa: S102
    assert list(adata.obs["b_exported"].astype(str)) == was and "double_exported" in adata.obs


def test_the_example_runs_on_any_data(world):
    said = _run(world, pystep.EXAMPLE)
    assert said["status"] == "done" and "cells_near" in _names(world), said


def test_the_assistant_is_told_what_the_script_is_given():
    record = json.dumps(registry.record("python"))
    for word in ("adata", "cells", "blocks", "packages", "Subset"):
        assert word in record
