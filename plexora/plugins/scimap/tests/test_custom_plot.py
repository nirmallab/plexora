"""A plot drawn by code, as a step (server/plotstep.py): what its code is given, what it cannot do, that it runs once
and is kept with its version, and that it goes out of date and into the exported script like any other step."""

from __future__ import annotations

import ast
import json

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, export, notebooks, plotstep, registry, store  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402,F401


def _column(world):
    return next(c["name"] for c in notebooks.work_of(store.load(world.id))["columns"]
                if "B cell" in (c.get("categories") or []))


def _code(column):
    return (f'counts = cells.groupby(["image", "{column}"], observed=True).size().unstack()\n'
            f'counts.plot.barh(stacked=True, color=colors["{column}"])\n'
            'plt.xlabel("Cells")\n'
            'numbers = counts')


# -- the step ---------------------------------------------------------------------------------------


def test_it_draws_keeps_its_picture_and_hands_back_its_numbers(world):
    column = _column(world)
    said = agentsteps.analyze(world.id, "custom_plot", {"title": "Cells per image", "code": _code(column)}, confirm=True)
    assert said["status"] == "done" and said["name"] == "Cells per image"
    assert "B cell" in said["table"]["columns"] and said["table"]["rows"]
    view = notebooks.view(world.id)["notebook"]["cells"][-1]
    assert view["named"] == "Cells per image" and view["state"] == "done"
    shown = notebooks.figures_for(world.id, said["cell_id"])
    assert shown["figures"][0]["image"].startswith("data:image/png;base64,") and shown["figures"][0]["title"] == "Cells per image"
    for fmt, head in (("png", b"\x89PNG"), ("svg", b"<?xml"), ("pdf", b"%PDF")):
        data, name = notebooks.figure_file(world.id, said["cell_id"], "picture", fmt, view="picture")
        assert data.startswith(head) and name == f"cells_per_image.{fmt}"
    # It says what it is: a description nobody checked.
    assert any("did not check" in n for n in said["notes"])


def test_only_what_the_code_names_is_read_and_another_steps_table_can_be(world):
    column = _column(world)
    pairs = agentsteps.analyze(world.id, "interaction", {}, confirm=True)
    marker = notebooks.work_of(store.load(world.id))["markers"][0]
    said = agentsteps.analyze(world.id, "custom_plot", {"code": (
        f't = tables["{pairs["cell_id"]}"]\nprint(len(t) > 0, sorted(c for c in cells.columns))\n'
        f'cells.boxplot(column="{marker}", by="{column}")')}, confirm=True)
    assert said["printed"].startswith("True") and marker in said["printed"]
    eff = next(c for c in store.load(world.id)["cells"] if c["id"] == said["cell_id"])["run"]["effective"]
    assert eff["markers"] == [marker] and eff["columns"] == [column] and eff["steps"] == [pairs["cell_id"]]


def test_new_code_is_a_new_version_and_the_earlier_picture_comes_back_without_running(world, monkeypatch):
    column = _column(world)
    first = agentsteps.analyze(world.id, "custom_plot", {"title": "One", "code": _code(column)}, confirm=True)
    before = notebooks.figures_for(world.id, first["cell_id"])["figures"][0]["image"]
    agentsteps.analyze(world.id, None, {"code": _code(column) + '\nplt.title("Again")'}, cell_id=first["cell_id"], confirm=True)
    after = notebooks.figures_for(world.id, first["cell_id"])["figures"][0]["image"]
    assert after != before and len(store.load(world.id)["cells"]) == 2
    rows = notebooks.history(world.id, first["cell_id"])
    rows = rows["versions"] if isinstance(rows, dict) else rows
    assert next(r for r in rows if r["version"] == 2)["change"] == "Code changed" and all(r["restorable"] for r in rows)
    monkeypatch.setattr(plotstep, "draw", lambda *a, **k: pytest.fail("a kept picture is never drawn again"))
    agentsteps.change(world.id, first["cell_id"], "version", version=1)
    assert notebooks.figures_for(world.id, first["cell_id"])["figures"][0]["image"] == before


def test_it_goes_out_of_date_with_the_column_it_reads(world):
    typed = agentsteps.analyze(world.id, "cluster", {"method": "kmeans", "k": 3}, confirm=True)
    label = typed["saved_as"]
    said = agentsteps.analyze(world.id, "custom_plot", {"code": f'cells["{label}"].value_counts().plot.bar()'}, confirm=True)
    agentsteps.analyze(world.id, None, {"k": 4}, cell_id=typed["cell_id"], confirm=True)
    cell = next(c for c in notebooks.view(world.id)["notebook"]["cells"] if c["id"] == said["cell_id"])
    assert cell["state"] == "outdated", cell["state"]


def test_an_error_names_its_line_and_fails_the_step(world):
    said = agentsteps.analyze(world.id, "custom_plot", {"code": 'plt.plot([1, 2])\ncells["nope"].sum()'}, confirm=True)
    assert said["status"] == "failed" and "Line 2" in json.dumps(said) and "nope" in json.dumps(said), said
    # Corrected where it stands: no second step.
    again = agentsteps.analyze(world.id, None, {"code": "plt.plot([1, 2])"}, cell_id=said["cell_id"], confirm=True)
    assert again["status"] == "done" and len(store.load(world.id)["cells"]) == 2


def test_the_exported_script_carries_the_code(world):
    column = _column(world)
    agentsteps.analyze(world.id, "custom_plot", {"title": "Cells per image", "code": _code(column)}, confirm=True)
    document = store.load(world.id)
    text = export.script(document, notebooks.work_of(document))
    ast.parse(text)
    assert "Cells per image" in text and "counts.plot.barh" in text and "cells_per_image.png" in text
    assert export.report(document, notebooks.work_of(document))


def test_the_assistant_is_told_what_the_code_is_given():
    assert registry.problems() == []
    said = registry.record("custom_plot")
    code = next(p for p in said["parameters"] if p["name"] == "code")
    assert "tables" in code["help"] and "numbers" in code["help"] and code["takes"] == "Python code, as text"
    assert "custom_plot: " in registry.index()


# -- the fences ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", [
    "open('/etc/hosts')", "import os", "import subprocess", "plt.os.system('ls')", "().__class__", "eval('1')",
    "pd.read_csv('/etc/hosts')", "cells.to_csv('/tmp/x.csv')", "np.fromfile('/etc/hosts')", "plt.savefig('/tmp/x.png')",
    "from numpy import ctypeslib", "class A: pass", "getattr(np, 'x')", "", "x = = 1"])
def test_code_that_reaches_out_is_refused_before_it_runs(code):
    with pytest.raises(ValueError):
        plotstep.check(code)


def test_a_plot_written_for_the_whole_data_is_told_what_it_is_given():
    """`adata` is a script's, and a plot's code met a bare NameError (2026-12-30)."""
    with pytest.raises(ValueError, match="Line 2: .*`cells`.*not adata"):
        plotstep.check("a = 1\nplt.hist(adata.obs['x'])")
    plotstep.check("adata = cells\nplt.hist(adata['x'])")


@pytest.fixture(scope="module")
def cells():
    rng = np.random.default_rng(0)
    return pd.DataFrame({"image": pd.Categorical(["a", "b"] * 500), "x": rng.random(1000), "y": rng.random(1000)})


@pytest.mark.parametrize("code", [
    "np.load('/etc/hosts')", "np.lib.npyio.DataSource('/tmp').open('http://127.0.0.1:9/x')",
    "plt.figure().canvas.print_png('/tmp/plexora_fence_test.png')",
    "from sklearn.datasets import fetch_openml\nfetch_openml(name='iris')", "from matplotlib import cbook\ncbook.get_sample_data('/etc/hosts')"])
def test_what_gets_past_the_reading_is_stopped_where_it_runs(cells, tmp_path, code):
    plotstep.check(code)
    with pytest.raises(ValueError, match="no files|no programs"):
        plotstep.draw(code, cells, {}, {}, [], "µm", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_it_is_told_no_secret_and_ends_when_it_takes_too_long(cells, tmp_path, monkeypatch):
    monkeypatch.setenv("SOME_API_KEY", "secret")
    assert "SOME_API_KEY" not in json.dumps(plotstep._environment("x"))  # noqa: SLF001
    with pytest.raises(ValueError, match="was stopped"):
        plotstep.draw("while True:\n    pass", cells, {}, {}, [], "µm", tmp_path / "out", seconds=3)


def test_a_large_scatter_is_a_picture_inside_the_pdf(cells, tmp_path):
    many = pd.concat([cells] * 20, ignore_index=True)
    plotstep.draw("plt.scatter(cells['x'], cells['y'], s=1)", many, {}, {}, [], "µm", tmp_path / "out")
    assert (tmp_path / "out" / "plot.pdf").stat().st_size < 2_000_000
    with pytest.raises(ValueError, match="nothing was drawn"):
        plotstep.draw("x = 1", cells, {}, {}, [], "µm", tmp_path / "none")
