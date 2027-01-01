"""A p computed over the cells of an image is never shown as a finding: under three images a step describes the size
of what it measured and says no test ran."""
from plexora.plugins.scimap.server import headlines, reading


def _rows():
    return [{"feature": "CD3", "image": "a", "rho": -0.6, "p": 1e-9, "cells": 500},
            {"feature": "CD3", "image": "b", "rho": -0.4, "p": 1e-5, "cells": 500},
            {"feature": "KRT", "image": "a", "rho": 0.1, "p": 0.01, "cells": 500},
            {"feature": "KRT", "image": "b", "rho": 0.02, "p": 0.6, "cells": 500}]


def test_gradients_on_two_images_describe_the_trend_and_say_no_test_ran():
    made = headlines.gradients(_rows(), "Tumor")
    assert made["headline"]["strong"] == "Largest trend with distance from Tumor: CD3"
    assert made["headline"]["rest"] == (" (Spearman ρ -0.50, the median of 2 images; higher near it). Then KRT (+0.06). "
                                        "No test: cells of one image are not independent, and a test across images needs 3.")
    assert made["contract"]["p_read"] is False and made["contract"]["describes"] is True and made["contract"]["test"] is None
    assert not any("false discovery" in n["text"] for n in made["notes"])


def test_gradients_on_one_image_say_it_in_the_steps_own_words():
    one = [r for r in _rows() if r["image"] == "a"]
    made = headlines.gradients(one, "Tumor")
    assert made["headline"]["rest"] == (" (Spearman ρ -0.60; higher near it). Then KRT (+0.10). "
                                        "No test: cells of one image are not independent.")
    # A tiny p over many cells names nothing: the order is by the size of the trend alone.
    swapped = [{**r, "p": 1e-30 if r["feature"] == "KRT" else 0.9} for r in one]
    assert headlines.gradients(swapped, "Tumor")["contract"]["lead"] == "CD3"


def test_the_lines_beside_a_gradients_plot_count_no_image_by_its_cells_p():
    body = {"names": ["CD3", "KRT"], "reference": "Tumor", "contract": {"alpha": 0.05, "p_read": False},
            "table": {"columns": [{"key": k} for k in ("feature", "image", "rho", "cells")],
                      "rows": [[r["feature"], r["image"], r["rho"], r["cells"]] for r in _rows()]}}
    said = " ".join(f["text"] for f in reading._own_trends("gradients", "images", body, {}, None, "imaging"))  # noqa: SLF001
    assert "CD3 is higher near Tumor in 2 of 2 images (rank trend -0.60 and -0.40)." in said, said
