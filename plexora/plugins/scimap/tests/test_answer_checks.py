"""An answer held to the steps it cites, and the samples' design said first (server/answercheck.py, designcheck.py)."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import agentsteps, answercheck, assistant, designcheck, notebooks  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401

BETWEEN = {"by": "arm", "replicate": "patient"}


@pytest.fixture
def steps(made, monkeypatch):  # noqa: F811
    """Composition and interaction, each compared between the arms, made once: `check` and `{name: step number}`."""
    from tests.helpers import use_data_root

    world, root = made
    use_data_root(monkeypatch, root)
    if len(world.cells()) != 5:
        world.clear()
        demo_cohort.step(world.id, "interaction")
        for tool in ("composition", "interaction"):
            agentsteps.analyze(world.id, tool, {}, between=BETWEEN, confirm=True)
    out = {}
    for i, c in enumerate(world.cells(), 1):
        name = c["tool"]
        if name == "compare":
            name = "shares" if "Macrophage" in notebooks.summary(world.id, c["id"])["headline"]["strong"] else "pairs"
        out[name] = i
    return lambda text, facts=None: answercheck.check(world.id, text.format(**out), facts), out


def _kinds(said):
    return [s["kind"] for s in said["sentences"]]


def _rules(said):
    return [d["rule"] for d in said["doubts"]]


@pytest.mark.parametrize("text, kinds", [
    # What good answers look like: nothing to doubt.
    ("Macrophages take half the share in responders: 0.49 times that in non-responders [step {shares}]. This suggests "
     "a less inflamed tumor.", ["tested", "reading"]),
    ("Tumor cells are the largest group, 27% of cells [step {composition}].", ["observed"]),
    ("B cells sit next to CD4 T cells 3.5 times as often in responders [step {pairs}].", ["tested"]),
    ("Macrophages are 10 points lower in responders, with an adjusted p of 0.02 [step {shares}].", ["tested"]),
    ("Macrophages are 51% lower in responders [step {shares}].", ["tested"]),
    ("About 25% of cells are tumor [step {composition}].", ["observed"]),
    ("I counted each patient as one sample. Tumor cells avoid each other a little: 0.87 times chance [step "
     "{interaction}].", ["assumed", "observed"]),   # against shuffled labels a pair's number is seen, not tested (2027-01-01)
    ("Macrophages often carry CD163 [src_1a2b3c]. In 1,204 tumors they predicted survival [src_1a2b3c].", ["known", "known"]),
    ("CD8 T cells and Ki-67 were not compared. More patients would settle it.", [None, None]),
    ("Macrophages are fewer in responders [step {composition}]. Each group is only 6 patients, too few to be sure.",
     ["observed", None]),
])
def test_a_sound_answer_is_left_alone(steps, text, kinds):
    said = steps[0](text)
    assert said["doubts"] == [] and _kinds(said) == kinds, said


@pytest.mark.parametrize("text, rule, words", [
    ("Tumor cells are 61.3% of cells [step {composition}].", "number", "61.3% is not in step {composition}."),
    ("B cells sit next to CD4 T cells 3.5 times as often in responders [step {shares}].", "number", "step {pairs} "),
    ("Tumor cells are significantly the largest group [step {composition}].", "statistic", "tested nothing"),
])
def test_what_the_steps_do_not_hold_is_doubted(steps, text, rule, words):
    said = steps[0](text)
    assert _rules(said) == [rule], said
    assert words.format(**steps[1]) in said["doubts"][0]["why"], said


@pytest.mark.parametrize("text", [
    "Tumor cells significantly avoid each other [step {interaction}].",
    "Tumor cells avoid each other, with an adjusted p of 0.004 across the patients [step {interaction}]."])
def test_a_pairs_p_against_chance_told_as_evidence_is_doubted(steps, text):
    """Inside images nearly any pair of real tissue passes that test (owner, 2027-01-01): the reader is told, and the
    answer is not sent back."""
    said = steps[0](text)
    assert [(d["rule"], d["outcome"]) for d in said["doubts"]] == [("pair_p", "unresolved")], said
    assert "its p is no evidence" in said["doubts"][0]["why"] and said["doubts"][0]["steps"] == [steps[1]["interaction"]]


def test_a_p_of_pairs_compared_between_groups_is_not_doubted(steps):
    body = notebooks.summary
    said = steps[0]("B cells and CD4 T cells are neighbors more often in responders, though not significantly [step {pairs}].")
    assert "pair_p" not in _rules(said) and body, said


def test_a_number_its_step_does_not_show_comes_with_its_parts_for_the_page(steps):
    """The page says it as a sentence of its own: the number and the steps held against it, apart from the words."""
    doubt = steps[0]("Tumor cells are 61.3% of cells [step {composition}].")["doubts"][0]
    assert (doubt["says"], doubt["steps"]) == ("61.3%", [steps[1]["composition"]]), doubt


@pytest.mark.parametrize("text, step", [
    ("Macrophages are lower in responders than in non-responders [step {composition}].", "composition"),
    ("Macrophages drive the difference in response [step {shares}].", "shares")])
def test_more_than_a_test_behind_it_is_for_a_second_scientist_not_for_code(steps, text, step):
    """Whether words go beyond their evidence is a judgment: nothing is doubted, and the draft is read (review.py)."""
    said = steps[0](text)
    assert said["doubts"] == [] and str(steps[1][step]) in map(str, said["reach"]), said


@pytest.mark.parametrize("text", [
    "Tumor cells may be significantly the largest group [step {composition}].",
    "The largest group is likely tumor, a significant trend (p = 0.03) [step {composition}]."])
def test_careful_wording_does_not_excuse_a_statistic_no_test_gave(steps, text):
    said = steps[0](text)
    assert [(d["rule"], d["outcome"]) for d in said["doubts"] if d["rule"] == "statistic"] == [("statistic", "contradicted")], said


def test_a_test_over_few_samples_is_a_test(world, monkeypatch):  # noqa: F811
    """Five images with adjusted p values were tested: how much that is worth is the writer's to weigh, with the count."""
    pairs = [{"from": "a", "to": "b", "log_ratio": -1.5, "above": 0, "n_images": 5, "p_adjusted": 0.04}]
    body = {"headline": "a avoids b, adjusted p 0.04", "unit": {"unit": "image", "n": 5}, "pairs": pairs}
    monkeypatch.setattr(notebooks, "summary", lambda nb, cid: body)
    held = answercheck._Step(world.id, 3, {"id": "c_x", "tool": "interaction"})  # noqa: SLF001
    assert held.tested and not held.between
    assert agentsteps._few(body) == "5 images behind this."  # noqa: SLF001
    none = {**body, "pairs": [{**pairs[0], "p_adjusted": None}]}
    monkeypatch.setattr(notebooks, "summary", lambda nb, cid: none)
    assert not answercheck._Step(world.id, 3, {"id": "c_x", "tool": "interaction"}).tested  # noqa: SLF001


def test_groups_are_named_by_the_data_and_no_list_hides_them(world, monkeypatch):  # noqa: F811
    """Groups called Tumor and Normal were never seen as compared: both words were on a list of common ones."""
    from plexora.plugins.scimap.server import store, tools

    rows = _rows(12, patient=_patient, tissue=lambda k: ("Tumor", "Normal")[k % 2], site=lambda k: ("Non-responder", "肝")[k % 2])
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    groups = answercheck._groups(store.load(world.id))  # noqa: SLF001
    assert {"tumor", "normal", "non responder", "肝"} <= groups
    compares = lambda s: answercheck._compares(s, groups)  # noqa: E731, SLF001
    assert compares("CD8 T cells are higher in Tumor than in Normal samples.")
    assert compares("Macrophages are fewer in non-responders.") and compares("CD8 T cells are higher in 肝.")
    assert not compares("Tumor samples have 27% CD8 T cells."), "a group is named and nothing is compared"
    assert not compares("CD8 T cells are the largest group of cells."), "no group of samples is named"
    assert not compares("Abnormal cells are higher here."), "a name inside another word is not the group"
    # Groups the data calls R and NR: no list of arm words finds "responders", the step the sentence cites does.
    assert not answercheck._compares("Macrophages are lower in responders.", frozenset())  # noqa: SLF001
    assert answercheck._compares("Macrophages are lower in responders.", frozenset(), True)  # noqa: SLF001
    assert not answercheck._compares("Responders have 27% macrophages.", frozenset(), True), "nothing is compared"  # noqa: SLF001


def test_what_the_writer_was_told_about_the_data_needs_no_step(steps):
    text = "There are 2,400 cells from 12 patients [step {pairs}]. The panel has 48 markers."
    assert _rules(steps[0](text, {"cells": 2400, "n_markers": 48})) == []
    assert _rules(steps[0]("The panel has 48 markers. Tumor is 27% [step {composition}].")) == ["number"]


def test_an_answer_with_no_step_behind_it_is_not_checked_for_numbers(steps):
    said = steps[0]("I can compare 48 markers. What would you like to know?")
    assert said["doubts"] == [] and _kinds(said) == [None, None]


def test_sentences_keep_their_citations():
    assert answercheck.sentences("**A** is up. [step 4]\n\n- B, e.g. in 2.5% of cells [steps 4 and 5]. C is not.\n| a | b |") == [
        "A is up. [step 4]", "B, e.g. in 2.5% of cells [steps 4 and 5].", "C is not."]
    assert answercheck.cited("x [steps 4, 6-8 and 10]") == [4, 6, 7, 8, 10]


# -- the design of the samples ---------------------------------------------------------------------


def _rows(n, **columns):
    return {f"i{k}": {c: held(k) for c, held in columns.items()} for k in range(n)}


def _patient(k):
    return f"P{k}"


@pytest.mark.parametrize("rows, said", [
    (_rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], batch=lambda k: "xy"[k // 2 % 2]), []),
    (_rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], slide=lambda k: f"s{k}"), []),
    (_rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], batch=lambda k: "xy"[k % 2]), [("same_split", "medium")]),
    (_rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], batch=lambda k: f"b{k % 4}"), [("lined_up", "medium")]),
    (_rows(12, patient=lambda k: _patient(k // 4), stage=lambda k: "abc"[k // 4]), [("few_patients", "high")]),
    (_rows(2, patient=_patient, arm=lambda k: "ab"[k]), [("few_patients", "high")]),
    (_rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], response=lambda k: "yn"[k % 2]), [("same_split", "medium")]),
    (_rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], Arm=lambda k: "AB"[k % 2]), [("same_split", "low")]),
    (_rows(3, patient=lambda k: "P", arm=lambda k: "ab"[k % 2]), [("one_patient", "high")]),
    (_rows(1, patient=_patient), [("one_image", "high")]),
    ({}, []),
])
def test_the_design_is_judged_from_the_sample_details(rows, said):
    assert [(w["id"], w["level"]) for w in designcheck.warnings(rows)] == said


def test_the_outline_says_what_is_wrong_with_the_design(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.server import tools

    assert "design" not in agentsteps.outline(world.id)["data"]
    rows = _rows(12, patient=_patient, arm=lambda k: "ab"[k % 2], batch=lambda k: "xy"[k % 2])
    monkeypatch.setattr(tools, "_sample_rows", lambda document: rows)
    held = agentsteps.outline(world.id)["data"]["design"]
    assert len(held) == 1 and "arm and batch split the samples the same way" in held[0]


# -- through a conversation ------------------------------------------------------------------------


def test_the_answers_check_is_kept_and_the_model_is_told_what_was_doubted(world, monkeypatch):  # noqa: F811
    from plexora.plugins.scimap.tests import demo_assistant

    def wrong(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_analyze", {"tool": "composition", "params": {}, "views": []}))
        return f"Tumor cells are 61.3% of cells [step {demo_assistant.results(body)[0]['step']}]."

    heard = []

    def next_time(body, state):
        heard.append(str(body["messages"]))
        return "Tumor cells are the largest group."

    brain, answers = demo_assistant.Brain([("again", next_time), ("tumor", wrong)]), demo_assistant.Brain.__call__
    monkeypatch.setattr(demo_assistant.Brain, "__call__", lambda self, packet, body: answers(brain, packet, body))
    chat = world.ask("How much tumor is there?")
    assert "checks" in {e["event"] for e in world.settled(chat)["events"]}
    checks = [e for e in assistant.service(world.id).store.events(chat) if e["event"] == "checks"]
    assert len(checks) == 1 and [d["rule"] for d in checks[0]["doubts"]] == ["number"]
    assert checks[0]["sentences"][0]["kind"] == "observed"
    world.settled(world.ask("Say it again", conversation=chat))
    assert "61.3% is not in step" in heard[-1]
    told = heard[-1].count("61.3% is not in step")
    world.settled(world.ask("And again", conversation=chat))
    # Told once after the answer (and once before it, when the answer check asked for it again), never again.
    assert told in (1, 2) and heard[-1].count("61.3% is not in step") == told


def test_the_pages_own_words_are_never_doubted(world):  # noqa: F811
    """What the notebook itself says of its steps holds against them: a check that doubts these is wrong."""
    from plexora.plugins.scimap.server import story

    for tool, between in (("composition", BETWEEN), ("interaction", BETWEEN), ("distance", BETWEEN), ("expression", None),
                          ("neighborhoods", None)):
        agentsteps.analyze(world.id, tool, {}, between=between, confirm=True)
    numbers = {c["id"]: i for i, c in enumerate(world.cells(), 1)}
    said, wrong = 0, []
    for h in story.highlights(world.id):
        text = f"{h['title']}. {h['detail'] or ''}".strip()
        said += 1
        wrong += [(text, d) for d in answercheck.check(world.id, f"{text} [step {numbers[h['cell_id']]}]")["doubts"]]
    for c in world.cells():
        if c["tool"] != "prepare":
            head = notebooks.summary(world.id, c["id"]).get("headline")
            text = agentsteps._text(head)  # noqa: SLF001
            said += 1
            wrong += [(text, d) for d in answercheck.check(world.id, f"{text} [step {numbers[c['id']]}]")["doubts"]]
    assert said >= 12 and wrong == [], wrong


# -- a tool's reply states facts -------------------------------------------------------------------


def test_a_comparison_of_shares_says_what_its_ratio_is_and_gives_no_order(steps, made):  # noqa: F811
    world = made[0]  # noqa: F811
    cells = world.cells()
    shares = agentsteps.digest(world.id, cells[steps[1]["shares"] - 1]["id"])
    assert shares["notes"][0] == agentsteps._RATIO and shares["tested_between_samples"] is True  # noqa: SLF001
    pairs = agentsteps.digest(world.id, cells[steps[1]["pairs"] - 1]["id"])
    assert agentsteps._RATIO not in pairs["notes"], "by what the step measured, not by a word of its headline"  # noqa: SLF001
    assert agentsteps.digest(world.id, cells[steps[1]["composition"] - 1]["id"])["tested_between_samples"] is False


def test_replies_carry_no_orders():
    import inspect

    source = inspect.getsource(agentsteps)
    for order in ("say so in the answer", "say_first", "Never judge", "never one as the other", "Until then describe",
                  "can hardly come out"):
        assert order not in source, order


def _interval(world, number):
    """A compared row's interval as its table holds it (not the row the headline tells), with the row's name: `(name, low, high)`, on the table's scale."""
    table = notebooks.summary(world.id, world.cells()[number - 1]["id"])["table"]
    at = {c["key"]: i for i, c in enumerate(table["columns"])}
    row = table["rows"][1]  # the first row's interval is in the headline, as times
    return row[0], row[at["lo"]], row[at["hi"]]


def test_an_interval_told_as_times_is_found_in_the_log2_the_table_holds(steps, made):  # noqa: F811
    """Live, 2027-01-01: "0.87 to 1.14" was doubted. The table held the interval as log2 (-0.2 to 0.19) under columns
    named "95% low" and "95% high": the scale is the row's (`questions.tested_rows`), not a word in a column's name."""
    check, at = steps
    name, low, high = _interval(made[0], at["shares"])
    said = check(f"{name}: the interval of the ratio runs from {2 ** low:.2f} to {2 ** high:.2f} [step {{shares}}].")
    assert said["doubts"] == [], said
    # The reverse: the same bounds in another logarithm.
    import math

    said = check(f"{name}: the log10 interval runs from {low * math.log10(2):.3f} to {high * math.log10(2):.3f} [step {{shares}}].")
    assert said["doubts"] == [], said


@pytest.mark.parametrize("name, value, held", [
    ("log2 ratio", 3.0, 8.0), ("Difference (log10)", 2.0, 100.0), ("ln fold", 1.0, 2.718281828), ("logFC", 1.0, 2.0),
    ("logFC", 1.0, 10.0), ("catalog size", 3.0, None)])
def test_a_column_is_read_on_the_scale_its_name_states(name, value, held):
    """log2, log10 and ln are each undone with their own base; a logged column that names no base may be any of them; a
    name that only holds the letters is no logarithm."""
    found: list = []
    answercheck._walk({"columns": [{"key": "k", "label": name}], "rows": [[value]]}, found)  # noqa: SLF001
    numbers = answercheck._sorted(found)  # noqa: SLF001
    if held is None:
        assert numbers == [1.0, 3.0], numbers
    else:
        assert answercheck._near(held, 3, numbers, False), numbers  # noqa: SLF001
        assert name == "logFC" or not answercheck._near({8.0: 1000.0, 100.0: 4.0, 2.718281828: 2.0}[held], 3, numbers, False), numbers  # noqa: SLF001


def test_a_zone_against_chance_told_as_significant_is_doubted_as_a_pair_is(made, monkeypatch):  # noqa: F811
    """Any step set against chance inside each image, by the key its contract carries (`headlines.seen_against`)."""
    from tests.helpers import use_data_root

    from plexora.plugins.scimap.server import headlines

    world, root = made
    use_data_root(monkeypatch, root)
    cell, _ = demo_cohort.step(world.id, "proximity", {"types": ["B cell", "CD4 T cell"], "radius": 30, "replicate": "patient"})
    try:
        body = notebooks.summary(world.id, cell)
        if not body["contract"].get("chance_model"):
            pytest.skip("this SCIMAP Pro does not set a zone against chance")
        assert body["contract"]["chance_model"] == headlines.REACH and "p_adjusted" not in body["contract"]
        line = body["headline"]["strong"] + body["headline"]["rest"]
        assert "what chance gives" in line and " p " not in line and headlines.INSIDE_SAID in [n["text"] for n in body["notes"]]
        digest = agentsteps.digest(world.id, cell)
        assert digest["tested_between_samples"] is False and " p " not in digest["result"]
        assert not [c for c in digest["table"]["columns"] if str(c).casefold() in ("p", "adjusted p")]
        number = [c["id"] for c in world.cells()].index(cell) + 1
        said = answercheck.check(world.id, f"B cells and CD4 T cells significantly share a zone [step {number}].")
        assert [(d["rule"], d["outcome"]) for d in said["doubts"]] == [("pair_p", "unresolved")], said
        assert said["doubts"][0]["why"].startswith(f"Step {number} is set against chance inside each image.")
        plain = answercheck.check(world.id, f"The zone where B cells and CD4 T cells meet is larger than chance gives [step {number}].")
        assert "pair_p" not in _rules(plain), plain
    finally:
        notebooks.apply_ops(world.id, [{"op": "remove_cell", "id": cell}])
