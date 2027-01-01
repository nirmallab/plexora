"""What took the assistant many calls, or a guess, in conversations with the real model (2026-12-31): what the work cost,
removing several steps at once with what they wrote, the same file saved twice, a marker compared in every cell type by
one test, a hypothesis with no direction, and calls written another way."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

import plexora  # noqa: E402
from plexora.plugins.scimap.server import agentsteps, assistant, asked, lookups, notebooks, questions, registry, runner, store, tools  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import World, made, world  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_cohorts_disagree import _planted  # noqa: E402
from plexora.plugins.scimap.tests.test_handson import _composition, _done, hands  # noqa: E402,F401
from tests.helpers import use_data_root  # noqa: E402


def _mine(notebook_id) -> list:
    return [c["id"] for c in store.load(notebook_id)["cells"] if (c.get("by") or {}).get("kind") == "assistant"]


# -- what it cost --------------------------------------------------------------------------------


def test_the_outline_says_what_the_work_cost_in_credits(hands, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import credits

    chat = assistant.service(hands.world.id)
    chat.turn(hands.conversation).charged = 25_000
    monkeypatch.setitem(credits._read, "body", {"account": {"available_micro": 1_234_000}, "rows": []})  # noqa: SLF001
    said = _done(hands("scimap_read_notebook"))["ai_credits"]
    assert said["this_message"] == 2.5 and said["this_conversation"] >= 2.5 and said["balance"] == 123.4
    monkeypatch.setitem(credits._read, "body", None)  # noqa: SLF001
    assert "balance" not in _done(hands("scimap_read_notebook"))["ai_credits"], "no balance is said where none was told"
    assert "ai_credits" not in _done(hands("scimap_read_notebook", cell_id=store.load(hands.world.id)["cells"][0]["id"]))


# -- several steps at once -----------------------------------------------------------------------


def test_every_step_the_assistant_added_is_removed_by_one_call(hands):  # noqa: F811
    first = _composition(hands)
    second = _done(hands("scimap_analyze", tool="expression", params={}))["cell_id"]
    before = [c["id"] for c in store.load(hands.world.id)["cells"] if c["id"] not in (first, second)]
    said = _done(hands("scimap_change_step", action="remove", made_by="assistant", cell_ids=["no_such_step"]))
    assert len(said["removed"]) == 2 and all(i in " ".join(said["removed"]) for i in (first, second)), said
    assert [n["cell_id"] for n in said["not_removed"]] == ["no_such_step"] and said["not_removed"][0]["why"]
    assert [c["id"] for c in store.load(hands.world.id)["cells"]] == before, "the person's steps stay"
    back = _done(hands("scimap_change_step", action="restore", cell_ids=[first, second]))
    assert len(back["restored"]) == 2 and set(_mine(hands.world.id)) == {first, second}


def test_steps_are_removed_by_their_numbers_and_none_named_is_refused(hands):  # noqa: F811
    first = _composition(hands)
    number = next(i for i, c in enumerate(store.load(hands.world.id)["cells"], 1) if c["id"] == first)
    said = _done(hands("scimap_change_step", action="remove", cell_ids=[str(number)]))
    assert first in said["removed"][0] and not _mine(hands.world.id)
    refused = hands("scimap_change_step", action="remove", made_by="assistant")
    assert not refused["ok"] and "added no step" in refused["error"]["message"]


def test_a_removed_step_takes_the_columns_its_script_wrote(hands):  # noqa: F811
    made_ = _done(hands("scimap_analyze", tool="python", params={"title": "Mark", "code": 'adata.obs["mine_gone"] = 1'}))
    names = lambda: {c["name"] for c in notebooks.work_of(store.load(hands.world.id)).get("columns") or []}  # noqa: E731
    assert "mine_gone" in names()
    said = _done(hands("scimap_change_step", action="remove", cell_id=made_["cell_id"], drop_data=True))
    for job in [j for j in runner._jobs.values() if j.notebook_id == hands.world.id]:  # noqa: SLF001
        runner.wait(job.id, 60)
    assert "mine_gone" in said["columns_it_wrote"] and "mine_gone" not in names()
    assert hands.backend._needs("scimap_change_step", {"action": "remove", "drop_data": True}) != "read"  # noqa: SLF001


def test_a_recorded_question_is_closed_or_removed_and_removing_asks_the_person(hands):  # noqa: F811
    made_ = _done(hands("scimap_record_question", kind="question", text="Are there more T cells in responders?"))["question"]
    _done(hands("scimap_record_question", kind="close", question=made_, note="its steps were removed"))
    assert questions.load(hands.world.id)["questions"][0]["state"] == "closed"
    assert hands.backend._needs("scimap_record_question", {"kind": "remove", "question": made_}) == "destructive"  # noqa: SLF001
    assert hands.backend._needs("scimap_record_question", {"kind": "close", "question": made_}) != "destructive"  # noqa: SLF001
    _done(hands.backend.invoke("scimap_record_question", {"kind": "remove", "question": made_}, policy=assistant.service(
        hands.world.id).policy(), approved=True))
    assert not questions.load(hands.world.id)["questions"]


# -- the same file twice -------------------------------------------------------------------------


def test_the_same_save_twice_in_a_turn_is_one_file(hands):  # noqa: F811
    rows = [["R", "NR"], [1, 2]]
    first = _done(hands("scimap_save_file", what="table", filename="prism", rows=rows))
    again = _done(hands("scimap_save_file", what="table", filename="prism", rows=rows))
    assert again["file"] == first["file"] == "prism.csv" and "saved_before" in again and "saved_before" not in first
    other = _done(hands("scimap_save_file", what="table", filename="prism", rows=[["R", "NR"], [3, 4]]))
    assert other["file"] != first["file"], "other content under the same name is another file"
    _done(hands("scimap_change_step", action="title", title="Renamed"))
    after = _done(hands("scimap_save_file", what="table", filename="prism", rows=rows))
    assert "saved_before" not in after and after["file"] not in (first["file"], other["file"]), "the notebook changed in between"


# -- every cell type in one test -----------------------------------------------------------------


def test_a_marker_in_every_cell_type_is_one_test_with_a_row_for_each(hands):  # noqa: F811
    from plexora.plugins.scimap.server import acrosstypes, catalog

    assert "by_type" in registry.record("expression")["how"], "said where the analysis is described"
    if acrosstypes.FUNCTION not in catalog.offered():
        pytest.skip("the installed SCIMAP Pro has no differential expression")
    work = notebooks.work_of(store.load(hands.world.id))
    named = tools.columns_for("labels", tools.column_roles(store.load(hands.world.id), work))[0]
    kinds = [str(k) for k in next(c["categories"] for c in work["columns"] if c["name"] == named)]
    before = len(store.load(hands.world.id)["cells"])
    said = _done(hands("scimap_analyze", tool="expression", params={"by_type": True}, between={"by": "arm", "replicate": "patient"}))
    table = said["comparison"]["table"]
    assert said["comparison"]["status"] == "done" and "Cell type" in table["columns"], said["comparison"]
    assert len(store.load(hands.world.id)["cells"]) == before + 2, "one step and one test, however many types"
    at = table["columns"].index("Cell type")
    assert (table.get("of") or len(table["rows"])) > len(work["markers"]), "a row for each type and marker, not one a marker"
    assert len({r[at] for r in table["rows"]} & set(kinds)) >= 1 and "every_cell_type" not in said
    one = _done(hands("scimap_analyze", tool="expression", params={}, between={"by": "arm", "replicate": "patient"},
                      only={named: [kinds[0]]}))
    assert "by_type" in one["every_cell_type"], "a comparison inside one type says all of them are one call"


# -- a hypothesis with no direction --------------------------------------------------------------


def _more_in_g2(path, **kw):
    """The cohort of `test_cohorts_disagree` with its groups' names the other way round: macrophages are more in g2."""
    import anndata as ad

    _planted(path, **kw)
    table = ad.read_h5ad(path)
    table.obs["group"] = table.obs["group"].astype(str).map({"g1": "g2", "g2": "g1"}).astype("category")
    table.write_h5ad(path)
    return path


@pytest.fixture(scope="module")
def cohort(tmp_path_factory):
    root = tmp_path_factory.mktemp("either")
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        patch.setenv("PLEXORA_TELEMETRY", "off")
        patch.setattr(demo_cohort, "write", _more_in_g2)
        with plexora.app.app_context():
            yield demo_cohort.notebook(root, cells=400), root


def test_a_difference_either_way_supports_a_hypothesis_that_supposed_no_direction(cohort, monkeypatch):
    use_data_root(monkeypatch, cohort[1])
    with plexora.app.app_context():
        notebook, by = cohort[0], {"kind": "assistant"}
        held = asked.Expected(notebook, by, tool="composition", between={"by": "group"}, question="Do macrophages differ between the groups?",
                              hypotheses=[{"text": "Macrophages differ between the groups", "row": ["Macrophage"], "expect": "different"}])
        assert held.ids and not held.refused, held.refused
        out = agentsteps.analyze(notebook, "composition", {}, between={"by": "group"}, confirm=True, by=by, on_step=held.heard())
        held.ended(out)
        book = questions.load(notebook)["hypotheses"][held.ids[0]]
        assert book["test"]["expect"] == "different" and book["test"]["group"] is None
        assert "different between group groups, either way" in questions.expectation(book["test"])
        said = next(h for q in questions.ledger(notebook)["questions"] for h in q["hypotheses"] if h["id"] == held.ids[0])
        assert said["effect"]["effect"] > 0, "the test is of a row that goes up: `lower` would read Against"
        assert said["status"] == "supported" and said["word"] != "Against" and said["sign"] == 1, said


def test_no_direction_is_never_against_and_a_direction_still_is():
    from plexora.intelligence.record import verdicts

    row = {"effect": -2.0, "p": .001, "q": .001, "n": 12, "smallest": 6, "unit": "patient", "test": "mannwhitney"}

    def status(sign):
        return verdicts.settle({"h": {"question": "q", "populations": ["Macrophage"], "sign": sign, "row": row}})["h"]["status"]

    assert status(1) == "against" and status(-1) == "supported"
    with pytest.raises(agentsteps.RunError, match="different"):
        questions._declared("nb", {"tool": "composition", "row": ["T"], "expect": "sideways", "between": {"by": "arm"}})  # noqa: SLF001


# -- calls written another way -------------------------------------------------------------------


def test_features_are_markers_wherever_a_list_of_them_goes():
    assert agentsteps._as_called({"features": ["CD3", "CD8"]}, ("markers", "top")) == {"markers": ["CD3", "CD8"]}  # noqa: SLF001
    assert agentsteps._as_called({"markers": ["CD3"]}, ("feature", "within")) == {"feature": "CD3"}  # noqa: SLF001
    assert agentsteps._as_called({"features": ["CD3"], "markers": ["CD8"]}, ("markers",))["features"] == ["CD3"], "two that fit one stay apart"  # noqa: SLF001
    assert agentsteps._settings_named({"features": ["CD3"]}, ["source", "markers"]) == {"markers": ["CD3"]}  # noqa: SLF001
    assert agentsteps._settings_named({"feature": "CD3"}, ["source", "markers"]) == {"markers": ["CD3"]}  # noqa: SLF001
    assert agentsteps._settings_named({"features": ["CD3"]}, ["source"]) == {"features": ["CD3"]}  # noqa: SLF001


def test_a_search_leaves_out_a_setting_it_does_not_have_and_says_so(hands, monkeypatch):  # noqa: F811
    asked_ = {}
    monkeypatch.setattr(lookups, "search", lambda notebook_id, query, **kw: asked_.update(kw, query=query) or {"query": query, "sources": []})
    said = _done(hands("scimap_search_papers", query="regulatory T cells", web=True))
    assert said["ignored"].startswith("web: no setting of this search") and asked_["where"] == "papers"
    assert "ignored" not in _done(hands("scimap_search_papers", query="regulatory T cells", where="web"))


def test_a_call_with_nothing_says_what_a_call_needs(hands):  # noqa: F811
    said = hands("scimap_analyze")
    assert not said["ok"] and "`tool`" in said["error"]["message"] and "`cell_id`" in said["error"]["message"]
