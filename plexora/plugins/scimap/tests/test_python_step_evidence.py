"""A Python step's test in the study's record (pystep.test_of, door.py, journal.SCRIPT): read by code from the table the
run left, counted as an attempt, a hypothesis's test only when declared first, and a description otherwise."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.intelligence.belief import attempts  # noqa: E402
from plexora.plugins.scimap.server import agentsteps, door, notebooks, pystep, questions, record, store, study  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401

if not study.available():
    pytest.skip("this SCIMAP Pro keeps no study record", allow_module_level=True)

#: Each patient's share of a type, compared between the arms with one value a patient: the test shape.
TEST = '''from scipy.stats import mannwhitneyu
share = pd.crosstab(cells["patient"], cells["{types}"], normalize="index")
arm = cells.groupby("patient", observed=True)["arm"].first()
rows = []
for kind in ["Macrophage", "B cell"]:
    more, less = share.loc[arm[arm == "non-responder"].index, kind], share.loc[arm[arm == "responder"].index, kind]
    rows.append({{"type": kind, "group": "non-responder", "reference": "responder", "mean_group": more.mean(),
                 "mean_reference": less.mean(), "p": mannwhitneyu(more, less).pvalue, "unit": "patient",
                 "n_group": len(more), "n_reference": len(less)}})
numbers = pd.DataFrame(rows){extra}'''


def _types(world):
    return next(c["name"] for c in notebooks.work_of(store.load(world.id))["columns"] if "B cell" in (c.get("categories") or []))


def _code(world, extra=""):
    return TEST.format(types=_types(world), extra=extra)


def _run(world, code, cell_id=None):
    return agentsteps.analyze(world.id, None if cell_id else "python", {"code": code}, cell_id=cell_id, confirm=True)


def _mine(held, old=()):
    return [e for e in held.evidenceList() if e["function"] == pystep.KEY and e["id"] not in old]


def _old(world):
    """The evidence an earlier test left in the study's record."""
    held = door.sync(world.id)
    return {e["id"] for e in held.evidenceList()} if held is not None else set()


def _declare(world, code, expect="higher", text="Macrophages are commoner in non-responders"):
    q = questions.record(world.id, "question", text="Do the arms differ in macrophages?")["question"]
    return questions.record(world.id, "hypothesis", question=q, text=text, test={
        "tool": "python", "params": {"code": code}, "row": ["Macrophage"], "expect": expect,
        "group": "non-responder"})["hypothesis"]


def test_the_test_shape_is_read_from_the_table_and_nothing_else(world):  # noqa: F811
    work = notebooks.work_of(store.load(world.id))
    columns = ["type", *pystep.TEST_COLUMNS]
    row = ["Macrophage", "non-responder", "responder", .2, .08, .002, "patient", 6, 6]
    table = {"name": "Numbers", "total": 1, "rows": [row], "columns": [{"label": c, "num": False} for c in columns]}
    found = pystep.test_of({"tables": [table]}, work)
    assert found["unit"] == "patient" and found["n"] == 12 and found["per_group"] == [6, 6]
    assert found["columns"][-1] == "effect" and found["rows"][0][-1] == pytest.approx(.12)
    # More replicates than the data has, a unit that is no column of the data, a p that is no p, a table cut short:
    # each is a description.
    for i, wrong in ((7, 9), (6, "cell"), (5, 1.5), (5, "small")):
        changed = list(row)
        changed[i] = wrong
        assert pystep.test_of({"tables": [{**table, "rows": [changed]}]}, work) is None, (i, wrong)
    assert pystep.test_of({"tables": [{**table, "total": 600}]}, work) is None
    assert pystep.test_of({"tables": [{**table, "columns": table["columns"][:-1], "rows": [row[:-1]]}]}, work) is None


def test_a_script_that_tests_is_evidence_and_an_attempt_but_moves_nothing_undeclared(world):  # noqa: F811
    old = _old(world)
    _run(world, _code(world))
    held = door.sync(world.id)
    kept, = _mine(held, old)
    assert kept["validity"] == "valid" and kept["tier"] == "descriptive" and not kept["cohort_ready"]
    assert kept["unit"] == "patient" and kept["n_replicates"] == 12 and kept["record"]["per_arm"] == [6, 6]
    assert len(kept["record"]["individuals"]) == 12
    macrophage = next(r for r in kept["readouts"] if r["feature"] == "Macrophage")
    assert macrophage["p"] < .05 and macrophage["means"]["non-responder"] > macrophage["means"]["responder"]
    # Its step says what it tested, in the shape the page reads.
    body = notebooks.summary(world.id, next(c["id"] for c in store.load(world.id)["cells"] if c["tool"] == "python"))
    assert body["contract"]["tested"] and body["contract"]["groups"] == ["non-responder", "responder"]
    assert {c["key"] for c in body["table"]["columns"]} >= {"p", "effect", "group"}


def test_declared_first_it_tests_the_hypothesis_and_counts_with_the_others(world):  # noqa: F811
    right = _declare(world, _code(world))
    wrong = questions.record(world.id, "hypothesis", question=questions.load(world.id)["questions"][0]["id"],
                             text="Macrophages are rarer in non-responders", test={
                                 "tool": "python", "params": {"code": _code(world)}, "row": ["Macrophage"],
                                 "expect": "lower", "group": "non-responder"})["hypothesis"]
    assert "by the script's own test" in questions.expectation(questions.load(world.id)["hypotheses"][right]["test"])
    assert questions.test(world.id, right)["status"] == "supported"
    assert questions.test(world.id, wrong)["status"] == "against"
    held = door.sync(world.id)
    kept, = [e for e in _mine(held) if e["validity"] == "valid"]
    assert kept["tier"] == "cohort" and kept["cohort_ready"]
    assert held.status(right) == "weak" and held.status(wrong) == "contradicted"
    found = attempts.of(held, [right, wrong], vouched=door.declared(world.id))
    assert {a["function"] for a in found} == {pystep.KEY} and all(a["declared"] for a in found)
    assert attempts.tally(found)["tried"] == 2 and attempts.tally(found)["passed"] == 1
    assert set(attempts.adjust(found)) == {f"{a['ref']}|{a['claim']}" for a in found}
    assert record.tried(world.id)["tried"] >= 2


def test_a_script_already_on_the_page_shows_the_row_first(world):  # noqa: F811
    _run(world, _code(world))
    h = _declare(world, _code(world))
    assert questions.load(world.id)["hypotheses"][h]["test"]["seen_in"]
    said = questions.test(world.id, h)
    assert said["status"] == "seen_first", said["status"]
    held = door.sync(world.id)
    now = [e for e in _mine(held) if e["validity"] in ("valid", "duplicate")]
    assert now and all(e["tier"] == "descriptive" and not e["cohort_ready"] for e in now), now
    assert held.status(h) not in ("weak", "supported", "contradicted")


def test_a_script_that_only_describes_stays_an_observation(world):  # noqa: F811
    old = _old(world)
    _run(world, 'adata.obs["far_from_edge"] = cells["x"] > 500')
    held = door.sync(world.id)
    kept, = _mine(held, old)
    assert kept["tier"] == "descriptive" and kept["readouts"] == []
    # Only the description of what it made: no statement it could test.
    assert all(held.claim(link["claim_id"])["relation"] == "descriptive" for link in held.links(evidence=kept["id"]))
    assert all(a["ref"] != kept["execution_ref"] for a in attempts.of(held, vouched=door.declared(world.id)))


def test_run_again_the_new_result_takes_its_place_and_the_old_still_counts(world):  # noqa: F811
    old = _old(world)
    h = _declare(world, _code(world))
    cell = questions.test(world.id, h)["cell_id"]
    door.sync(world.id)
    _run(world, _code(world, "\nnumbers['p'] = numbers['p'] * 1.0  # again"), cell_id=cell)
    held = door.sync(world.id)
    versions = _mine(held, old)
    assert sorted(e["validity"] for e in versions) in (["stale", "valid"], ["superseded", "valid"])
    found = [a for a in attempts.of(held, [h], vouched=door.declared(world.id)) if a["function"] == pystep.KEY]
    assert len(found) == 2 and sum(a["live"] for a in found) == 1
