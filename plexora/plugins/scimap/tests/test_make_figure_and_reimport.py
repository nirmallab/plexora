"""Two owner reports of 2026-12-06.

* The final card's "Make a figure" did nothing: it read `ws.figures(...)` as a
  list, but the figures route answers `{run_id, catalogue, figures: [...]}`, so
  it always fell back to scrolling to the step. It now opens the figure menu of
  the first finding whose step drew a plot, or says there is none.
* Importing the same tables again after deleting the notebook "and its data"
  got a new name ("pca 2", "pca 3"...): the delete removed the working file
  only, and the dataset and the projects the import made (each a copy of a
  table) stayed in the library, holding the names. Delete with data now removes
  them too, unless a notebook left uses them; the person's own tables are never
  touched, and an import goes back into an empty dataset of its name.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

import plexora
from plexora import api, paths
from plexora.plugins.scimap.server import context as ctx, notebooks, store
from plexora.server import plugins as plugin_registry
from tests.helpers import use_data_root

STATIC = Path(__file__).resolve().parents[1] / "static"


# -- Make a figure --------------------------------------------------------------------------------------------

_FIGURE = r"""
const state = (word) => ({ word });
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, iconButton() {} }, ScimapApi: {},
                  ScimapKit: { STATES: { done: state("Done"), outdated: state("Out of date"), running: state("Running"),
                                         failed: state("Needs fixing") } },
                  ScimapCells: { shownRun: (cell) => cell.run || null } };
require("vm").runInThisContext(require("fs").readFileSync(process.argv[1], "utf8"));
const figureOf = window.ScimapWorkflow.figureOf;
const bodies = {
    // The figures route's body, as GET .../cells/<id>/figures answers it.
    k: { run_id: "r_k", catalogue: { views: [{ id: "heatmap", name: "Heatmap" }] },
         figures: [{ name: "heatmap", view: "heatmap", opts: { top: 5 }, title: "z-score of the group mean" }] },
    n: { run_id: "r_n", catalogue: { views: [] }, figures: [] },
    e: { run_id: "r_e", catalogue: { views: [] }, figures: [{ name: "bars", view: "bars", error: "could not draw" }] },
};
const said = [];
const ws = (failing) => ({
    figures: async (id) => { if (failing === id) throw new Error("drawing failed"); return bodies[id]; },
    refusal: (err, where) => said.push([err.message, where.cell]),
});
const cell = (id) => ({ id, run: { run_id: "r_" + id } });
(async () => {
    const out = {};
    out.first = await figureOf(ws(), [cell("n"), cell("e"), cell("k")]);
    out.none = await figureOf(ws(), [cell("n"), cell("e"), null, { id: "x" }]);
    out.refused = await figureOf(ws("n"), [cell("n"), cell("k")]);
    out.said = said;
    process.stdout.write(JSON.stringify(out));
})();
"""


def _node(script, *args):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    done = subprocess.run([node, "-e", script, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def test_make_a_figure_finds_the_first_step_that_drew_a_plot():
    got = _node(_FIGURE, str(STATIC / "scimapWorkflow.js"))
    # A step with no plot and one whose plot failed are passed over; the entry is what a plot's own
    # download button hands ws.figureMenu, titled by its view's name.
    assert got["first"] == {"cell": {"id": "k", "run": {"run_id": "r_k"}},
                            "entry": {"name": "heatmap", "view": "heatmap", "opts": {"top": 5}, "title": "Heatmap"}}
    assert got["none"] is None
    # A step whose figures cannot be read is said where it happened, and nothing else opens.
    assert got["refused"] == {"refused": True} and got["said"] == [["drawing failed", "n"]]


def test_the_final_card_opens_the_figure_menu_or_says_there_is_none():
    flow = (STATIC / "scimapWorkflow.js").read_text(encoding="utf-8")
    final = flow[flow.index("function finalCard(ws)"):flow.index("// -- D6")]
    figure = final[final.index("figure: async (anchor)"):final.index("export: () =>")]
    assert "figureOf(ws, f.sentences.filter((s) => s.kind === \"computed\")" in figure
    assert "ws.figureMenu(anchor, found.cell, found.entry)" in figure
    assert "ws.toast(" in figure and "ws.focusCell" not in figure
    # The menu it opens is the plot's own: the three files and Send to Figure Builder.
    ws = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    menu = ws[ws.index("figureMenu(anchor, cell, entry) {"):ws.index("async figureBlob(")]
    assert "this.sendToFigure(anchor, cell, entry)" in menu
    # The figures route's body carries the list under `figures` (what sendToFigure reads too).
    assert "picked = ((figs && figs.figures) || []).find((f) => !f.error);" in ws


# -- import, delete with data, import again -------------------------------------------------------------------

def _write(path, n=120, seed=0):
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame({"CellID": np.arange(1, n + 1), "X_centroid": rng.uniform(0, 500, n),
                          "Y_centroid": rng.uniform(0, 500, n), "CD3": rng.lognormal(6, 0.6, n)})
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    use_data_root(monkeypatch, tmp_path / "library")
    if plugin_registry.find(plexora.app, "scimap") is None:  # pragma: no cover
        pytest.skip("scimap is not installed")
    return plexora.app.test_client()


def _import(client, folder):
    body = client.post("/plugins/scimap/api/tables",
                       json={"paths": [str(p) for p in sorted(folder.glob("*.csv"))], "dataset": folder.name}).get_json()
    assert body.get("success"), body
    dataset = next(d for d in api.list_datasets() if d["id"] == body["dataset_id"])
    return body["notebook_id"], dataset


def _working(notebook_id, folder, name):
    """A working file in the results folder, as Prepare writes it."""
    path = folder / ctx.RESULTS_DIRNAME / f"{name}.h5ad"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0" * 4096)

    def change(doc):
        doc["working"] = {"path": str(path), "file": path.name, "mode": "concatenate"}
        doc["results_dir"] = str(path.parent)
    store.mutate(notebook_id, change)
    return path


def _sources(folder):
    return sorted((p.name, p.stat().st_size) for p in folder.glob("*.csv"))


def test_deleting_with_data_then_importing_again_keeps_the_name(client, tmp_path):
    folder = tmp_path / "pca"
    for i, name in enumerate(("LSP1", "LSP2")):
        _write(folder / f"{name}.csv", seed=i)
    before = _sources(folder)
    nb, dataset = _import(client, folder)
    assert dataset["name"] == "pca" and sorted(dataset["projects"]) == ["LSP1", "LSP2"]
    work = _working(nb, folder, "pca")
    copies = [Path(paths.project_state_dir(p)) for p in dataset["projects"]]
    assert all(c.is_dir() for c in copies)

    plan = client.get(f"/plugins/scimap/api/notebooks/{nb}/delete_plan").get_json()
    assert [f["name"] for f in plan["files"]] == ["pca.h5ad"]
    assert plan["library"]["dataset"]["name"] == "pca" and sorted(plan["library"]["projects"]) == ["LSP1", "LSP2"]
    assert plan["library"]["size"] > 0 and plan["library"]["source"] == str(folder.resolve())

    out = client.delete(f"/plugins/scimap/api/notebooks/{nb}", json={"data": True}).get_json()
    assert out["deleted"] == [nb] and out["removed"] == [str(work)]
    assert sorted((x["kind"], x["name"]) for x in out["library"]["removed"]) == \
        [("dataset", "pca"), ("project", "LSP1"), ("project", "LSP2")]
    assert out["library"]["kept"] == []
    # The library entries, the copies, the working file and the emptied results folder are gone ...
    assert not any(d["name"] == "pca" for d in api.list_datasets())
    assert not {"LSP1", "LSP2"} & set(api.list_projects())
    assert not any(c.exists() for c in copies)
    assert not (folder / ctx.RESULTS_DIRNAME).exists()
    assert ctx.source_folder("LSP1") is None
    # ... and the person's tables are exactly as they were.
    assert _sources(folder) == before

    # The same tables again: the same names.
    again, dataset = _import(client, folder)
    assert dataset["name"] == "pca" and sorted(dataset["projects"]) == ["LSP1", "LSP2"]
    # While that copy exists, another import is told apart.
    _third, other = _import(client, folder)
    assert other["name"] == "pca 2" and sorted(other["projects"]) == ["LSP1 2", "LSP2 2"]
    assert store.exists(again)


def test_a_notebook_left_on_the_dataset_keeps_it_and_the_dialog_says_so(client, tmp_path):
    folder = tmp_path / "pca"
    _write(folder / "LSP1.csv")
    _write(folder / "LSP2.csv", seed=1)
    nb, dataset = _import(client, folder)
    second = client.post("/plugins/scimap/api/notebooks",
                         json={"kind": "dataset", "ref": dataset["id"], "title": "Second look"}).get_json()["notebook_id"]
    plan = notebooks.delete_plan(nb)
    # The other notebook is offered, as one on the same working file is.
    assert [s["id"] for s in plan["shared"]] == [second]
    out = notebooks.delete_notebooks([nb], data=True)
    assert out["library"]["removed"] == []
    assert {(x["kind"], x["name"]) for x in out["library"]["kept"]} == \
        {("dataset", "pca"), ("project", "LSP1"), ("project", "LSP2")}
    assert all(x["by"] == ["Second look"] for x in out["library"]["kept"])
    assert any(d["id"] == dataset["id"] for d in api.list_datasets()) and "LSP1" in api.list_projects()
    # Deleting the last one takes them.
    out = notebooks.delete_notebooks([second], data=True)
    assert {x["name"] for x in out["library"]["removed"]} == {"pca", "LSP1", "LSP2"}
    assert (folder / "LSP1.csv").is_file()

    lib = (STATIC / "scimapLibrary.js").read_text(encoding="utf-8")
    # The card names the dataset and its tables; what stays is said, and the button then claims no data.
    assert "imported tables" in lib and "are not touched." in lib and '"The data stays: "' in lib
    assert "&& !stays.length" in lib and "deletedText(out)" in lib


def test_a_dataset_holding_anything_else_is_never_offered(client, tmp_path):
    folder = tmp_path / "pca"
    _write(folder / "LSP1.csv")
    _write(folder / "LSP2.csv", seed=1)
    nb, dataset = _import(client, folder)
    # A project added another way (no record of a table imported from the start page) joins the dataset.
    made = api.create_table_project(str(_write(tmp_path / "elsewhere" / "other.csv")), dataset=dataset["id"])
    assert made["name"] in next(d for d in api.list_datasets() if d["id"] == dataset["id"])["projects"]
    assert notebooks.delete_plan(nb)["library"]["projects"] == []
    out = notebooks.delete_notebooks([nb], data=True)
    assert out["library"] == {"removed": [], "kept": []}
    assert {"LSP1", made["name"]} <= set(api.list_projects())


def test_an_import_goes_back_into_an_empty_dataset_of_its_name(client, tmp_path):
    folder = tmp_path / "pca"
    _write(folder / "LSP1.csv")
    _write(folder / "LSP2.csv", seed=1)
    # A dataset of the same name that holds projects is someone else's: stepped around.
    api.create_dataset("PCA", [api.create_table_project(str(_write(tmp_path / "x" / "x.csv")))["name"]])
    # One emptied by deleting its projects in Projects (core keeps the dataset) is taken back.
    empty = api.create_dataset("pca 2")
    _nb, dataset = _import(client, folder)
    assert dataset["id"] == empty["id"] and dataset["name"] == "pca 2" and sorted(dataset["projects"]) == ["LSP1", "LSP2"]


def test_core_deletes_a_project_through_one_function(client, tmp_path):
    made = api.create_table_project(str(_write(tmp_path / "in" / "solo.csv")))
    folder = Path(paths.project_state_dir(made["name"]))
    assert folder.is_dir()
    api.create_dataset("Solo", [made["name"]])
    assert client.post(f"/project/{made['name']}/delete").get_json()["success"] is True
    assert made["name"] not in api.list_projects() and not folder.exists()
    assert next(d for d in api.list_datasets() if d["name"] == "Solo")["projects"] == []
    assert (tmp_path / "in" / "solo.csv").is_file()
    assert client.post("/project/nothing-here/delete").status_code == 404
    with pytest.raises(KeyError):
        api.delete_project("nothing-here")
