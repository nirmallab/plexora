"""A comparison that goes one way in one cohort and the other way in another is not "no difference" (server/strata.py):
the hypothesis reads Mixed, in a sentence that names both cohorts, on the page and in what the assistant is told."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

import plexora  # noqa: E402
from plexora.intelligence.belief.shown import of as shown_of  # noqa: E402
from plexora.plugins.scimap.server import agentsteps, asked, questions, strata, words  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402


WRITE = demo_cohort.write


def _planted(path, **kw):
    """The demo cohort (fewer macrophages in every other patient) read by three columns: `group` is lower in both
    cohorts, `arm` is lower in cohort A and higher in cohort B, `drug` is `arm` again, and `sex` has one woman to a group."""
    import anndata as ad

    WRITE(path, **kw)
    table = ad.read_h5ad(path)
    n = table.obs["patient"].astype(str).str[1:].astype(int)
    low, first = n % 2 == 1, n <= 6
    table.obs["group"] = low.map({True: "g2", False: "g1"}).astype("category")
    table.obs["cohort"] = first.map({True: "A", False: "B"}).astype("category")
    table.obs["arm"] = (low == first).map({True: "treated", False: "control"}).astype("category")
    table.obs["drug"] = (low == first).map({True: "on", False: "off"}).astype("category")
    table.obs["sex"] = (n <= 2).map({True: "F", False: "M"}).astype("category")
    table.write_h5ad(path)
    return path


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    root = tmp_path_factory.mktemp("cohorts")
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        patch.setenv("PLEXORA_TELEMETRY", "off")
        patch.setattr(demo_cohort, "write", _planted)
        with plexora.app.app_context():
            yield demo_cohort.notebook(root, cells=400), root


@pytest.fixture
def notebook(made, monkeypatch):
    use_data_root(monkeypatch, made[1])
    with plexora.app.app_context():
        yield made[0]


def _ask(notebook_id, by, group, text, tool="composition", params=None):
    by_whom, between = {"kind": "assistant"}, None if params else {"by": by}
    held = asked.Expected(notebook_id, by_whom, tool=tool, params=params, between=between, question=f"{text}?",
                          hypotheses=[{"text": text, "row": ["Macrophage"], "expect": "less", "group": group}])
    assert held.ids and not held.refused
    out = agentsteps.analyze(notebook_id, tool, params or {}, between=between, confirm=True, by=by_whom,
                             on_step=held.heard())
    return held.ended(out), next(h for q in questions.ledger(notebook_id)["questions"] for h in q["hypotheses"]
                                 if h["id"] == held.ids[0])


def test_a_comparison_declared_by_itself_is_read_too(notebook):
    # Its groups are in the step's own settings, not beside them. First here: any comparison that shows the row before
    # it is declared would make this one an observation.
    _told, h = _ask(notebook, "drug", "on", "Macrophages are fewer on the drug", tool="compare",
                    params={"by": "drug", "what": "composition"})
    assert h["shown"] == "mixed" and "less in on in cohort A (3 against 3), more in cohort B" in h["reason"]


def test_the_cohorts_disagree_and_the_assistant_is_told(notebook, monkeypatch):
    told, h = _ask(notebook, "arm", "treated", "Macrophages are fewer in treated")
    assert (h["status"], h["shown"], h["word"]) == ("unsettled", "mixed", "Mixed")
    assert h["reason"].startswith("The cohorts disagree (p 0.0")
    assert "less in treated in cohort A (3 against 3), more in cohort B (3 against 3)" in h["reason"]
    said, = told["hypotheses"]
    assert said["verdict"] == "Mixed" and h["reason"] in said["why"] and "how_to_read" in told
    assert any(h["reason"] in line for line in agentsteps.outline(notebook)["questions"])

    def again():
        return next(x for q in questions.ledger(notebook)["questions"] for x in q["hypotheses"] if x["id"] == h["id"])

    # The table is read once for a result; where it cannot be read, the verdict stands without it.
    monkeypatch.setattr(strata, "_tested", lambda *a, **k: 1 / 0)
    assert again()["reason"] == h["reason"]
    strata._KEPT.clear()    # a restart: the check is kept with the notebook and read at once
    assert again()["shown"] == "mixed"
    from plexora.plugins.scimap.server import store

    strata._KEPT.clear()
    store.put_meta(notebook, strata.META_KEY, {})
    assert (again()["status"], again()["shown"]) == ("unsettled", "too_little")


def test_the_same_effect_in_both_cohorts_stays_as_it_was(notebook):
    told, h = _ask(notebook, "group", "g2", "Macrophages are fewer in group two")
    assert (h["status"], h["shown"]) == ("supported", "one_cohort")
    assert "disagree" not in h["said"] and told["hypotheses"][0]["verdict"] == "Supported in one cohort"


# -- which columns are looked at -----------------------------------------------------------------


def _rows(**columns):
    arms = ["t", "t", "t", "c", "c", "c"] * 2
    return {f"i{n}": {"arm": arm, **{c: v[n] for c, v in columns.items()}} for n, arm in enumerate(arms)}


def test_only_columns_both_groups_are_in_are_looked_at():
    rows = _rows(cohort="AAAAAABBBBBB", site="xxxxxxyyyyyy", patient_id=list("111111222222"), arm2="tttccctttccc",
                 lone="ABBABBBBBBBB", many=list("123456123456"), blank=[""] * 12,
                 three=["p", "p", "q", "p", "p", "q", "q", "r", "r", "q", "r", "r"])
    # `site` splits the samples as `cohort` does; `arm2` is the groups again; `lone` has one sample of each group in A.
    assert set(strata.columns(rows, "arm")) == {"cohort", "three"}
    assert strata.columns(rows, "nothing") == {}


def test_a_patient_is_counted_once_by_what_its_images_agree_on():
    rows = {"i1": {"patient": "P1", "arm": "t", "piece": "core"}, "i2": {"patient": "P1", "arm": "t", "piece": "edge"},
            "i3": {"patient": "P2", "arm": "c", "piece": "core"}, "i4": {"arm": "c"}}
    assert strata.per_unit(rows, "patient") == {"P1": {"patient": "P1", "arm": "t", "piece": None},
                                                "P2": {"patient": "P2", "arm": "c", "piece": "core"}}


def _said(columns, values, expect="higher", sign=1):
    rows = _rows(**columns)
    held = {"values": dict(zip(rows, values)), "groups": ["c", "t"], "unit": None}
    return strata._split(held, rows, "arm", {"expect": expect, "group": "t"}, "t", sign)


UP, DOWN, FLAT = [5, 6, 7, 1, 2, 3], [1, 2, 3, 5, 6, 7], [3, 4, 4.4, 3.5, 4.2, 4]


def test_the_sentence_names_the_column_and_which_way_is_which():
    found = _said({"scan_site": "xxxxxxyyyyyy"}, UP + DOWN)
    assert found["column"] == "scan_site" and found["columns_checked"] == 1 and found["p"] == pytest.approx(.005)
    assert found["levels"]["x"] == {"effect": 4, "n": {"t": 3, "c": 3}}
    assert found["text"] == ("The result turns round between scan site x and y (p 0.005): higher in t in scan site x "
                             "(3 against 3), lower in scan site y (3 against 3). One answer for both would hide that. "
                             "Each part alone is too small to test.")
    # Less of a distance is closer: the row's sign is turned before it is said.
    text = _said({"cohort": "AAAAAABBBBBB"}, UP + DOWN, "closer_together", -1)["text"]
    assert "farther in t in cohort A (3 against 3), closer in cohort B (3 against 3)" in text


def test_every_column_looked_at_is_paid_for_and_no_effect_is_no_turn():
    assert _said({"cohort": "AAAAAABBBBBB"}, UP + UP) is None
    assert _said({"cohort": "AAAAAABBBBBB"}, UP + FLAT) is None
    both = _said({"cohort": "AAAAAABBBBBB", "sex": "FMFMFMFMFMFM"}, UP + DOWN)
    assert both["columns_checked"] == 2 and both["p"] == pytest.approx(.01)


def test_the_word_is_mixed_only_where_a_test_was_read():
    turned = {"turns": {"text": "The cohorts disagree."}, "row": {}}
    for status in ("supported", "against", "unsettled"):
        assert shown_of({**turned, "status": status}) == "mixed"
    assert words.why("mixed", {**turned, "status": "unsettled"}) == "The cohorts disagree."
    assert words.why("mixed", {"status": "against", "row": {}}) == "Results disagree."
    for status, word in (("outdated", "outdated"), ("too_few", "too_little"), ("seen_first", "untested")):
        assert shown_of({**turned, "status": status}) == word
