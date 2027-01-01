"""`replicate: "unknown"`: the person said a patient gave several images and no column says which belong together, so
no groups are compared and the person is asked, instead of a column called "unknown" being looked up."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")

from plexora.plugins.scimap.server import agentsteps, store  # noqa: E402
from plexora.plugins.scimap.server.runner import RunError  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_handson import _done, hands  # noqa: E402,F401


def _cells(hands):  # noqa: F811
    return [c["id"] for c in store.load(hands.world.id)["cells"]]


@pytest.mark.parametrize("said", ["unknown", "not known", "?", " Unknown "])
def test_an_unknown_sample_is_recognized_however_it_is_said(said):
    with pytest.raises(RunError, match="scimap_ask_person"):
        agentsteps.unit_known(None, {"replicate": said})


def test_a_named_column_or_nothing_said_passes():
    agentsteps.unit_known(None, {}, {"replicate": None}, {"replicate": "patient"}, "unknown")


@pytest.mark.parametrize("said", ["unknown", "not known", "?"])
@pytest.mark.parametrize("where", ["between", "settings"])
def test_a_comparison_with_an_unknown_sample_asks_the_person_and_adds_no_step(hands, said, where):  # noqa: F811
    before = _cells(hands)
    if where == "between":
        call = {"tool": "composition", "params": {}, "between": {"by": "arm", "replicate": said}}
    else:
        call = {"tool": "compare", "params": {"by": "arm", "what": "composition", "replicate": said}}
    refused = hands("scimap_analyze", **call)
    assert not refused["ok"], refused
    message = refused["error"]["message"]
    assert "scimap_ask_person" in message and "Only the person knows" in message
    assert "has no column" not in message
    assert _cells(hands) == before


def test_the_check_of_a_steps_comparison_says_the_same(hands):  # noqa: F811
    with pytest.raises(RunError, match="scimap_ask_person"):
        agentsteps._between(hands.world.id, "composition", {}, {"by": "arm", "replicate": "?"})  # noqa: SLF001


def test_a_real_column_still_names_the_sample(hands):  # noqa: F811
    said = _done(hands("scimap_analyze", tool="composition", params={},
                       between={"by": "arm", "replicate": "patient"}, skip_quality=True))
    assert said["status"] == "done" and said["comparison"]
