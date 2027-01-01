"""A null counts against a claim only through a bound a person set before the
result: inside it, from a cohort test with enough replicates."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, propagate
from plexora.intelligence.record import store as store_module
from plexora.intelligence.tests._cases import Rig, fake

TREG = {"subject": "Treg", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def bound(rig, claim, value):
    actions.decide(rig.store, claim, "edit", fields={"meaningful_effect": {"metric": "", "bound": value}})


def test_a_null_inside_a_prior_bound_challenges_the_claim(rig):
    q = rig.question("Tregs")
    claim = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    bound(rig, claim, 0.1)
    fake(rig, [("Treg", 0.01, 0.6, -0.04, 0.05)], means={"R": [0.2], "NR": [0.2]})
    [link] = rig.store.links(claim=claim)
    assert link["role"] == "challenges" and "bounded_null" in link["readout"]["reasons"]
    assert rig.status(claim) == "contradicted"


def test_a_bound_set_after_the_result_or_too_wide_an_interval_is_only_a_test(rig):
    q = rig.question("Tregs")
    claim = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    fake(rig, [("Treg", 0.01, 0.6, -0.04, 0.05)], means={"R": [0.2], "NR": [0.2]}, label="before")
    bound(rig, claim, 0.1)
    assert rig.status(claim) == "insufficient" and "nonsignificant_only" in rig.reasons(claim)
    other = rig.claim("NK cells are higher in R than NR", question=q, fields={**TREG, "subject": "NK cells"})
    bound(rig, other, 0.1)
    fake(rig, [("NK cells", 0.01, 0.6, -0.3, 0.4)], means={"R": [0.2], "NR": [0.2]}, label="wide",
         arguments={"what": "wide"})
    assert rig.status(other) == "insufficient"


def test_too_few_replicates_never_make_a_null_count(rig):
    q = rig.question("Tregs")
    claim = rig.claim("Treg cells are higher in R than NR", question=q, fields=TREG)
    bound(rig, claim, 0.1)
    fake(rig, [("Treg", 0.01, 0.6, -0.04, 0.05)], perArm=(2, 2), n=4, means={"R": [0.2], "NR": [0.2]})
    assert rig.status(claim) != "contradicted"


def relink(rig, claim):
    """The claim's links made again from the evidence kept, as they are when two datasets turn out to hold the same
    patients."""
    def work(tx):
        for link in tx.links(claim=claim):
            tx.emit("evidence.unlinked", {"id": link["id"]})
        made = actions.linkExisting(tx, tx.claim(claim), aliasesFor=rig.aliases)
        propagate.finish(tx, propagate.reassess(tx, [claim]), raiseConsults=False)
        return made
    [link] = rig.store.transact(f"relink:{claim}:{rig.store.revision()}", work)[0]
    return link


def test_a_bound_set_after_the_result_stays_after_it_when_the_link_is_made_again(rig):
    claim = rig.claim("Treg cells are higher in R than NR", question=rig.question("Tregs"), fields=TREG)
    fake(rig, [("Treg", 0.01, 0.6, -0.04, 0.05)], means={"R": [0.2], "NR": [0.2]})
    bound(rig, claim, 0.1)
    rig.question("Something else, so the record moves on")
    link = relink(rig, claim)
    assert link["role"] == "tests" and "bound_set_after_result" in link["readout"]["reasons"]
    assert rig.status(claim) == "insufficient" and "nonsignificant_only" in rig.reasons(claim)


def test_a_bound_set_before_the_result_still_counts_when_the_link_is_made_again(rig):
    claim = rig.claim("Treg cells are higher in R than NR", question=rig.question("Tregs"), fields=TREG)
    bound(rig, claim, 0.1)
    fake(rig, [("Treg", 0.01, 0.6, -0.04, 0.05)], means={"R": [0.2], "NR": [0.2]})
    link = relink(rig, claim)
    assert link["role"] == "challenges" and "bounded_null" in link["readout"]["reasons"]
    assert rig.status(claim) == "contradicted"


def test_a_link_made_under_earlier_rules_can_be_made_again_under_these(rig, monkeypatch):
    """A study kept from before the rules changed: relating its cohorts makes its links again."""
    with monkeypatch.context() as earlier:
        earlier.setattr(store_module, "RULE_VERSION", "2")
        claim = rig.claim("Treg cells are higher in R than NR", question=rig.question("Tregs"), fields=TREG)
        fake(rig, [("Treg", 0.4, 0.01)], means={"R": [0.3], "NR": [0.1]})
    [before] = rig.store.links(claim=claim)
    link = relink(rig, claim)
    [after] = rig.store.links(claim=claim)
    assert before["rule_version"] == "2" and after["rule_version"] == "4" and after["id"] == before["id"] == link["id"]
    assert rig.status(claim) == "weak"
