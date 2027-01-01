"""The samples' design read off the values, whatever a column is called (server/designcheck.py, questions.py): what
lines up with the groups, what the images of a group share, and the patient a person named."""

from __future__ import annotations

import pytest

from plexora.plugins.scimap.server import agentsteps, designcheck, profile, questions, store
from plexora.plugins.scimap.tests.test_assistant import _compared, made, world  # noqa: F401


def _rows(n, **columns):
    return {f"i{k}": {c: held(k) for c, held in columns.items()} for k in range(n)}


def _said(rows, said=None):
    return [(w["id"], w["level"], w["columns"]) for w in designcheck.warnings(rows, said)]


def _patient(k):
    return f"P{k}"


# -- what lines up --------------------------------------------------------------------------------


@pytest.mark.parametrize("batch", ["Charge", "ロット", "lote_de_tinción", "x7"])
def test_a_column_that_splits_the_samples_as_the_groups_do_is_seen_whatever_it_is_called(batch):
    rows = _rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], **{batch: lambda k: ("L1", "L2")[k % 2]})
    found = designcheck.warnings(rows)
    assert [(w["id"], w["level"], w["columns"]) for w in found] == [("same_split", "medium", ["arm", batch])]
    assert found[0]["text"].startswith(f"arm and {batch.replace('_', ' ')} split the samples the same way; nothing here can")
    assert "Nobody has said" in found[0]["text"]
    # Listed as a batch by a person, it is one; a list without it says it is not.
    assert _said(rows, {"batches": [batch]}) == [("lined_up", "high", ["arm", batch])]
    assert _said(rows, {"batches": []}) == [("same_split", "low", ["arm", batch])]


def test_a_group_called_none_is_a_group():
    """A value is missing when its cell is empty or not a number, never because its text is the word "none"."""
    rows = _rows(12, patient=_patient, stage=lambda k: ("none", "late")[k % 2], lot=lambda k: ("L1", "L2")[k % 2],
                 note=lambda k: (None, float("nan"), "", "nan")[k % 4])
    assert _said(rows) == [("same_split", "medium", ["stage", "lot"])]
    assert set(designcheck._columns(rows)) == {"patient", "stage", "lot"}  # noqa: SLF001


def test_a_column_named_like_a_batch_that_sits_inside_the_groups_lowers_nothing():
    """Two images a TMA core, every core in one arm: what the images share, not a batch each group is alone in."""
    rows = _rows(12, tma_core=lambda k: f"c{k // 2}", arm=lambda k: "ab"[k // 6])
    found = designcheck.warnings(rows)
    assert [(w["id"], w["level"], w["columns"]) for w in found] == [("lined_up", "medium", ["arm", "tma_core"])]
    assert "12 images share 6 values of tma core" in found[0]["text"]
    rows = _rows(12, patient=lambda k: _patient(k // 2), slide=lambda k: f"s{k // 2}", arm=lambda k: "ab"[k // 6])
    assert _said(rows) == [], "one slide a patient is the patient under another name"


def test_the_same_values_under_another_spelling_are_one_column():
    rows = _rows(12, patient=_patient, arm=lambda k: ("Treated", "Control")[k % 2],
                 arm_label=lambda k: ("treated", "CONTROL ")[k % 2])
    assert _said(rows) == [("same_split", "low", ["arm", "arm_label"])]


def test_the_batches_a_person_listed_are_the_ones_that_hold_a_comparison_down():
    rows = _rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], response=lambda k: "yn"[k % 2],
                 block=lambda k: "uv"[k % 2])
    assert {(i, level) for i, level, _c in _said(rows)} == {("same_split", "medium")}, "nobody said: held softly"
    said = _said(rows, {"batches": ["block"]})
    assert ("lined_up", "high", ["arm", "block"]) in said and ("same_split", "low", ["arm", "response"]) in said
    assert all(level != "high" for _, level, _c in _said(rows, {"batches": []}))


# -- what the images share ------------------------------------------------------------------------


@pytest.mark.parametrize("unit", ["MRN", "Proband", "患者", "block"])
def test_images_that_share_a_value_inside_a_group_are_counted_whatever_the_column_is_called(unit):
    rows = _rows(12, **{unit: lambda k: f"m{k // 3}"}, arm=lambda k: "ab"[k // 6])
    assert designcheck.nested(rows, "arm") == [(unit, 4, 12)]
    found = designcheck.warnings(rows)
    assert [(w["id"], w["level"]) for w in found] == [("lined_up", "medium")] and f"4 values of {unit}" in found[0]["text"]
    # Named by a person, it is the patient: the groups are counted by it.
    found = designcheck.warnings(rows, {"unit": unit})
    assert [(w["id"], w["level"]) for w in found] == [("few_patients", "high")] and "a has 2" in found[0]["text"]


def test_a_column_that_spans_two_groups_or_holds_one_image_a_value_is_not_shared():
    rows = _rows(12, site=lambda k: f"s{k % 4}", slide=lambda k: f"x{k}", arm=lambda k: "ab"[k // 6])
    assert designcheck.nested(rows, "arm") == []


def _verdict(monkeypatch, samples, said=None):
    body = _compared([["beta", "early", 3., 2., 4., 7.5, .0003, .001]], ("late", "early"))
    monkeypatch.setattr(questions, "_answer", lambda *a, **k: {
        "cell": {"tool": "compare"}, "body": body, "started_at": 2., "state": "done", "why": None})
    monkeypatch.setattr(questions, "_changed", lambda *a: False)
    monkeypatch.setattr(store, "load", lambda notebook: {})
    monkeypatch.setattr("plexora.plugins.scimap.server.tools._sample_rows", lambda document: samples)
    monkeypatch.setattr(designcheck, "declared", lambda notebook: dict(said or {}))
    held = {"id": "h", "question": "q", "ran": {"cell": "a", "answer": "b"}, "test": {
        "tool": "composition", "params": {}, "row": ["beta"], "expect": "less", "group": "late", "declared_at": 1.,
        "between": {"by": "stage", "replicate": "imageid"}}}
    v = questions._verdicts("n", {"hypotheses": {"h": held}}, {})["h"]  # noqa: SLF001
    _verdict.last = v
    return v["status"], questions._said(held, v)  # noqa: SLF001


def _tissue(column, each):
    return {f"{g}{i}": {"stage": g, column: f"{g}{i // each}"} for g in ("late", "early") for i in range(8)}


@pytest.mark.parametrize("column", ["MRN", "Proband", "患者"])
def test_a_test_that_counted_images_says_what_they_share_under_any_name(monkeypatch, column):
    status, said = _verdict(monkeypatch, _tissue(column, 2))
    assert status == "supported", "a count holds nothing down by itself"
    assert f"16 images share 8 values of {column}" in said, said
    # One image a value: nothing is shared, nothing is said.
    assert "share" not in _verdict(monkeypatch, _tissue(column, 1))[1]


@pytest.mark.parametrize("column", ["MRN", "患者"])
def test_the_patient_a_person_named_is_the_sample_under_any_name(monkeypatch, column):
    status, said = _verdict(monkeypatch, _tissue(column, 2), {"unit": column})
    assert status == "unsettled" and "patient as the sample" in said, said
    status, said = _verdict(monkeypatch, _tissue(column, 8), {"unit": column})
    assert status == "too_few" and "come from 1 patient" in said, said


@pytest.mark.parametrize("batch", ["Charge", "ロット"])
def test_groups_that_are_another_column_hold_the_verdict_and_name_it(monkeypatch, batch):
    samples = {f"{g}{i}": {"stage": g, batch: f"lot {g}", "patient": f"{g}{i}"} for g in ("late", "early") for i in range(8)}
    from plexora.intelligence.belief import shown
    from plexora.plugins.scimap.server import words

    # Nobody said what the column is: the result is held at "Weak", and the reason names both columns.
    status, said = _verdict(monkeypatch, samples)
    reason = f"stage and {batch} split the samples the same way; nothing here can tell them apart."
    assert status == "unsettled" and reason in said, said
    assert shown.of(_verdict.last) == "weak" and words.why("weak", _verdict.last).startswith(reason)
    # A person listed it as a batch: however large the difference, the data cannot say.
    status, said = _verdict(monkeypatch, samples, {"batches": [batch]})
    assert status == "unsettled" and f"its own {batch}" in said, said
    assert shown.of(_verdict.last) == "too_little"
    # A person's list of batches leaves it out: it is not one, and nothing is held.
    assert _verdict(monkeypatch, samples, {"batches": []})[0] == "supported"
    # Inside the groups, two images a value: no hold.
    samples = {i: {**r, batch: f"{r['stage']}{k // 2}"} for k, (i, r) in enumerate(samples.items())}
    assert _verdict(monkeypatch, samples)[0] == "supported"


# -- through a notebook ---------------------------------------------------------------------------


def test_what_a_person_said_of_the_design_is_read_from_the_profile(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import tools

    from plexora.plugins.scimap.server import study

    if not study.available():
        pytest.skip("no study record without SCIMAP Pro")
    study.ensure(world.id)
    rows = _rows(12, MRN=lambda k: f"m{k // 3}", arm=lambda k: "ab"[k // 6], Charge=lambda k: "uv"[k // 6])
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    assert designcheck.declared(world.id) == {}
    caution = agentsteps._caution(world.id, {"by": "arm"})  # noqa: SLF001
    assert caution and "Charge" in caution and "Nobody has said whether either is a batch" in caution
    profile.of(world.id)
    line = next(ln for ln in profile.about(world.id)["lines"] if ln.get("key") == "batches")
    assert (line["text"], line["said"], line["edit"]["part"]) == ("Not said", False, "batches")
    held = profile.of(world.id)
    with monkeypatch.context() as read:
        read.setattr(profile, "of", lambda _id: {**held, "design": {**held["design"], "value": {**held["design"]["value"], "batches": ["Charge"]}}})
        line = next(ln for ln in profile.about(world.id)["lines"] if ln.get("key") == "batches")
        assert (line["text"], line["said"], line["known"]) == ("Not said. A guess: Charge", False, False), "not read as none"
    with pytest.raises(ValueError, match="No sample column is called lot"):
        profile.correct(world.id, "design", {"batches": ["lot"]})
    profile.correct(world.id, "design", {"batches": ["charge"]})
    assert designcheck.declared(world.id) == {"batches": ["Charge"]}, "the column as the data spells it"
    assert "its own Charge" in agentsteps._caution(world.id, {"by": "arm"})  # noqa: SLF001
    line = next(ln for ln in profile.about(world.id)["lines"] if ln.get("key") == "batches")
    assert (line["text"], line["said"]) == ("Charge", True)
    profile.correct(world.id, "design", {"unit": "MRN", "batches": []})
    assert designcheck.declared(world.id) == {"unit": "MRN", "batches": []}
    assert next(ln for ln in profile.about(world.id)["lines"] if ln.get("key") == "batches")["text"] == "None"
    assert agentsteps._caution(world.id, {"by": "arm"}) is None  # noqa: SLF001
    assert {w["id"] for w in designcheck.of(world.id) if w["level"] == "high"} == {"few_patients"}


# -- what a hypothesis is, from its declared test -------------------------------------------------


def test_a_hypothesis_with_a_declared_test_is_what_the_test_says_whatever_its_words():
    from plexora.plugins.scimap.server import record

    facts = {"markers": ["PD1"], "populations": ["CD8 T cell", "Macrophage"], "dataset": "d1", "modality": "imaging",
             "levels": {"response": ["R", "NR"], "site": ["primary", "metastatic"]}, "patient_column": "MRN", "unit": "MRN"}
    between = {"tool": "composition", "row": ["CD8 T cell"], "expect": "higher", "group": "R",
               "between": {"by": "response"}}
    near = {"tool": "interaction", "row": ["CD8 T cell", "Macrophage"], "expect": "more"}
    kept = ("relation", "direction", "subject", "object", "scope", "required_tier", "identity_fp", "scope_fp")
    for test, tier in ((between, "cohort"), (near, "within-image")):
        plain = record._fields({"text": "h", "test": test}, facts)  # noqa: SLF001
        assert plain["required_tier"] == tier
        for text in ("CD8 T cells drive survival in metastatic melanoma, lower in NR", "Macrophage near PD1 cause relapse",
                     "CD8 T 細胞は応答群で多い", "Mehr CD8-T-Zellen bei Ansprechen"):
            said = record._fields({"text": text, "test": test}, facts)  # noqa: SLF001
            assert {k: said[k] for k in kept} == {k: plain[k] for k in kept}, text
    said = record._fields({"text": "h", "test": between}, facts)  # noqa: SLF001
    assert said["scope"] == {"dataset": "d1", "comparator": "response", "unit": "mrn", "modality": "imaging",
                             "contrast": {"higher": "R", "lower": "NR"}}
    # With no test there is only the sentence: what it does not say is unknown.
    bare = record._fields({"text": "Mehr CD8-T-Zellen bei Ansprechen"}, facts)  # noqa: SLF001
    assert (bare["relation"], bare["required_tier"]) == ("unknown", "unknown")
