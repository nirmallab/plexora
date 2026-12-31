"""The two questions the investigation may put to a model: schemas a gateway
accepts, answers checked deterministically (no invented candidate, marker or
number; no status drift), one repair, and the deterministic path when the
answer still fails."""

from __future__ import annotations

import pytest

pytest.importorskip("spatialagents.workspace")

from spatialagents.schema import structured  # noqa: E402
from spatialagents.testing import FakeGateway, client  # noqa: E402
from spatialagents.workspace.packets import run_packet  # noqa: E402

from plexora.intelligence import roles  # noqa: E402
from plexora.intelligence.record import actions, compile, packets  # noqa: E402
from plexora.intelligence.tests._cases import Rig, fake  # noqa: E402

#: The tasks a host sends these packets as: the engine's own roles, never SCIMAP Pro's harness tasks.
INTAKE, NARRATE = roles.TASKS["analyst"], roles.TASKS["scout"]

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def intakeOf(rig, text):
    return actions.ask(rig.store, text, dataset=rig.dataset, **rig.shared())


def answer(**over):
    base = {"intent": "comparison", "scope": {"population": "Treg", "comparator": "response", "outcome": "",
                                              "modality": "imaging", "scale": "sample", "direction": "up",
                                              "estimand": "proportion"},
            "contrast": {"higher": "R", "lower": "NR"}, "decision": "create", "candidate": "none",
            "hypotheses": [{"text": "Tregs are recruited in responders", "prediction": "Treg higher in R",
                            "kind": "mechanism", "observables": ["FOXP3", "CD163"]},
                           {"text": "Region drives it", "prediction": "difference vanishes within ROI",
                            "kind": "confounder", "observables": ["ROI"]}],
            "clarification": ""}
    base.update(over)
    return base


def test_both_schemas_fit_the_gateway(rig):
    intake = intakeOf(rig, "Is the proportion of Treg cells higher in R than NR?")
    packet = packets.intakePacket(intake, rig.facts(), task=INTAKE)
    assert structured(packet["schema"]) is not None
    q = rig.question("Tregs")
    rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means={"R": [0.4], "NR": [0.1]})
    diff = rig.published[-1]["diff"]
    narrate = packets.narratePacket(rig.store, diff, task=NARRATE)
    assert narrate is not None and structured(narrate["schema"]) is not None
    assert (packet["task"], narrate["task"]) == (INTAKE, NARRATE)


def test_an_interpretation_is_checked_against_the_dataset(rig):
    intake = intakeOf(rig, "Is the proportion of Treg cells higher in R than NR?")
    good, problems = packets.acceptIntake(intake, answer(), rig.facts())
    assert problems == [] and good["contrast"] == {"higher": "R", "lower": "NR"}
    assert good["unmeasured_observable"] == ["CD163"]                    # kept, and said
    _, problems = packets.acceptIntake(intake, answer(decision="attach", candidate="c_nope"), rig.facts())
    assert any("candidate" in p for p in problems)
    _, problems = packets.acceptIntake(intake, answer(scope={**answer()["scope"], "population": "Mast cells"}),
                                       rig.facts())
    assert any("population" in p for p in problems)
    invented = answer(hypotheses=[{"text": "Tregs are 40% higher", "prediction": "x", "kind": "mechanism",
                                   "observables": []}])
    _, problems = packets.acceptIntake(intake, invented, rig.facts())
    assert any("numbers" in p for p in problems)


def test_reuse_of_a_claim_that_is_not_identical_becomes_attach(rig):
    rig.ask("Is the proportion of Treg cells higher in R than NR?")
    intake = intakeOf(rig, "Is the proportion of Treg cells higher in R than NR in primary tumours?")
    candidate = intake["candidates"][0]
    assert candidate["kind"] != "identical"
    good, problems = packets.acceptIntake(intake, answer(decision="reuse", candidate=candidate["id"]), rig.facts())
    assert problems == [] and good["decision"] == "attach"


def test_without_a_model_the_deterministic_path_creates_and_relates(rig):
    first = rig.ask("Is the proportion of Treg cells higher in R than NR?")
    intake = intakeOf(rig, "Do Treg cells differ between R and NR, given the ROI?")
    fallback = packets.fallbackIntake(intake)
    done = actions.confirm(rig.store, intake["intake_id"], fallback["decision"] if fallback["decision"] in
                           actions.CHOICES else "create", **rig.shared())
    assert done["question_id"] != first["question_id"]


def test_a_narration_must_cite_and_keep_to_its_cards(rig):
    q = rig.question("Tregs")
    h = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.4, 0.01)], means={"R": [0.4], "NR": [0.1]})
    diff = rig.published[-1]["diff"]
    ok, problems = packets.acceptNarration(rig.store, diff, {"narrative": [
        {"text": "Treg cells are weak evidence now: one group, q = 0.01.", "cites": [h]}]})
    assert problems == [] and ok[0]["cites"] == [h]
    _, problems = packets.acceptNarration(rig.store, diff, {"narrative": [{"text": "It is supported.", "cites": [h]}]})
    assert any("calls" in p for p in problems)
    _, problems = packets.acceptNarration(rig.store, diff, {"narrative": [{"text": "q = 0.0001", "cites": [h]}]})
    assert any("numbers" in p for p in problems)
    _, problems = packets.acceptNarration(rig.store, diff, {"narrative": [{"text": "Something", "cites": []}]})
    assert any("cites nothing" in p for p in problems)
    # A sentence past its length is refused with it, never cut where it stands; a CI's level is not a number.
    _, problems = packets.acceptNarration(rig.store, diff, {"narrative": [{"text": "Weak evidence. " * 30,
                                                                           "cites": [h]}]})
    assert problems == [f"sentence 0 is {len(('Weak evidence. ' * 30).strip())} characters; at most 300"]
    ok, problems = packets.acceptNarration(rig.store, diff, {"narrative": [
        {"text": "Treg cells are weak evidence now (95% CI not given), q = 0.01.", "cites": [h]}]})
    assert problems == []
    told = compile.narrative(rig.store, diff)
    assert told and all(item["cites"] for item in told)


def test_a_round_trip_through_the_gateway_repairs_once_then_stands(rig):
    intake = intakeOf(rig, "Is the proportion of Treg cells higher in R than NR?")
    packet = packets.intakePacket(intake, rig.facts(), task=INTAKE)
    replies = [answer(scope={**answer()["scope"], "population": "Mast cells"}), answer()]
    kept = {}

    def accept(given):
        found, problems = packets.acceptIntake(intake, given, rig.facts())
        kept["value"] = found
        return problems
    with FakeGateway(lambda packet_, body: replies.pop(0)) as gateway:
        result = run_packet(client(gateway, product="scimappro"), [], packet, accept, run_id="ws.intake.1",
                            kind="intake")
    assert result["calls"] == 2 and result["problems"] == [] and kept["value"]["decision"] == "create"
    with FakeGateway(lambda packet_, body: answer(scope={**answer()["scope"], "population": "Mast"})) as gateway:
        result = run_packet(client(gateway, product="scimappro"), [], packet, accept, run_id="ws.intake.2",
                            kind="intake")
    assert result["calls"] == 2 and result["problems"]                  # the deterministic intake stands


def test_a_narration_may_quote_the_proposition_its_card_shows(monkeypatch):
    """A card shows its claim's proposition; a narration quoting the numbers in it is kept. A real run's
    narration was refused over the -5.60 and the 0.001 of a co-occurrence claim its card showed."""
    from plexora.intelligence.record import compile as _compile

    card = {"claim_id": "c1", "proposition": "cooccurrence: most depleted A-B -5.60 in s1 (adjusted p < 0.001)",
            "evidence": []}
    monkeypatch.setattr(_compile, "claimCard", lambda reader, claim_id: card)
    monkeypatch.setattr(_compile, "keyResult", lambda reader, because: None)
    diff = {"claims": [{"id": "c1", "before": "untested", "after": "descriptive_only"}]}
    ok, problems = packets.acceptNarration(None, diff, {"narrative": [
        {"text": "A and B sit apart: log ratio -5.60, adjusted p < 0.001.", "cites": ["c1"]}]})
    assert problems == [] and ok
    _, problems = packets.acceptNarration(None, diff, {"narrative": [
        {"text": "A and B sit apart: log ratio -6.10.", "cites": ["c1"]}]})
    assert any("numbers" in p for p in problems)
