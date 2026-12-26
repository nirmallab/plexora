"""WP26: steps on a subset, and the leave-out bar.

A step run on "Passed quality" draws every view, Color-by list, embedding read
and the Name groups table from the subset's own file, not All cells
(BEGINNER-R5-01, rechecks BEGINNER-02). Check quality's leave-out bar is a
proposal until it is applied, then says what was done (UX-R5-04); steps after
it say when they still include the flagged cells, with one click onto the
filtered data (QA-R5-12, rechecks BEGINNER-03). Isolated and crowded cells stay
unless ticked, and the flags are shown per cell type (BIOLOGIST-R5-04, rechecks
BIOLOGIST-R2-01). Each test names the finding it covers.
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from plexora.plugins.scimap.server import notebooks, results, store, workflow
from plexora.plugins.scimap.server.adapter import RunError

STATIC = Path(__file__).resolve().parents[1] / "static"


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def unpack(blob):
    (length,) = struct.unpack("<I", blob[4:8])
    meta = json.loads(blob[8:8 + length])
    start = 8 + length
    arrays = {a["name"]: np.frombuffer(blob, dtype=a["dtype"], count=a["length"], offset=start + a["offset"])
              for a in meta["arrays"]}
    return meta, arrays


# -- a notebook with All cells and a "Passed quality" subset, on real files ---------------------------------------------


def _h5ad(path, n, *, subset):
    ad = pytest.importorskip("anndata")
    rng = np.random.default_rng(3)
    obs = pd.DataFrame({"CellID": np.arange(1, n + 1), "imageid": "tonsil",
                        "X_centroid": rng.uniform(0, 500, n), "Y_centroid": rng.uniform(0, 500, n),
                        "spatialOutlier": pd.Categorical(["keep"] * n)}, index=[f"c{i}" for i in range(n)])
    adata = ad.AnnData(X=rng.gamma(2.0, 10.0, (n, 3)).astype(np.float32), obs=obs)
    adata.var_names = ["CD3", "CD8", "PANCK"]
    if subset:
        adata.obs["leiden_r1"] = pd.Categorical([str(i % 3) for i in range(n)])
        adata.obs["celltypes"] = pd.Categorical(["T cell" if i % 2 else "Epithelial" for i in range(n)])
        adata.obsm["X_pca"] = rng.normal(size=(n, 5)).astype(np.float32)
    adata.write_h5ad(path)


@pytest.fixture
def scoped(tmp_path, monkeypatch):
    main, sub = tmp_path / "all.h5ad", tmp_path / "passed.h5ad"
    _h5ad(main, 60, subset=False)
    _h5ad(sub, 48, subset=True)
    run = {"status": "done", "run_id": "r", "finished_at": 1.0, "effective": {"label": "x"}}
    document = {
        "id": "nb_wp26", "context": {"kind": "project", "id": "tonsil", "name": "tonsil", "projects": ["tonsil"]},
        "working": {"path": str(main), "file": main.name, "n_cells": 60, "image_column": "imageid"},
        "cells": [{"id": "p", "tool": "prepare", "params": {}},
                  {"id": "s", "tool": "subset", "params": {}, "run": run},
                  {"id": "k", "tool": "cluster", "params": {}, "data_id": "d_s", "run": run},
                  {"id": "pc", "tool": "pca", "params": {}, "data_id": "d_s", "run": run},
                  {"id": "ct", "tool": "celltypes", "params": {}, "data_id": "d_s", "run": run},
                  {"id": "ng", "tool": "name_groups", "params": {"source": "leiden_r1"}, "data_id": "d_s"}],
        "data": [{"id": "d_s", "name": "Passed quality", "kind": "subset", "path": str(sub), "source": "main",
                  "n_cells": 48, "cell_id": "s"}]}
    monkeypatch.setattr(store, "load", lambda notebook_id: document)
    monkeypatch.setattr(store, "notebook_dir", lambda notebook_id: tmp_path)
    return document


def test_beginner_r5_01_beginner_02_name_groups_on_a_subset_lists_leiden_r1(scoped):
    pytest.importorskip("scimappro")
    summary = notebooks.column_summary("nb_wp26", "leiden_r1", cell_id="ng")
    assert summary["column"] == "leiden_r1" and summary["n_cells"] == 48
    assert [g["id"] for g in summary["groups"]] == ["0", "1", "2"]
    # All cells has no such column: the old read, without the step, is what failed.
    with pytest.raises(RunError, match="no column 'leiden_r1'"):
        notebooks.column_summary("nb_wp26", "leiden_r1")


def test_the_groups_to_name_come_in_the_colors_the_plots_draw_them_in(scoped, monkeypatch):
    # Without them the page's own first colors stood in: domain_2 had the color domain_10 has on the tissue.
    pytest.importorskip("scimappro")
    monkeypatch.setattr(notebooks, "_column_colors", lambda work, column: {"0": "#111111", "1": "#222222"} if column == "leiden_r1" else None)
    assert notebooks.column_summary("nb_wp26", "leiden_r1", cell_id="ng")["colors"] == {"0": "#111111", "1": "#222222"}
    monkeypatch.setattr(notebooks, "_column_colors", lambda work, column: None)
    assert "colors" not in notebooks.column_summary("nb_wp26", "leiden_r1", cell_id="ng")


def test_beginner_r5_01_the_pca_view_draws_the_subsets_x_pca(scoped):
    info = notebooks.embedding_info("nb_wp26", "pc")
    assert "X_pca" in [e["key"] for e in info["embeddings"]]
    meta, arrays = unpack(notebooks.embedding_coords("nb_wp26", "X_pca", (0, 1), cell_id="pc"))
    assert meta["n"] == 48 and arrays["xy"].size == 96
    # Read on All cells, the step's PCA "is not there yet".
    assert "X_pca" not in [e["key"] for e in notebooks.embedding_info("nb_wp26")["embeddings"]]
    with pytest.raises(RunError, match="no embedding X_pca"):
        notebooks.embedding_coords("nb_wp26", "X_pca", (0, 1))


def test_beginner_r5_01_the_cell_type_tissue_map_colours_by_celltypes_on_the_subset(scoped):
    info = notebooks.embedding_info("nb_wp26", "ct")
    offered = json.dumps(info["columns"])
    assert "celltypes" in offered, "Color by lists the step's own labels"
    meta, arrays = unpack(notebooks.embedding_color("nb_wp26", "celltypes", cell_id="ct"))
    assert arrays["values"].size == 48
    meta, arrays = unpack(notebooks.embedding_coords("nb_wp26", "spatial", cell_id="ct"))
    assert meta["n"] == 48
    with pytest.raises(RunError, match="no column celltypes"):
        notebooks.embedding_color("nb_wp26", "celltypes")


def test_beginner_r5_01_every_embedding_read_and_the_name_groups_table_name_the_step():
    embed = _js("scimapEmbed.js")
    # One place builds every read's URL; the cache keys on the step too.
    assert 'this.at("/embedding")' in embed and 'this.at("/embedding/coords?" + q)' in embed
    assert 'this.at("/embedding/identity")' in embed and 'this.at("/embedding/color?" + q)' in embed
    assert "new Data(this.o.base, this.o.notebookId, this.o.cell, this.o.dataId)" in embed
    assert "sent.cell = this.cell" in embed, "a label, a selection and an overlay go to the same data"
    assert "cell: this.o.cell || null" in embed, "the viewer's window opens on the same data"
    assert "notebookId: s.ctx.nb.id, cell: s.cell.id" in _js("scimapViews.js")
    cells = _js("scimapCells.js")
    assert "notebookId: ctx.nb.id, cell: cell.id" in cells
    assert "ctx.column(source, cell.id)" in cells
    assert "API.column(this.notebookId, name, cell ? cellId : null)" in _js("scimapWorkspace.js")
    assert "notebookId, cell, theme" in _js("scimapEmbedWindow.js")


def test_beginner_r5_01_a_label_is_undone_in_the_data_it_was_drawn_on(scoped, monkeypatch):
    calls = []
    monkeypatch.setattr(notebooks, "_embedding_work",
                        lambda nb, cell_id=None: calls.append(cell_id) or (_ for _ in ()).throw(RunError("x", "stop")))
    scoped["label_undo"] = {"column": "mine", "cell_id": "ct", "stamp": "s"}
    with pytest.raises(RunError):
        notebooks.undo_label("nb_wp26")
    scoped["label_undo"] = {"column": "mine", "cell_id": "gone", "stamp": "s"}
    with pytest.raises(RunError):
        notebooks.undo_label("nb_wp26")
    assert calls == ["ct", None]


# -- the leave-out bar (UX-R5-04) and its defaults (BIOLOGIST-R5-04) ----------------------------------------------------


def _quality_doc(subset_status=None, current=None):
    quality = {"id": "q", "tool": "quality",
               "run": {"status": "done", "run_id": "rq", "effective": {"label": "spatialOutlier"}}}
    doc = {"id": "nb_q", "working": {"path": "/tmp/w.h5ad", "n_cells": 35000},
           "cells": [{"id": "p", "tool": "prepare", "params": {}}, quality]}
    if subset_status:
        doc["cells"].append({"id": "s", "tool": "subset",
                             "params": {"where": {"spatialOutlier": ["keep", "isolated", "crowded"]}},
                             "run": {"status": subset_status, "effective": {"data": {"id": "d_s", "source": "main"}}}})
        doc["data"] = [{"id": "d_s", "name": "Passed quality", "kind": "subset", "path": "/tmp/s.h5ad",
                        "source": "main", "n_cells": 30881, "cell_id": "s"}]
    if current:
        doc["data_current"] = current
    return doc, quality


def test_ux_r5_04_an_applied_leave_out_is_said_in_the_past_tense():
    doc, quality = _quality_doc()
    # What leaves is decided in Check quality's QC review (test_qc_review); no bar under the step offers it.
    assert notebooks._followups(quality, doc) == []
    assert notebooks.leave_out_words(4119, 35000) == \
        "Leave out 4,119 flagged cells? 30,881 would stay. Nothing is deleted."
    # Queued but not run: nothing was done, nothing is said as done.
    doc, quality = _quality_doc("queued")
    assert notebooks._left_out(doc, notebooks._leave_out_step(doc, "spatialOutlier", "q")) is None
    doc, quality = _quality_doc("done", current="d_s")
    applied = notebooks._left_out(doc, notebooks._leave_out_step(doc, "spatialOutlier", "q"))
    assert applied["applied"] is True and applied["data_id"] == "d_s" and applied["kept"] == 30881
    assert applied["text"] == "4,119 flagged cells left out; 30,881 stay in Passed quality."


def test_ux_r5_04_the_page_words_the_scope_note_as_the_server_does():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    harness = """
const fs = require("fs");
const n = (v) => Number(v).toLocaleString("en-US");
global.window = { ScimapDom: { h() {}, icon() {}, button() {}, iconButton() {}, n, pct() {}, seconds() {}, clock() {}, tildePath() {} } };
eval(fs.readFileSync(process.argv[1], "utf8"));
process.stdout.write(JSON.stringify(window.ScimapCells.scopeWords({ text: "Includes 7,352 flagged cells." })));
"""
    done = subprocess.run([node, "-e", harness, str(STATIC / "scimapCells.js")], capture_output=True, text=True, encoding="utf-8",
                          timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]
    assert json.loads(done.stdout) == "includes 7,352 flagged cells"


def test_ux_r5_04_the_next_blocks_check_line_says_which_cells_the_next_step_uses():
    body = {"flagged": 4119, "n_cells": 35000}
    doc, quality = _quality_doc()
    line = workflow.check_line("quality", body, doc, quality)
    assert line["text"] == "Looks fine: 11.8% of cells flagged. Next step uses all 35,000 cells, flagged ones included."
    doc, quality = _quality_doc("done", current="d_s")
    line = workflow.check_line("quality", body, doc, quality)
    assert line["text"].endswith("Next step uses the 30,881 cells in Passed quality.")
    # Without the notebook (the final card), the line is as before.
    assert workflow.check_line("quality", body)["text"] == "Looks fine: 11.8% of cells flagged."


def test_biologist_r5_04_isolated_and_crowded_are_suggested_kept():
    from plexora.plugins.scimap.server import qcfindings

    eff = {"label": "spatialOutlier", "checks": {"position": {"metrics": "spatialOutlier_qc",
                                                               "crowded": "spatialOutlier_crowded"}}}
    found = {f["id"]: f for f in qcfindings.findings(eff, {"image_column": "imageid"})}
    assert found["isolated"]["suggest"] == found["crowded"]["suggest"] == "keep"
    assert "infiltrating lymphocyte" in found["isolated"]["other"]


# -- flagged by cell type (BIOLOGIST-R5-04, BIOLOGIST-R2-01) ------------------------------------------------------------

#: Isolated cells are mostly T cells (an infiltrate); the other reasons fall evenly.
COUNTS = {"Epithelial": {"keep": 2700, "isolated": 20, "edge": 80, "size": 100},
          "T cell": {"keep": 760, "isolated": 200, "edge": 20, "size": 20},
          "B cell": {"keep": 900, "isolated": 30, "edge": 30, "size": 40}}


def test_biologist_r5_04_a_type_losing_twice_the_average_is_warned_about():
    every = results.by_type_report(COUNTS, "celltypes", keep=[])
    rows = {r["type"]: r for r in every["rows"]}
    assert rows["T cell"]["pct"] == 24.0 and rows["Epithelial"]["pct"] == 6.9
    assert every["warn"] == "Leaving these out removes 24% of T cell and 6.9% of Epithelial."
    # Isolated kept (the default): what is left out falls evenly, and nothing is warned.
    default = results.by_type_report(COUNTS, "celltypes", keep=["isolated", "crowded"])
    assert default["warn"] == "" and default["kept"] == ["crowded", "isolated"]
    assert {r["type"]: r["pct"] for r in default["rows"]}["T cell"] == 4.0


def test_biologist_r5_04_flagged_by_type_is_scimap_pros_count_on_the_steps_data(monkeypatch):
    doc, quality = _quality_doc()
    quality["run"]["run_id"] = "rq"
    kept = {}
    monkeypatch.setattr(store, "load", lambda nb: doc)
    monkeypatch.setattr(store, "get_result", lambda nb, key: kept.get(key))
    monkeypatch.setattr(store, "put_result", lambda nb, key, body: kept.__setitem__(key, body))
    monkeypatch.setattr(notebooks, "work_for", lambda d, c: {"exists": True, "path": "/tmp/w.h5ad", "mtime": 5})
    monkeypatch.setattr(notebooks, "_types_column", lambda d, w, exclude=None: "celltypes")
    read = []
    monkeypatch.setattr(results, "flags_by_type", lambda path, label, types: read.append((label, types)) or COUNTS)
    first = notebooks.flagged_by_type("nb_q", "q")
    assert first["warn"] == "" and first["column"] == "celltypes"
    ticked = notebooks.flagged_by_type("nb_q", "q", keep=[])
    assert ticked["warn"].startswith("Leaving these out removes 24% of T cell")
    assert read == [("spatialOutlier", "celltypes")], "read once per run, types column and file"
    # No labels in the data: nothing to show.
    monkeypatch.setattr(notebooks, "_types_column", lambda d, w, exclude=None: None)
    assert notebooks.flagged_by_type("nb_q", "q") is None


def test_biologist_r5_04_flags_by_type_reads_the_file_through_scimap_pro(tmp_path):
    pytest.importorskip("scimappro")
    ad = pytest.importorskip("anndata")
    rows = [(t, reason) for t, said in COUNTS.items() for reason, k in said.items() for _ in range(k // 10)]
    obs = pd.DataFrame({"celltypes": pd.Categorical([t for t, _ in rows]),
                        "spatialOutlier": pd.Categorical([r for _, r in rows]), "imageid": "a"},
                       index=[f"c{i}" for i in range(len(rows))])
    path = tmp_path / "w.h5ad"
    ad.AnnData(X=np.zeros((len(rows), 1), np.float32), obs=obs).write_h5ad(path)
    counts = results.flags_by_type(path, "spatialOutlier", "celltypes")
    assert counts["T cell"]["isolated"] == 20 and counts["Epithelial"]["keep"] == 270
    assert results.by_type_report(counts, "celltypes", keep=[])["warn"].startswith("Leaving these out removes 24% of T cell")


# -- steps after Check quality while the flagged cells are in (QA-R5-12, BEGINNER-03) ------------------------------------


def test_qa_r5_12_a_step_after_check_quality_says_it_includes_the_flagged_cells(monkeypatch):
    doc, quality = _quality_doc()
    later = {"id": "c", "tool": "cluster", "params": {}}
    doc["cells"].append(later)
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: {"flagged": 7352} if run_id == "rq" else None)
    note = notebooks.scope_note(doc, later)
    assert note["text"] == "Includes 7,352 flagged cells." and note["data_id"] is None
    # The one click opens Check quality's QC review.
    assert note["review"] == "q" and "leave_out" not in note
    assert notebooks.scope_note(doc, quality) is None, "Check quality itself says nothing"
    # A step before Check quality is not told.
    doc["cells"].insert(1, {"id": "e", "tool": "cluster", "params": {}})
    assert notebooks.scope_note(doc, doc["cells"][1]) is None
    # Once the leave-out ran, the existing note names the filtered data (BEGINNER-03).
    doc, quality = _quality_doc("done", current="d_s")
    doc["cells"].append(later)
    note = notebooks.scope_note(doc, later)
    assert note["data_id"] == "d_s" and note["text"] == "Includes 4,119 cells you left out in step 03."


def test_qa_r5_12_one_click_adds_the_leave_out_and_moves_the_step_onto_it(monkeypatch, tmp_path):
    from plexora.plugins.scimap.server import working

    doc, quality = _quality_doc()
    later = {"id": "c", "tool": "cluster", "params": {}, "run": {"status": "done", "effective": {}}}
    doc["cells"].append(later)
    monkeypatch.setattr(store, "get_result", lambda nb, run_id: None)
    op = {"op": "add_cell", "tool": "subset", "after": "q", "switch": ["c", "nope"],
          "params": {"where": {"spatialOutlier": ["keep", "isolated", "crowded"]}, "name": "Passed quality"}}
    notebooks._apply(doc, op)
    subset = next(c for c in doc["cells"] if c["id"] == op["_created"])
    assert subset["switch_after"] == ["c"]
    assert [c["id"] for c in doc["cells"]].index(subset["id"]) == 2, "right after Check quality"
    path = tmp_path / "s.h5ad"
    path.write_bytes(b"")
    monkeypatch.setattr(working, "describe", lambda p, image_column=None: {"n_cells": 30881, "images": ["a"]})
    from plexora.plugins.scimap.server import sharing

    monkeypatch.setattr(sharing, "fresh_identity", lambda p: None)
    made = {"id": f"d_{subset['id']}", "name": "Passed quality", "path": str(path), "source": "main"}
    notebooks._register_subset(doc, subset, {"status": "done", "effective": {"data": made}}, {})
    assert later["data_id"] == made["id"] and "switch_after" not in subset
    assert later["stale"]["reason"] == "Now on Passed quality; this result was made on other data."
