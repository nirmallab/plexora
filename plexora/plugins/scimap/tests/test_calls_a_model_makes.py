"""What a call reports is what happened in the notebook, for every tool and however the call is written.

A subset asked for by itself ("just the S1 samples", 2026-12-29): the assistant's call made the subset and then ran an
empty second one, so it heard only a refusal, tried again ten times, left four subsets and said none was added. It had
also taken a tissue piece for a sample: the outline named Check quality's pieces (`x_s1`) and not the images (`x_s1`).
A survey of every tool found the same in each: a mistake in what comes after an analysis made the finished one read as
a failed call."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, notebooks, registry, runner, store  # noqa: E402
from plexora.plugins.scimap.server.runner import RunError  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402

SLIDES = ["slide_A_s1", "slide_A_s2", "slide_B_s1", "slide_B_s2"]
IMAGES = [f"split {name}" for name in SLIDES]    # as the import names them: the table's name first
S1 = {"imageid": [IMAGES[0], IMAGES[2]]}
BY = {"kind": "assistant", "conversation": "cv", "turn": 1, "role": "result"}


@pytest.fixture(scope="module")
def split(tmp_path_factory):
    import anndata as ad
    import pandas as pd

    import plexora
    from plexora import api

    root = tmp_path_factory.mktemp("split")
    rng = np.random.default_rng(0)
    n = 60
    obs = pd.DataFrame({"imageid": np.repeat(SLIDES, n), "Area": rng.uniform(10, 90, 4 * n),
                        "phenotype": np.tile(["T cell", "B cell", "Tumor"], 4 * n // 3),
                        # A piece's name is an image's name, and another image's cells.
                        "quality_r29_edge_part": np.repeat(["slide_A_s1", "slide_A_s4", "slide_B_s1", "slide_B_s6"], n),
                        "X_centroid": rng.uniform(0, 500, 4 * n), "Y_centroid": rng.uniform(0, 500, 4 * n)})
    obs.index = obs.index.astype(str)
    table = root / "split.h5ad"
    ad.AnnData(rng.normal(1, .2, (4 * n, 3)).astype("float32"), obs=obs,
               var=pd.DataFrame(index=["CD3", "CD20", "PanCK"])).write_h5ad(table)
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        with plexora.app.app_context():
            api.create_table_project(str(table), name="split", split_by="imageid")
            (dataset,) = [d["id"] for d in api.list_datasets()]
            made = notebooks.create("dataset", dataset, "Split", workflow_mode="custom")["id"]
            prepare = next(c for c in notebooks.view(made)["notebook"]["cells"] if c["tool"] == "prepare")
            assert runner.wait(notebooks.run_cell(made, prepare["id"])["job_id"], 120)["status"] == "done"
    return root, made


@pytest.fixture
def notebook(split, monkeypatch):
    root, made = split
    use_data_root(monkeypatch, root)
    cells = [c["id"] for c in _steps(made)]
    if cells:
        notebooks.apply_ops(made, [{"op": "remove_cell", "id": c} for c in reversed(cells)])
    for d in notebooks.data_list(store.load(made)):
        if d["id"] != notebooks.MAIN:
            notebooks.remove_data(made, d["id"])
    return made


def _steps(notebook):
    return [c for c in notebooks.view(notebook)["notebook"]["cells"] if c["tool"] != "prepare"]


def _subsets(notebook):
    return [d for d in notebooks.data_list(store.load(notebook)) if d["id"] != notebooks.MAIN]


def test_the_outline_names_the_images_and_leaves_out_pieces_named_like_them(notebook):
    data = agentsteps.outline(notebook)["data"]
    assert data["image_column"] == "imageid" and data["image_names"] == IMAGES
    assert not any("_part" in g for g in data["groupings"]) and any("phenotype" in g for g in data["groupings"])
    assert "new_steps_on" not in data


@pytest.mark.parametrize("call", [{"only": S1}, {"params": {"where": S1}}, {"only": S1, "params": {"name": "S1 samples"}}])
def test_a_subset_asked_for_is_one_step_that_ran(notebook, call):
    out = agentsteps.analyze(notebook, "subset", call.get("params"), only=call.get("only"), by=BY)
    assert out["status"] == "done"
    (step,), (made,) = _steps(notebook), _subsets(notebook)
    assert step["tool"] == "subset" and step["state"] == "done" and made["n_cells"] == 120
    assert made["name"] == (call.get("params") or {}).get("name", ", ".join(S1["imageid"]))
    # What comes next is about those cells, and the answer and the outline say so.
    assert "120 cells" in out["new_steps_on"] and "120 cells" in agentsteps.outline(notebook)["data"]["new_steps_on"]
    agentsteps.analyze(notebook, "composition", {"source": "phenotype"}, by=BY)
    assert _steps(notebook)[-1]["data_id"] == made["id"]


def test_asked_for_again_it_is_used_again_and_other_samples_are_chosen_among_all(notebook):
    first = agentsteps.analyze(notebook, "subset", only=S1, by=BY)
    again = agentsteps.analyze(notebook, "subset", only=S1, by=BY)
    assert again["reused"] and again["cell_id"] == first["cell_id"] and len(_steps(notebook)) == 1
    agentsteps.analyze(notebook, "subset", only={"imageid": ["Split slide_a_S2"]}, by=BY)
    assert [d["n_cells"] for d in _subsets(notebook)] == [120, 60]
    # Another column narrows what is there.
    agentsteps.analyze(notebook, "subset", only={"phenotype": ["Tumor"]}, by=BY)
    assert _subsets(notebook)[-1]["n_cells"] == 20
    assert agentsteps.change(notebook, None, "data", data="all cells")["new_steps_on"] == "All cells"
    assert "new_steps_on" not in agentsteps.outline(notebook)["data"]


def test_its_conditions_are_changed_in_place(notebook):
    made = agentsteps.analyze(notebook, "subset", only=S1, by=BY)["cell_id"]
    agentsteps.analyze(notebook, cell_id=made, only={"imageid": [IMAGES[2]]}, by=BY)
    assert len(_steps(notebook)) == 1 and [d["n_cells"] for d in _subsets(notebook)] == [60]


def test_a_range_of_a_number_column(notebook):
    out = agentsteps.analyze(notebook, "subset", only={"Area": {"min": 50}}, by=BY)
    assert out["status"] == "done" and 0 < _subsets(notebook)[0]["n_cells"] < 240


@pytest.mark.parametrize("call, said", [
    ({"params": {"column": "imageid", "values": ["slide_A_s1"]}}, '"only"|`only`'), ({}, "`only`"),
    ({"only": {"imageid": ["s9"]}}, "slide_A_s1"), ({"only": {"sample": ["S1"]}}, "imageid"),
    ({"only": {"Area": ["50"]}}, "range"), ({"only": S1, "views": ["table"]}, "view")])
def test_a_call_it_cannot_read_says_how_and_adds_nothing(notebook, call, said):
    with pytest.raises(RunError, match=said):
        agentsteps.analyze(notebook, "subset", call.get("params"), only=call.get("only"), views=call.get("views"), by=BY)
    assert not _steps(notebook) and not _subsets(notebook)
    assert "`only`" in registry.record("subset")["how"]


def test_an_analysis_refused_leaves_no_subset_behind(notebook, monkeypatch):
    with pytest.raises(RunError):
        agentsteps.analyze(notebook, "composition", {"source": "phenotype"}, only=S1, views=["nope"], by=BY)
    assert not _steps(notebook) and not _subsets(notebook)
    run = agentsteps._run  # noqa: SLF001

    def refused(notebook_id, cell_id, **kw):
        if next(c for c in store.load(notebook_id)["cells"] if c["id"] == cell_id)["tool"] != "subset":
            raise RunError("invalid_input", "No.")
        return run(notebook_id, cell_id, **kw)

    monkeypatch.setattr(agentsteps, "_run", refused)
    with pytest.raises(RunError, match="No."):
        agentsteps.analyze(notebook, "composition", {"source": "phenotype"}, only=S1, by=BY)
    assert not _steps(notebook) and not _subsets(notebook)


def test_long_names_are_counted_not_cut(notebook):
    work = {"image_column": "imageid", "images": IMAGES}
    long = {"imageid": [f"{'x' * 40}_s{n}" for n in range(3)]}
    assert agentsteps._cells_called(work, long) == "3 of 4 images"  # noqa: SLF001


# -- every tool ---------------------------------------------------------------------------------

TOOLS = [t for t in registry.offered() if t not in registry.BY_HAND and t not in registry.OWN_CALL and t != "prepare"]
BETWEEN = {"by": "imageid"}


@pytest.mark.parametrize("tool", TOOLS)
def test_a_comparison_that_cannot_be_made_is_refused_before_anything_runs(notebook, tool):
    for between in ({"by": "nope"}, {**BETWEEN, "zzz": 1}, {**BETWEEN, "test": "zzz"} if tool not in agentsteps._GROUPS_IN  # noqa: SLF001
                    else {**BETWEEN, "zzz": 1}):
        with pytest.raises(RunError):
            agentsteps.analyze(notebook, tool, {}, between=between, only={"phenotype": ["Tumor"]}, by=BY)
    assert not _steps(notebook) and not _subsets(notebook)


def test_what_fails_after_an_analysis_does_not_make_it_a_failed_call(notebook, monkeypatch):
    def broken(*a, **k):
        raise RunError("invalid_input", "No groups.")

    monkeypatch.setattr(agentsteps, "_compared", broken)
    out = agentsteps.analyze(notebook, "composition", {"source": "phenotype"}, between=BETWEEN, by=BY)
    assert out["status"] == "done" and out["result"]
    assert out["comparison"]["status"] == "failed" and "No groups." in out["comparison"]["error"]
    monkeypatch.setattr(agentsteps, "_compared", lambda *a, **k: 1 / 0)
    assert agentsteps.analyze(notebook, "composition", {"source": "phenotype"}, between=BETWEEN, by=BY)["status"] == "done"
    assert len(_steps(notebook)) == 1


def test_a_refusal_names_the_steps_it_left_and_the_settings_there_are(notebook):
    def work():
        agentsteps.analyze(notebook, "composition", {"source": "phenotype"}, by=BY)
        raise RunError("invalid_input", "Then it stopped.")

    with pytest.raises(RunError, match=r"Then it stopped\. Added before that.*step 2 .*done") as said:
        agentsteps.telling(notebook, work, "composition")
    assert "source" in said.value.detail["settings"]


def test_the_cells_of_a_step_that_is_there_are_changed_in_place(notebook):
    made = agentsteps.analyze(notebook, "composition", {"source": "phenotype"}, by=BY)["cell_id"]
    out = agentsteps.analyze(notebook, cell_id=made, only=S1, by=BY)
    assert out["cell_id"] == made and out["status"] == "done" and "slide_A_s1" in out["only"]
    assert [c["tool"] for c in _steps(notebook)] == ["subset", "composition"]
    assert _steps(notebook)[-1]["data_id"] == _subsets(notebook)[0]["id"]
    # Other cells are chosen among all of them, and the next question is about all cells still.
    agentsteps.analyze(notebook, cell_id=made, only={"imageid": [IMAGES[1]]}, by=BY)
    assert [d["n_cells"] for d in _subsets(notebook)] == [120, 60] and "new_steps_on" not in agentsteps.outline(notebook)["data"]


def test_a_change_that_is_refused_leaves_the_step_as_it_was(notebook):
    made = agentsteps.analyze(notebook, "composition", {"source": "phenotype"}, by=BY)["cell_id"]
    was = next(c for c in store.load(notebook)["cells"] if c["id"] == made)
    with pytest.raises(RunError):
        agentsteps.analyze(notebook, cell_id=made, params={"source": "nope"}, only=S1, by=BY)
    now = next(c for c in store.load(notebook)["cells"] if c["id"] == made)
    assert now["params"] == was["params"] and now.get("data_id") == was.get("data_id") and _steps(notebook)[0]["state"] == "done"
    assert len(_steps(notebook)) == 1 and not _subsets(notebook)


def test_what_stands_in_the_wrong_place_is_moved(notebook):
    moved = agentsteps.placed_right("composition", {"params": {"source": "phenotype", "only": S1, "views": ["bars"]}})
    assert moved["params"] == {"source": "phenotype"} and moved["only"] == S1 and moved["views"] == ["bars"]
    kept = {"params": {"only": S1}, "only": {"phenotype": ["Tumor"]}}
    assert agentsteps.placed_right("composition", kept) == kept


def test_between_on_a_test_is_its_own_settings():
    assert agentsteps._test_of("composition", {"by": "x"}) == ("compare", {"by": "x"})  # noqa: SLF001


def test_the_same_refusal_twice_says_so_and_a_refused_step_is_not_counted(notebook):
    from types import SimpleNamespace

    from plexora.plugins.scimap.server import assistant

    said = []
    chat = SimpleNamespace(notebook_id=notebook, store=SimpleNamespace(append_event=lambda cid, e: said.append(e)))
    turn = assistant.Turn(chat, "cv", 1, None, dict(assistant.LIMITS))
    wrong = {"ok": False, "error": {"code": "invalid_input", "message": "No."}}
    assert turn.again("scimap_analyze", wrong) == wrong
    assert "Refused 2 times" in turn.again("scimap_analyze", wrong)["error"]["message"]
    assert wrong["error"]["message"] == "No." and turn.again("scimap_analyze", {"ok": True}) == {"ok": True}
    turn.made("c_gone", "started")
    turn.made("c_gone", "failed")
    assert turn.steps == [] and [e["stage"] for e in said if e["event"] == "step"] == ["started", "refused"]


@pytest.mark.parametrize("tool", sorted(agentsteps._GROUPS_IN))  # noqa: SLF001
def test_a_made_up_test_is_refused_on_a_test_too(notebook, tool):
    with pytest.raises(RunError, match="'zzz' is not one of its settings"):
        agentsteps.analyze(notebook, tool, {}, between={"by": "imageid", "test": "zzz"}, by=BY)
    assert not _steps(notebook)
