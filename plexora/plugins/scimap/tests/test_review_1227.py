"""What a scientist's own questions broke in the assistant (docs/internal/AI_NOTEBOOK_REVIEW.md): a marker on one cell
type between groups, cell types the outline did not name, groups that are also batches, and a result whose table and
verdict said different things."""

from __future__ import annotations

import json

import numpy as np
import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.intelligence.belief.shown import of as shown_of  # noqa: E402
from plexora.plugins.scimap.server import agentsteps, asked, narration, notebooks, panelcheck, questions, runner  # noqa: E402
from plexora.plugins.scimap.server.runner import RunError  # noqa: E402
from tests.helpers import use_data_root  # noqa: E402

TYPES = ["B cell", "CD4 T cell", "CD8 T cell", "Dendritic cell", "Endothelial", "Epithelial", "Fibroblast",
         "Macrophage", "Mast cell", "Neutrophil", "NK cell", "Treg"]
BETWEEN = {"by": "treatment", "replicate": "patient"}


@pytest.fixture(scope="module")
def cohort(tmp_path_factory):
    """12 patients, one image each. PD-L1 is higher in treated patients on macrophages alone; batch is treatment again."""
    import anndata as ad
    import pandas as pd

    import plexora
    from plexora import api

    root = tmp_path_factory.mktemp("review")
    rng = np.random.default_rng(3)
    rows, values = [], []
    for n in range(12):
        treated = n >= 6
        kinds = np.repeat(TYPES, rng.integers(14, 27, len(TYPES)))
        x = rng.normal(1, .2, (len(kinds), 3))
        x[kinds == "Macrophage", 0] += (1.0 if treated else 0) + rng.normal(0, .05)
        values.append(x)
        rows.append(pd.DataFrame({"phenotype": kinds, "patient": f"P{n:02d}", "imageid": f"image_{n:02d}",
                                  "treatment": "treated" if treated else "control", "batch": f"b{1 + treated}",
                                  "site": ["left", "right"][n % 2],
                                  "X_centroid": rng.uniform(0, 900, len(kinds)), "Y_centroid": rng.uniform(0, 900, len(kinds))}))
    obs = pd.concat(rows, ignore_index=True)
    obs.index = obs.index.astype(str)
    table = root / "review.h5ad"
    ad.AnnData(np.vstack(values).astype("float32"), obs=obs, var=pd.DataFrame(index=["PDL1", "CD3", "CD68"])).write_h5ad(table)
    with pytest.MonkeyPatch.context() as patch:
        use_data_root(patch, root)
        with plexora.app.app_context():
            api.create_table_project(str(table), name="review", split_by="imageid")
            dataset = max(api.list_datasets(), key=lambda d: len(d.get("projects") or ()))["id"]
            made = notebooks.create("dataset", dataset, "Review", workflow_mode="custom")["id"]
            prepare = next(c for c in notebooks.view(made)["notebook"]["cells"] if c["tool"] == "prepare")
            assert runner.wait(notebooks.run_cell(made, prepare["id"])["job_id"], 120)["status"] == "done"
    return root, made


@pytest.fixture
def notebook(cohort, monkeypatch):
    root, made = cohort
    use_data_root(monkeypatch, root)
    gone = [c["id"] for c in notebooks.view(made)["notebook"]["cells"] if c["tool"] != "prepare"]
    if gone:
        notebooks.apply_ops(made, [{"op": "remove_cell", "id": c} for c in reversed(gone)])
    for q in questions.load(made)["questions"]:
        questions.record(made, "remove", question=q["id"])
    return made


def test_the_outline_names_every_cell_type_and_no_image_twice(notebook):
    held = agentsteps.outline(notebook)["data"]["groupings"]
    types = next(line for line in held if line.startswith("phenotype"))
    assert all(t in types for t in TYPES) and "…" not in types
    assert not any("image_00" in line for line in held)


def test_a_marker_on_one_cell_type_is_compared_on_those_cells(notebook):
    params, only, hypotheses = agentsteps.on_one_type(
        notebook, "expression", {"markers": ["PDL1"]}, BETWEEN, None,
        [{"text": "PD-L1 is higher on macrophages", "row": ["Macrophage", "PDL1"], "expect": "more", "group": "treated"}])
    assert only == {"phenotype": ["Macrophage"]} and hypotheses[0]["row"] == ["PDL1"] and params["source"] == "treatment"
    expected = asked.Expected(notebook, {"kind": "assistant"}, tool="expression", params=params, between=BETWEEN,
                              only=only, question="Is PD-L1 higher on macrophages?", hypotheses=hypotheses)
    out = agentsteps.analyze(notebook, "expression", params, between=BETWEEN, only=only, confirm=True,
                             on_step=expected.heard())
    assert out["status"] == "done" and "Macrophage" in out["only"] and out["comparison"]["status"] == "done"
    ended = expected.ended(out)
    # Treatment is the staining batch again, so a clear difference settles nothing about treatment.
    assert "batch" in out["design"] and "treatment" in out["design"] and next(iter(out)) == "design"
    assert ended["hypotheses"] and ended["hypotheses"][0]["verdict"] not in ("Did not run", "Supported in one cohort")
    # The next question is about all cells again, and the same cells are not set apart twice.
    cells = notebooks.view(notebook)["notebook"]["cells"]
    assert [c["tool"] for c in cells if c["tool"] != "prepare"] == ["subset", "expression", "compare"]
    agentsteps.analyze(notebook, "expression", params, between=BETWEEN, only=only, confirm=True)
    assert len(notebooks.view(notebook)["notebook"]["cells"]) == len(cells)
    assert json.dumps(agentsteps.outline(notebook)["data"]["groupings"]).count("Fibroblast") == 1


def test_two_cell_types_are_one_corrected_test_and_a_wrong_name_says_what_there_is(notebook):
    rows = [{"text": "a", "row": [t, "PDL1"], "expect": "more", "group": "treated"} for t in ("Macrophage", "Treg")]
    between = dict(BETWEEN)
    assert agentsteps.on_one_type(notebook, "expression", {}, between, None, rows)[2] == rows
    assert between["each"] == "phenotype", "each type is compared, all of them corrected together (acrosstypes.py)"
    with pytest.raises(RunError, match="Macrophage"):
        agentsteps.analyze(notebook, "expression", {}, only={"phenotype": ["Macrofage"]}, confirm=True)
    with pytest.raises(RunError, match="phenotype"):
        agentsteps.analyze(notebook, "expression", {}, only={"nope": ["Treg"]}, confirm=True)


def test_two_groups_of_samples_are_not_places_in_the_tissue(notebook):
    asked = {"source": "treatment", "target": "treated", "reference": "control"}
    params, between = agentsteps._compares_samples(notebook, "expression", asked, None)  # noqa: SLF001
    assert params == {} and between == {"by": "treatment", "groups": ["treated", "control"], "reference": "control"}
    with pytest.raises(RunError, match="between"):
        agentsteps._compares_samples(notebook, "expression", {**asked, "source": "nope"}, None)  # noqa: SLF001


def test_groups_that_are_not_batches_carry_no_caution(notebook):
    assert agentsteps._caution(notebook, {"by": "site"}) is None  # noqa: SLF001
    assert agentsteps._caution(notebook, {"by": "treatment"})  # noqa: SLF001


def test_cells_that_are_named_are_not_gated_again(notebook):
    said = panelcheck.of_notebook(notebook, ["Regulatory T cell"])
    assert "Treg" in said["cell_types_there"]["phenotype"] and "do not gate" in said["use"]


def test_the_most_used_tool_is_loaded_already():
    from plexora.agent import registry
    from plexora.plugins.scimap.server import assistant

    registry.discover(["scimap"])
    said = assistant._at_hand()  # noqa: SLF001
    assert '"scimap_analyze"' in said and '"only"' in said and said == assistant._at_hand()  # noqa: SLF001


def test_what_it_is_doing_reads_as_words():
    said = [narration._next({"tool": t, "params": p}, first=True) for t, p in (  # noqa: SLF001
        ("expression", {}), ("compare", {"by": "treatment"}), ("subset", {"where": {"phenotype": ["Macrophage"]}}))]
    assert said == ["First, I'll measure the markers.",
                    "First, I'll compare the treatment groups, each patient or image counted once.",
                    "I'll set apart the cells where phenotype is Macrophage."]


def test_a_comparison_in_which_nothing_passed_is_not_a_finding_to_lead_with(notebook):
    from plexora.plugins.scimap.server import story

    out = agentsteps.analyze(notebook, "composition", {}, between={"by": "site", "replicate": "patient"}, confirm=True)
    assert out["comparison"]["status"] == "done"
    said = next(h for h in story.highlights(notebook) if h["tool"] == "compare")
    assert said["title"] == "No clear difference between left and right" and said["clear"] is False
    node = next(n for n in questions.graph(notebook)["nodes"] if n["id"] == said["cell_id"])
    assert node["clear"] is False


def test_one_patient_who_carries_a_difference_is_named():
    from plexora.plugins.scimap.server import headlines

    groups = {f"P{n}": "treated" if n > 6 else "control" for n in range(1, 13)}
    even = {r: .04 + .002 * (int(r[1:]) % 4) for r in groups}
    note, = headlines.one_apart({"Treg": {**even, "P9": .22}, "B cell": even}, groups, ["B cell", "Treg"])
    assert note["replicate"] == "P9" and "P9" in note["text"] and "in control" in note["text"]
    assert headlines.one_apart({"B cell": even}, groups, ["B cell"]) == []
    # Every treated patient higher: a difference between the groups, not one patient's.
    assert headlines.one_apart({"Treg": {r: v + (.1 if groups[r] == "treated" else 0) for r, v in even.items()}},
                               groups, ["Treg"]) == []


def test_a_new_notebook_offers_questions_in_its_own_words(notebook):
    assert agentsteps.starters(notebook)[0] == "Which cell types differ between control and treated?"


def test_a_difference_that_may_be_the_batch_says_so_wherever_it_is_read(notebook):
    from plexora.plugins.scimap.server import story, words

    ran = agentsteps.analyze(notebook, "expression", {}, only={"phenotype": ["Macrophage"]},
                             between=BETWEEN, confirm=True)
    assert ran["status"] == "done"
    said = next(h for h in story.highlights(notebook) if h["tool"] == "compare" and h.get("groups"))
    assert said["caution"].startswith("treatment and batch split the samples the same way; nothing here can tell them apart.")
    assert said["caution"] in said["detail"]
    assert story.in_short(story.highlights(notebook))["note"] == said["caution"]
    line = next(f for f in notebooks.view(notebook)["workflow"]["found"] if "PDL1" in f["text"])
    assert said["caution"] in line["text"] and "adjusted p" in line["full"] and "adjusted p" not in line["text"]
    v = {"status": "unsettled", "short": ["design", "Each arm is its own batch."], "row": {"effect": 1, "p": .001}, "sign": 1}
    assert shown_of(v, trend=1) == "too_little" and words.why("too_little", v) == "Each arm is its own batch."
    assert shown_of({**v, "short": None}) == "weak"


def test_plain_lines_for_distances_and_what_only_describes():
    from plexora.plugins.scimap.server import story

    kinds = {k: {"cells": 900, "large": k != "Rare"} for k in ("CD4 T cell", "Treg", "Epithelial", "Rare")}
    row = lambda a, b, r, below: {"from": a, "to": b, "log_ratio": r, "p": .001, "p_adjusted": .01, "n_images": 10,  # noqa: E731
                                  "below": below, "above": 10 - below}
    body = {"null": [row("CD4 T cell", "Treg", -.6, 9), row("CD4 T cell", "Epithelial", 2.0, 0), row("Treg", "Treg", -3, 10),
                     row("Rare", "Treg", -4, 10)], "kinds": kinds, "contract": {}}
    assert story.line("distance", body) == ("CD4 T cells sit close to Treg cells. 0.66\u00d7 the distance expected by chance, "
                                            "closer in 9 of 10 images.")
    far = story._said("distance", body, False)[1]  # noqa: SLF001
    assert far["title"] == "CD4 T cells sit far from Epithelial cells" and "farther in all 10 images" in far["detail"]
    assert far["pair"]["effect"] < 0  # apart, as a pair of neighbors is
    mix = {"categories": ["Epithelial", "Unknown"], "pooled_pcts": [34.3, 60.0], "images": ["a", "b"]}
    assert story.line("composition", mix) == "Epithelial cells are the most common: 34% of cells. 2 cell types in 2 images."
    niches = {"niches": {"rows": [{"id": f"domain_{i}", "name": "Stroma", "share": s, "top": None} for i, s in enumerate((.5, .3, .2))]},
              "near_duplicates": [["domain_0", "domain_1"]]}
    assert story.line("neighborhoods", niches) == ("3 neighborhoods. The largest holds 50% of cells. 2 of them hold nearly the "
                                                   "same mix: likely one compartment.")


def test_a_turn_keeps_room_for_its_own_answer():
    from plexora.plugins.scimap.server.assistant import CREDIT_MICRO, LIMITS, Turn

    turn = Turn(None, "c", 1, None, {**LIMITS, "credits": 10})
    turn.call, turn.charged = 2 * CREDIT_MICRO, 7 * CREDIT_MICRO
    assert turn.refusal() is None  # the first analysis always has its chance
    turn.steps = ["c_1"]
    assert "10 credits" in turn.refusal()
    turn.charged = 5 * CREDIT_MICRO
    assert turn.refusal() is None
