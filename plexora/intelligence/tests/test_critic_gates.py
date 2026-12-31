"""The critic runs where a wrong claim would be believed, once per set of patients, and never where code already holds
the claim down."""

from __future__ import annotations

import pytest

from plexora.intelligence.critic import gates

CLAIM = {"id": "c1", "props": {}}


def found(status, *reasons, ceiling="cohort", groups=("g1",)):
    return {"status": status, "reasons": list(reasons), "ceiling": ceiling, "detail": {"groups": list(groups)}}


ONE, TWO = found("weak", "single_group"), found("supported", "independent_replication", groups=("g1", "g2"))


@pytest.mark.parametrize("assessment, alone, in_summary", [
    (ONE, True, True),                                                               # supported in one cohort
    (TWO, True, True),
    (found("weak", "single_group", ceiling="within-image"), False, True),            # one image shows it
    (found("supported", "descriptive_only", ceiling="descriptive"), False, True),
    (found("contradicted", "opposite_direction"), False, True),
    (found("weak", "single_group", "evidence_stale:r0", "duplicate_evidence:r2"), True, True),
    (found("untested", "no_evidence"), False, False),
    (found("insufficient", "underpowered"), False, False),
    (found("insufficient", "nonsignificant_only"), False, False),
    (found("mixed", "sign_disagreement"), False, False),
    (found("weak", "contextual_only"), False, False),
    (found("weak", "single_group", "assumption_open:a1"), False, False),             # an open doubt already caps it
    (found("weak", "independent_replication", "rival_standing:h2"), False, False),
    (found("weak", "single_group", "premise_untested:c9"), False, False),
    (None, False, False),
])
def test_when_the_critic_is_due(assessment, alone, in_summary):
    assert gates.due(CLAIM, assessment) is alone
    assert gates.due(CLAIM, assessment, entering_summary=True) is in_summary
    assert gates.due(CLAIM, assessment, entering_summary=True, capped_by_code=True) is False


@pytest.mark.parametrize("claim", [None, {**CLAIM, "retired_rev": 4}, {**CLAIM, "state": "rejected"},
                                   {**CLAIM, "props": {"descriptive": True}}])
def test_nothing_to_argue_with(claim):
    assert gates.due(claim, TWO, entering_summary=True) is False


def test_the_same_patients_are_argued_over_once():
    heard = {**CLAIM, "props": {"critic": {"groups": ["g1"], "objections": 0}}}
    assert gates.due(heard, ONE) is False and gates.due(heard, ONE, entering_summary=True) is False
    assert gates.due(heard, TWO) is True                                             # new patients: a new claim to test
