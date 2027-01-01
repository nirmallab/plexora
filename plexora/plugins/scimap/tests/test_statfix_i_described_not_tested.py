"""Groups of samples set side by side with no test between them: the step's record holds that as a fact, the headline
says it in the sentence, and the assistant is told a test could have run (headlines.untested, agentsteps.digest).
Until 2027-01-01 Fold change led with "1.5x the share in responder vs non-responder" and nothing more."""
from plexora.plugins.scimap.server import headlines

ROWS = [{"sample": "responder", "feature": "CD8 T cell", "ratio": 1.53, "share": 0.188, "reference": 0.123},
        {"sample": "responder", "feature": "Tumor cell", "ratio": 0.83, "share": 0.39, "reference": 0.47}]
PARAMS = {"fromGroup": ["non-responder"], "imageId": "response", "normalize": True}


def test_fold_change_between_groups_says_not_tested_in_the_sentence():
    made = headlines.fold_change(ROWS, PARAMS, pooled=True, tally={"non-responder": 7, "responder": 7})
    assert made["headline"]["strong"] == "CD8 T cell: 1.5x the share in responder vs non-responder"
    assert made["headline"]["rest"] == (" (18.8% vs 12.3%); then Tumor cell 0.83x. Not tested: the cells of each group "
                                        "are pooled.")
    assert made["contract"]["not_tested"] == {"by": "response", "groups": {"non-responder": 7, "responder": 7},
                                              "testable": True}


def test_one_image_against_another_says_so_and_offers_no_test():
    made = headlines.fold_change([{**r, "sample": "img2"} for r in ROWS], {**PARAMS, "fromGroup": ["img1"], "imageId": "imageid"})
    assert made["headline"]["rest"].endswith(" Not tested: one image against another.")
    assert "not_tested" not in made["contract"]


def test_too_few_samples_a_group_is_not_testable():
    assert headlines.untested("arm", {"a": 2, "b": 5})["testable"] is False
    assert headlines.untested("arm", {"a": 3, "b": 3, "c": 4})["testable"] is True
    assert headlines.untested("arm", {"a": 9})["testable"] is False


def test_composition_of_grouped_images_records_what_was_not_tested():
    body = {"categories": ["T", "B"], "images": ["i1", "i2", "i3", "i4", "i5", "i6"], "pooled_pcts": [60.0, 40.0],
            "n_cells": 600, "by": "response",
            "image_groups": {"i1": "yes", "i2": "yes", "i3": "yes", "i4": "no", "i5": "no", "i6": "no"}}
    made = headlines.composition(body)
    assert "No test: 3 no vs 3 yes images (describes only)." in made["headline"]["rest"]
    assert made["contract"]["not_tested"] == {"by": "response", "groups": {"yes": 3, "no": 3}, "testable": True}
