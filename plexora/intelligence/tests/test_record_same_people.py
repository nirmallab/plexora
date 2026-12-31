"""The same patients are one group of evidence: in two datasets, whatever each calls its samples (and saying so after
the results are in changes what they add up to), and in two runs of one cohort, whichever samples each left out."""

from __future__ import annotations

import pytest

from plexora.intelligence.record import actions, cohorts, evidence, propagate
from plexora.intelligence.tests._cases import Rig, cohortTable, fake

PDL1 = {"subject": "PD-L1", "object": "response", "relation": "difference", "direction": "up",
        "scope": {"comparator": "response", "contrast": {"higher": "R", "lower": "NR"}}}
PERSON = {"kind": "person", "name": "user"}


@pytest.fixture
def two(tmp_path, example_adata):
    """A claim about one dataset, supported in it and in a second whose images have other names."""
    rig = Rig(tmp_path, example_adata)
    other = cohortTable(example_adata)
    other.obs["imageid"] = [f"second_{i}" for i in other.obs["imageid"].astype(str)]
    other.write_h5ad(tmp_path / "second.h5ad")
    second = rig.session.open(str(tmp_path / "second.h5ad")).id
    for dataset in (rig.dataset, second):
        facts = rig.facts(dataset)
        rig.store.transact(f"cohort:{dataset}", lambda tx, d=dataset, f=facts: cohorts.register(tx, d, f))
    claim = rig.claim("PD-L1 is higher in R than NR", question=rig.question("PD-L1 and response"), fields=PDL1)
    for dataset, label in ((rig.dataset, "one"), (second, "two")):
        fake(rig, [("PD-L1", 0.5, 0.01)], dataset=dataset, label=label, samples=[f"{label}{i}" for i in range(16)],
             means={"R": [0.6], "NR": [0.1]})
    yield rig, second, claim
    rig.close()


def _relate(rig, second, matchedness, by=PERSON):
    def work(tx):
        row, diff = actions.relateCohorts(tx, rig.dataset, second, matchedness, by=by, aliasesFor=rig.aliases)
        propagate.finish(tx, diff, {"kind": "cohort"}, raiseConsults=False)
        return row
    return rig.store.transact(f"relate:{matchedness}:{rig.store.revision()}", work, actor=by)[0]


def test_nobody_has_said_so_the_other_dataset_is_context(two):
    rig, second, claim = two
    assert rig.status(claim) == "weak" and "single_group" in rig.reasons(claim)


@pytest.mark.parametrize("matchedness", ["matched_patient", "serial_section", "partially_matched"])
def test_the_same_people_never_replicate_themselves(two, matchedness):
    rig, second, claim = two
    _relate(rig, second, matchedness)
    links = propagate.linksFor(rig.store, claim)
    assert len(links) == 2 and {link["role"] for link in links} == {"supports"}
    assert len({link["evidence"]["independence_group"] for link in links}) == 1
    assert rig.status(claim) == "weak" and "single_group" in rig.reasons(claim)
    assert "independent_replication" not in rig.reasons(claim)


def test_taking_it_back_makes_the_other_dataset_context_again(two):
    rig, second, claim = two
    _relate(rig, second, "matched_patient")
    _relate(rig, second, "independent_cohort")
    assert sorted(link["role"] for link in rig.store.links(claim=claim)) == ["contextual_support", "supports"]
    with pytest.raises(PermissionError):
        _relate(rig, second, "similar_cohort", by={"kind": "model", "name": "assistant"})


# -- one cohort, analyzed more than once ---------------------------------------------------------------------


@pytest.fixture
def rig(tmp_path, example_adata):
    made = Rig(tmp_path, example_adata)
    yield made
    made.close()


def images(*patients):
    return [f"P{p:02d}_{when}" for p in patients for when in ("pre", "post")]


def analyzed(rig, label, samples, *, q=0.01, perArm=(10, 6)):
    return fake(rig, [("PD-L1", 0.5, q)], label=label, samples=samples, perArm=perArm, means={"R": [0.6], "NR": [0.1]},
                arguments={"includeSamples": list(samples)})


def test_a_cohort_and_the_same_cohort_without_one_patient_are_one_group(rig):
    claim = rig.claim("PD-L1 is higher in R than NR", question=rig.question("PD-L1 and response"), fields=PDL1)
    analyzed(rig, "all", images(*range(1, 9)))
    analyzed(rig, "without", images(*range(1, 8)))
    kept = rig.store.evidenceList()
    assert len({e["independence_group"] for e in kept}) == 2                # the two lists differ
    assert [len(e["record"]["individuals"]) for e in kept] in ([8, 7], [7, 8])
    links = propagate.linksFor(rig.store, claim)
    assert [link["role"] for link in links] == ["supports", "supports"]
    assert len({link["evidence"]["independence_group"] for link in links}) == 1
    assert rig.status(claim) == "weak" and "single_group" in rig.reasons(claim)
    assert "independent_replication" not in rig.reasons(claim)


def test_two_halves_of_a_cohort_with_no_patient_in_common_replicate_each_other(rig):
    claim = rig.claim("PD-L1 is higher in R than NR", question=rig.question("PD-L1 and response"), fields=PDL1)
    analyzed(rig, "first", images(1, 4, 5))
    analyzed(rig, "second", images(2, 6, 7))
    assert rig.status(claim) == "supported" and "independent_replication" in rig.reasons(claim)
    # A run over everyone joins the two: all three then rest on one set of patients.
    analyzed(rig, "everyone", images(*range(1, 9)))
    assert rig.status(claim) == "weak" and "single_group" in rig.reasons(claim)


@pytest.mark.parametrize("perArm, status, reason", [((10, 6), "mixed", "not_repeated"),
                                                    ((4, 4), "weak", "single_group")])
def test_other_patients_that_did_not_show_it_count_when_there_are_enough_of_them(rig, perArm, status, reason):
    claim = rig.claim("PD-L1 is higher in R than NR", question=rig.question("PD-L1 and response"), fields=PDL1)
    analyzed(rig, "shown", images(1, 4, 5))
    missed = analyzed(rig, "missed", images(2, 6, 7), q=0.6, perArm=perArm)
    assert rig.status(claim) == status
    assert reason in rig.reasons(claim) and f"null_elsewhere:{missed}" in rig.reasons(claim)


def test_a_null_from_the_same_patients_is_not_one_from_other_patients(rig):
    claim = rig.claim("PD-L1 is higher in R than NR", question=rig.question("PD-L1 and response"), fields=PDL1)
    analyzed(rig, "all", images(*range(1, 9)))
    analyzed(rig, "without", images(*range(1, 8)), q=0.2)
    assert rig.status(claim) == "weak"
    assert not [r for r in rig.reasons(claim) if r.startswith(("not_repeated", "null_elsewhere"))]


def one(ident, people, *, family="cohort", group=None):
    return {"id": ident, "dataset": "d", "independence_group": group or f"g_{ident}",
            "record": {"cohort_family": family, "individuals": list(people)}}


def test_results_that_share_a_patient_are_one_group_directly_or_through_a_third():
    found = evidence.overlapping([one("a", ["P1", "P2"]), one("b", ["P3", "P4"]), one("c", ["P2", "P3"]),
                                  one("d", ["P9"])])
    assert found == {"a": "g_a", "b": "g_a", "c": "g_a", "d": "g_d"}


def test_the_same_name_in_two_cohort_families_is_two_people_and_no_names_say_nothing():
    found = evidence.overlapping([one("a", ["P1"]), one("b", ["P1"], family="another"), one("c", [])])
    assert found == {"a": "g_a", "b": "g_b"}
    assert evidence.overlapping([]) == {}
