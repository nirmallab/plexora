"""The Research page says of a result what its step says (server/cards.py reads server/howtested.py), and never more
than the statistics hold: a pair against shuffled labels is not solid, a difference nobody tested offers a test, the
same patients in both groups are compared with themselves, and a comparison that was refused says why."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import adapter, headlines, notebooks, questions, tools  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, use_data_root, world  # noqa: E402, F401
from plexora.plugins.scimap.tests.test_study_record import _asked  # noqa: E402

COMPARE = {"source": "phenotype", "by": "arm", "confirmed": True}


def _cards(notebook_id, client):
    research = client.get(f"/plugins/scimap/api/notebooks/{notebook_id}/questions?findings=1").json["ledger"]["research"]
    return research, {c["cell_id"]: c for c in research["findings"]}


def _rows(card):
    return {r["label"]: r.get("text") for r in card["evidence"]["rows"]}


def test_a_card_says_what_its_step_says_of_the_test(world):  # noqa: F811
    world.clear()
    step, job = demo_cohort.step(world.id, "compare", {**COMPARE, "replicate": "patient"})
    assert job["status"] == "done"
    _, cards = _cards(world.id, world.client)
    card, rows = cards[step], _rows(cards[step])
    label = card["title"].split(" cells are")[0]
    how = notebooks.summary(world.id, step)["how_tested"]
    assert how["feature"] == label, "the card leads with the step's leading row"
    assert rows["Test"] == f"Responder against non-responder, each patient counted once ({how['test_words']}), 6 and 6 patients"
    assert how["test_words"] == "Mann–Whitney test" and [g["n"] for g in how["groups"]] == [6, 6]
    assert rows["Chance"] == f"p {headlines.p_text(how['p_adjusted'])}, allowing for the {how['tests_in_family']} comparisons in this step"
    assert f"{headlines.p_text(how['p_adjusted'])} after correcting for {how['tests_in_family']} tests" in how["text"]
    assert card["tested"] == f"Tested in {how['n']} patients" and card["page"] == "Solid"


def test_pairs_against_shuffled_labels_are_never_solid_and_say_their_chance_model(world):  # noqa: F811
    world.clear()
    for tool in ("interaction", "distance"):
        step, job = demo_cohort.step(world.id, tool)
        assert job["status"] == "done"
    research, _ = _cards(world.id, world.client)
    assert len(research["findings"]) >= 2
    for card in research["findings"]:
        assert card["page"] in ("Hint", "No difference seen"), card
        # What was seen and no p (owner, 2027-01-01): no Chance row, "Seen in", and a title that names no relation.
        assert _rows(card)["Test"] == "Against shuffled labels, 12 images" and "Chance" not in _rows(card)
        assert card["tested"] == "Seen in 12 images" and "sit together" not in card["title"] and "keep apart" not in card["title"]
    titles = {c["title"] for c in research["findings"] if c["page"] == "No difference seen" and c["evidence"]["rows"][0]["label"] == "Test"}
    assert titles <= {"No pair of cell types stands out from chance.", "No pair of cell types is closer or farther apart than chance."}


def test_groups_set_side_by_side_with_no_test_are_a_not_tested_card_that_offers_one(world):  # noqa: F811
    world.clear()
    step, job = demo_cohort.step(world.id, "fold_change", {"by": "arm"})
    assert job["status"] == "done"
    _, cards = _cards(world.id, world.client)
    card = cards[step]
    assert (card["page"], card["tested"]) == ("Not tested", None)
    assert card["title"] == "Macrophage cells are about half as common in responder as in non-responder."
    assert card["sentence"] == "Seen in the data, with no test behind it yet."
    assert card["action"] == {"do": "ask", "label": "Test this", "step": {"cell_id": step, "number": 2, "name": "Fold change"}}
    assert [r["label"] for r in card["evidence"]["rows"]] == ["Result", "From"], "no Test and no Chance row: there was none"


def test_a_refused_comparison_says_why_on_the_step_and_on_the_hypothesis_it_was_for(world, monkeypatch):  # noqa: F811
    world.clear()
    real = tools._sample_rows  # noqa: SLF001

    def one_patient_in_both(document):
        rows = {k: dict(v) for k, v in real(document).items()}
        a = next(i for i, r in rows.items() if r["arm"] == "responder")
        b = next(i for i, r in rows.items() if r["arm"] != "responder")
        rows[b]["patient"] = rows[a]["patient"]
        return rows

    monkeypatch.setattr(tools, "_sample_rows", one_patient_in_both)
    with pytest.raises(adapter.RunError) as refused:
        demo_cohort.step(world.id, "compare", dict(COMPARE))
    assert refused.value.detail["reason"] == "unit_in_several_groups" and "has images in both" in refused.value.message
    # The step is on the page, not run, and the page gets the reason with a title when it is run from there.
    step = next(c for c in world.cells() if c["tool"] == "compare")
    assert step["state"] == "idle"
    said = world.client.post(f"{world.base}/cells/{step['id']}/run", json={})
    assert said.status_code == 400 and said.json["title"] == "One patient, several groups"
    # A hypothesis tested that way did not run, says why, and can be tested again; nothing is a finding.
    _q, h = _asked(world.id)
    questions.test(world.id, h, by={"kind": "person", "role": "result"})
    research, cards = _cards(world.id, world.client)
    assert all(c["kind"] == "step" and c["page"] == "Not tested" for c in cards.values()), "only what was described"
    waiting, = research["ideas"]["sections"][0]["cards"]
    assert waiting["page"] == "Did not run" and "has images in both non-responder and responder" in waiting["sentence"]
    assert waiting["action"]["label"] == "Test this"


@pytest.fixture(scope="module")
def twice(made):  # noqa: F811
    """Nine patients, each with one image in each arm."""
    import plexora

    _world, root = made
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        with plexora.app.app_context():
            return demo_cohort.notebook(root, name="twice", patients=18, cells=200, each=2)


def test_the_same_patients_in_both_groups_read_as_compared_with_themselves(world, twice):  # noqa: F811
    step, job = demo_cohort.step(twice, "compare", dict(COMPARE))
    assert job["status"] == "done", job
    how = notebooks.summary(twice, step)["how_tested"]
    assert (how["paired_by"], how["n"], how["test_words"]) == ("patient", 9, "Wilcoxon signed-rank test")
    assert "each patient compared with itself" in how["text"]
    _, cards = _cards(twice, world.client)
    card, rows = cards[step], _rows(cards[step])
    assert card["tested"] == "Tested in 9 patients, each compared with itself"
    assert rows["Test"] == "Responder against non-responder of the same patients (Wilcoxon signed-rank test), 9 patients"
    assert rows["Chance"].startswith(f"p {headlines.p_text(how['p_adjusted'])}")


def test_a_summary_cell_keeps_how_its_steps_were_tested(world):  # noqa: F811
    """The closing answer of a turn is shown as a summary cell: the line under an answer is under it too."""
    from plexora.plugins.scimap.server import store

    world.clear()
    said = world.settled(world.ask("Which cells sit next to each other?"))
    under = next(e for e in said["events"] if e["event"] == "tested")["steps"]
    compare = next(c["id"] for c in world.cells() if c["tool"] == "compare")
    assert under[compare]["text"].startswith("Mann–Whitney test over 12 patients")
    # The pairs against shuffled labels have a line too since 2027-01-01, and it says it describes the images.
    pairs = [r for c, r in under.items() if c != compare]
    assert all(r["describes"] and r["text"].startswith("Against shuffled labels in each image. ") and r["p"] is None for r in pairs), under
    assert store.load(world.id)["summaries"][-1]["tested"] == under


def test_in_execution_mode_a_step_used_as_it_stood_is_said_under_the_answer_too(world):  # noqa: F811
    world.clear()
    world.settled(world.ask("Show the composition"))
    compare = next(c["id"] for c in world.cells() if c["tool"] == "compare")
    world.client.patch(world.base + "/assistant", json={"work": "execution"})
    try:
        said = world.settled(world.ask("Investigate what separates the arms"))  # its closing words cite no step
    finally:
        world.client.patch(world.base + "/assistant", json={"work": "intelligence"})
    assert [e["stage"] for e in said["events"] if e["event"] == "step" and e["cell_id"] == compare][-1] == "reused"
    assert compare in [e for e in said["events"] if e["event"] == "tested"][-1]["steps"]


def test_images_counted_where_nothing_says_whose_they_are_hold_the_card_at_hint(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import agentsteps

    world.clear()
    step, job = demo_cohort.step(world.id, "compare", {**COMPARE, "replicate": "imageid"})
    assert job["status"] == "done"
    assert _cards(world.id, world.client)[1][step]["page"] == "Solid", "a column named for the patient is there"
    monkeypatch.setattr(tools, "unit_said", lambda document, work, roles: False)
    card = _cards(world.id, world.client)[1][step]
    assert (card["page"], card["shown"]) == ("Hint", "one_cohort")
    assert card["checks"] == [{"text": agentsteps.IMAGES_AS_SAMPLES, "fact": True}]
    assert agentsteps.IMAGES_AS_SAMPLES == "Each image counted as one sample. No column says which images are one patient."
