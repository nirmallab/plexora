"""What the steps found, said plainly (server/story.py), and the ideas that lead on from it (server/ideas.py):
the analyses not run yet (free), then papers, then three cheap readings and one writing call. Only a model words an
idea. Nothing here reaches a network."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.plugins.scimap.server import ideas, images, questions, story  # noqa: E402
from plexora.plugins.scimap.tests import demo_cohort  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import made, world  # noqa: E402, F401


def _row(a, b, effect, **more):
    return {"label": f"{a} next to {b}", "names": [a, b], "effect": effect, "of": "chance", "scale": "log2",
            "unit": "image", "q": 0.001, "agree": [4, 4] if effect > 0 else [0, 4], **more}


def _found(title, *, cell="c1", tool="interaction", strength="tested", pair=None, groups=None, way="up"):
    return {"id": f"{cell}:0", "cell_id": cell, "number": 2, "step": "Step", "tool": tool, "theme": "neighbors",
            "title": title, "detail": "Neighbors 2 times as often as chance.", "stat": None, "way": way,
            "strength": strength, "over": "4 images", "outdated": False, "by": "person", "pair": pair,
            "groups": groups, "questions": [], "hypotheses": []}


# -- what was found, in plain words ---------------------------------------------------------------


def test_a_pair_reads_as_a_sentence_with_its_number():
    apart = story._pair(_row("CD8 T cell", "Beta cell", -0.56), "image")  # noqa: SLF001
    assert apart["title"] == "CD8 T cells and Beta cells are seldom next to each other" and apart["way"] == "down"
    assert apart["stat"] == {"value": "0.68\u00d7", "label": "chance"} and "in all 4 images" in apart["detail"]
    own = story._pair(_row("B cell", "B cell", 1.0), "image")  # noqa: SLF001
    assert own["title"] == "B cells are often next to each other"


def test_a_difference_between_groups_names_the_groups_and_cannot_read_as_a_rise():
    low = story._between({"label": "Macrophage", "effect": -1.15, "scale": "log2", "of": "responder",  # noqa: SLF001
                          "against": "non-responder", "n": 240, "unit": "patient"})
    assert low["title"] == "Macrophage is lower in responder than in non-responder"
    assert low["stat"]["value"].startswith("0.4") and low["groups"]["about"] == "Macrophage"
    beside = story._between({"label": "B cell next to CD4 T cell", "effect": 1.5, "scale": "log2",  # noqa: SLF001
                             "of": "responder", "against": "non-responder"})
    assert beside["title"] == "B cells sit beside CD4 T cells more in responder than in non-responder"
    assert beside["groups"]["about"] is None


def test_a_tiny_effect_is_not_a_highlight_however_many_samples_made_it_significant():
    assert not story._stands_out(_row("A cell", "B cell", 0.05, q=1e-9), False)  # noqa: SLF001
    assert story._stands_out(_row("A cell", "B cell", 0.5, q=1e-9), False)  # noqa: SLF001
    assert not story._stands_out(_row("A cell", "Unknown", 2.0), False)  # noqa: SLF001
    # A few images are a trend only when every one agrees.
    assert story._stands_out(_row("A cell", "B cell", 0.5, q=None), True)  # noqa: SLF001
    assert not story._stands_out(_row("A cell", "B cell", 0.5, q=None, agree=[3, 4]), True)  # noqa: SLF001


def test_what_leads_is_tested_then_between_groups_then_two_types():
    found = [_found("described", strength="described"), _found("own", pair={"a": "A", "b": "A", "effect": 1}),
             _found("pair", pair={"a": "A", "b": "B", "effect": 1}), _found("trend", strength="trend"),
             _found("groups", groups={"of": "x", "against": "y", "about": "A"})]
    assert [h["title"] for h in story.leading(found, 9)] == ["groups", "pair", "own", "trend", "described"]
    assert story.in_short(found)["text"] == "groups. pair. own."
    # The notes are counts, not a reading of them.
    assert story.in_short([_found("t", strength="trend")])["note"] == "No test ran: 1 of 1 is a trend over 4 images."
    assert story.in_short([{**_found("t", strength="trend"), "over": None}, _found("d", strength="described")])["note"] == \
        "No test ran: 1 of 2 are trends."
    assert story.in_short([_found("d", strength="described")] * 2)["note"] == "No test ran: 2 described."


# -- ideas lead on, never back ---------------------------------------------------------------------


def test_code_words_no_hypothesis():
    """Only a model states a hypothesis: what code offers from the steps is the analyses that have not run."""
    assert not hasattr(ideas, "rules") and not hasattr(ideas, "_from_steps")


def test_the_same_thing_in_other_words_is_told():
    assert ideas.alike("CD8 T cells and beta cells keep apart", "Beta cells keep apart from CD8 T cells")
    assert not ideas.alike("CD8 T cells and beta cells keep apart", "Macrophages gather near vessels")


def test_a_query_carries_biology_words_only():
    assert ideas.clean_query("CD8 T cell infiltration pancreatic islets insulitis type 1 diabetes") is not None
    assert ideas.clean_query("one") is None and ideas.clean_query(" ".join(["word"] * 20)) is None
    assert ideas.clean_query("slide 20231104 beta cells") == "slide beta cells"
    # A word that names a sample never leaves: dropped when it reads as an id, the query refused when it is a name.
    assert ideas.clean_query("beta cells in sample_g01 islets") == "beta cells in islets"
    assert ideas.clean_query("beta cells in lung a islets", private={"lung a"}) is None


def test_what_a_paper_is_said_to_report_needs_its_own_words():
    sources = {"s1": {"id": "s1", "title": "Islets", "text": "CD8 T cells reside in the exocrine pancreas of donors."}}
    said = {"earlier": "known", "source": "s1", "says": "They sit outside islets.", "quote": "reside in the exocrine pancreas"}
    kept = ideas.kept_earlier(said, ["s1"], sources)
    assert kept["label"] == "known" and kept["source"] == "s1" and kept["says"] == "They sit outside islets."
    # A paper that was not read for this card says nothing of it, whatever the reply names.
    assert ideas.kept_earlier({**said, "source": "s9"}, ["s1"], sources)["label"] == "not_in"
    said["quote"] = "words the paper never wrote at all"
    assert ideas.kept_earlier(said, ["s1"], sources) == {"label": "not_in", "n": 1, "source": None, "says": None, "adds": None}


def test_a_summary_is_kept_as_written_and_a_figure_the_findings_lack_is_named():
    text = "They keep apart, 0.68 times chance, at the first time point. It is 99 percent certain. A novel finding."
    kept, unresolved = ideas.kept_summary(text, {"0.68"})
    assert kept == text and unresolved == ["99"]
    assert ideas.kept_summary("They keep apart, 0.68 times chance.", {"0.68"}) == ("They keep apart, 0.68 times chance.", [])
    assert ideas.kept_summary("", {"1"}) == (None, [])


def test_a_written_idea_is_held_to_the_notebook():
    found = [_found("CD8 T cells and Beta cells keep apart", pair={"a": "CD8 T cell", "b": "Beta cell", "effect": -1})]
    forms = {"types": [{"name": "phenotype", "values": ["CD8 T cell", "Beta cell", "Macrophage"]}],
             "shapes": [{"id": "neighbors", "tool": "interaction", "pair": True,
                         "ways": [["more", "more than chance"], ["less", "less than chance"]]}]}
    idea = lambda text, **more: {"question": text[:-1] + "?", "text": text, "kind": "mechanism", "why": "w", "if_so": "s",  # noqa: E731
                                 "findings": ["F1"], "search": "cells islets pancreas immune", "needs": "", **more}
    said = {"ideas": [
        idea("Beta cells keep apart from CD8 T cells."),                                   # a finding again
        idea("CD8 T cells live in exocrine tissue outside the islets."),
        idea("Islet edges hold the few CD8 T cells that touch beta cells."),               # matched to the same test
        idea("Macrophages stand between the two."),                                        # matched to another pair
        idea("It is a new and unexplored thing entirely.", findings=[]),                   # matched to nothing
        idea("Dendritic cells reach islets at the first time point of a novel course.", findings=[])]}
    drafted = ideas.kept_ideas(said, found, known=["Do macrophages gather near vessels?"])
    # Written as biology: no analysis is named yet, and what a finding already says is not an idea.
    assert len(drafted) == 5 and all(i["tool"] is None and i["search"] for i in drafted)
    match = {"ideas": [
        {"idea": "I1", "tool": "hotspots", "earlier": "known", "source": "s1", "quote": "reside in the exocrine pancreas",
         "says": "They sit outside islets.", "adds": "Here it can be counted."},
        {"idea": "I2", "tool": "interaction", "a": "cd8 t cell", "b": "beta cell", "expect": "less"},
        {"idea": "I3", "tool": "interaction", "a": "macrophage", "b": "Beta cell", "expect": "more"},
        {"idea": "I4", "tool": "nothing_here"},
        {"idea": "I5", "tool": "hotspots"}]}
    sources = {"s1": {"id": "s1", "title": "Islets", "text": "CD8 T cells reside in the exocrine pancreas of donors."}}
    read = {drafted[0]["id"]: ["s1"]}
    can = {"hotspots", "interaction", "distance"}
    kept = ideas.matched(drafted, match, found, read, sources, can, forms)
    # No idea is dropped for a word in it.
    assert [i["tool"] for i in kept] == ["hotspots", "interaction", "hotspots"] and "first time point" in kept[2]["text"]
    assert kept[0]["sources"] == ["s1"] and kept[0]["basis"] == ["c1"] and kept[0]["by"] == "assistant"
    assert kept[0]["earlier"]["label"] == "known" and kept[2]["earlier"] is None and "search" not in kept[0]
    assert kept[1]["declared"]["a"] == "Macrophage" and kept[1]["declared"]["way"] == "more"
    assert kept[1]["declared"]["shape"] == "neighbors"
    # The form a pair fills is the notebook's own for that analysis: without one nothing is declared, and the
    # analysis its finding came from leads nowhere new.
    assert ideas.matched([drafted[2]], {"ideas": [{**match["ideas"][2], "idea": "I1"}]}, found, {}, {}, {"interaction"},
                         {**forms, "shapes": []}) == []
    # A model that copies an idea's words where its id was asked for is read in the order it answered.
    copied = {"ideas": [{**m, "idea": drafted[n]["question"]} for n, m in enumerate(match["ideas"])]}
    assert [i["tool"] for i in ideas.matched(drafted, copied, found, read, sources, can, forms)] == ["hotspots", "interaction", "hotspots"]
    # What cannot be tested here stays when it says what is missing.
    needs = ideas.kept_ideas({"ideas": [idea("The T cells that stay out recognize no islet antigen.", needs="T cell receptor sequencing.")]}, found)
    kept = ideas.matched(needs, {"ideas": [{"idea": "I1", "tool": ""}]}, found, {}, {}, can, forms)
    assert kept[0]["needs"] == "T cell receptor sequencing" and kept[0]["tool"] is None


# -- in a notebook --------------------------------------------------------------------------------


def _ledger(world, more=""):  # noqa: F811
    said = world.get("/questions" + more)
    assert said.status_code == 200, said.json
    return said.json["ledger"]


@pytest.fixture
def quiet(monkeypatch):
    """No paper search and no model: what a notebook shows by itself. The demo cohort's pairs are weak, so every
    pair that leans counts here."""
    monkeypatch.setattr(story, "ALPHA", 1.0)
    monkeypatch.setattr(ideas, "searching", lambda: (False, "Paper search is off (test)."))
    monkeypatch.setattr(ideas, "can_pay", lambda: False)


def _written(notebook_id, cell, tool="neighborhoods", text="The two types live in separate zones of the tissue."):
    """An idea as a round of thinking keeps it, for the findings as they are now."""
    idea = {"id": ideas.idea_id(text), "text": text, "question": "Do they live in separate zones?", "kind": "mechanism",
            "why": "w", "basis": [cell], "sources": [], "tool": tool, "shows": "s", "params": {}, "declared": None,
            "needs": None, "earlier": None, "by": "assistant"}

    def keep(book):
        book["ideas"] = [idea]
        book["made"] = {"key": ideas.key(story.highlights(notebook_id)), "at": 1.0, "by": "assistant", "paid": True}

    ideas._change(notebook_id, keep)  # noqa: SLF001
    return idea


def test_with_no_model_the_page_gets_highlights_and_the_analyses_not_run_and_no_worded_idea(world, quiet):  # noqa: F811
    mine, job = demo_cohort.step(world.id, "interaction")
    assert job["status"] == "done"
    said = _ledger(world, "?findings=1&ideas=1&map=1")
    found = said["findings"]["highlights"]
    assert found and all(h["cell_id"] == mine and h["title"] and h["strength"] in ("tested", "trend") for h in found)
    assert said["findings"]["short"]["text"] and said["findings"]["short"]["by"] == "steps"
    thought = said["ideas"]
    assert thought["ideas"] == [] and not thought["can_pay"]
    # What code offers: analyses the notebook has not run, each after the step it follows.
    assert thought["more"] and len(thought["more"]) <= 4
    assert all(m["tool"] != "interaction" and m["after"] and m["ask"] for m in thought["more"])
    assert questions.loops(said["map"]) == []


def test_a_written_idea_leads_on_in_the_map(world, quiet):  # noqa: F811
    mine, _ = demo_cohort.step(world.id, "interaction")
    _written(world.id, mine)
    said = _ledger(world, "?ideas=1&map=1")
    assert [i["by"] for i in said["ideas"]["ideas"]] == ["assistant"]
    assert all(m["tool"] != "neighborhoods" for m in said["ideas"]["more"])
    graph = said["map"]
    assert {n["column"] for n in graph["nodes"]} >= {"finding", "idea"} and questions.loops(graph) == []
    layer = graph["layers"]
    assert all(layer[e["from"]] < layer[e["to"]] for e in graph["edges"] if e["kind"] != "made_from")


def test_an_idea_set_aside_or_taken_up_is_not_offered_again(world, quiet):  # noqa: F811
    mine, _ = demo_cohort.step(world.id, "interaction")
    gone = _written(world.id, mine)
    assert [i["id"] for i in _ledger(world, "?ideas=1")["ideas"]["ideas"]] == [gone["id"]]
    said = world.post("/ideas", do="dismiss", idea=gone["id"])
    assert said.status_code == 200, said.json
    left = _ledger(world, "?ideas=1")["ideas"]
    assert gone["id"] not in [i["id"] for i in left["ideas"]] and left["hidden"] == 1
    assert ideas.load(world.id)["past"][gone["id"]] == gone["text"]
    world.post("/ideas", do="restore")
    assert gone["id"] in [i["id"] for i in _ledger(world, "?ideas=1")["ideas"]["ideas"]]


class _Scripted:
    """The calls of a round, answered from a list."""

    replies: list = []
    asked: list = []

    def __init__(self, notebook_id, stamp, conversation=None):
        self.n, self.charged, self.served = 0, 0, []

    def ask(self, task, system, prompt, schema_, max_tokens, capability="text_routine"):
        type(self).asked.append((task, system, prompt))
        self.n += 1
        self.charged += 100_000
        self.served.append({"task": task, "model": "m", "credits": 0.1, "in": 1, "out": 1})
        return type(self).replies.pop(0)


def test_a_paid_round_is_four_calls_and_what_it_writes_is_checked(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(story, "ALPHA", 1.0)
    mine, _ = demo_cohort.step(world.id, "interaction")
    found = story.leading(story.highlights(world.id), 9)
    pair = next(h for h in found if h["pair"] and h["pair"]["a"] != h["pair"]["b"])
    paper = {"id": "src_1", "title": "Where the cells sit", "year": 2020, "venue": "J", "url": "https://doi.org/x",
             "text": "the two cell types occupy separate zones of the tissue in every donor", "cited_by": 9}
    searched = []

    def search(notebook_id, queries):
        searched.extend(queries)
        return {"src_1": dict(paper)}, ["src_1"], None

    monkeypatch.setattr(ideas, "searching", lambda: (True, None))
    monkeypatch.setattr(ideas, "can_pay", lambda: True)
    monkeypatch.setattr(ideas, "_search", search)
    monkeypatch.setattr(ideas, "_Calls", _Scripted)
    write = {"summary": "The cell types keep to their own areas. It is 12345 times sure.", "titles": [],
             "ideas": [{"question": "x?", "text": pair["title"] + ".", "kind": "mechanism", "why": "w", "if_so": "s",
                        "findings": ["F1"], "search": "immune cells tissue zones", "needs": ""},
                       {"question": "Do the two types live in separate zones?", "kind": "mechanism",
                        "text": "The two types live in separate zones of the tissue, not side by side.", "why": "w",
                        "if_so": "each zone would hold one of the two.", "findings": ["F1"],
                        "search": "immune cell zones tissue exclusion", "needs": ""},
                       {"question": "Is it the staining?", "text": "One staining batch holds all images of one kind.",
                        "kind": "confounder", "why": "w", "if_so": "s", "findings": ["F1"],
                        "search": "staining batch multiplexed imaging", "needs": ""}]}
    match = {"ideas": [{"idea": "I1", "tool": "neighborhoods", "a": "", "b": "", "expect": "", "earlier": "known",
                        "source": "src_1", "quote": "occupy separate zones of the tissue",
                        "says": "The two types live in separate zones.", "adds": "Here it is seen in each image."},
                       {"idea": "I2", "tool": "", "a": "", "b": "", "expect": "", "earlier": "none", "source": "",
                        "quote": "", "says": "", "adds": ""}]}
    _Scripted.asked = []
    _Scripted.replies = [
        {"queries": [{"finding": "F1", "query": "immune cell tissue zones exclusion"}, {"finding": "F1", "query": "x y z w"},
                     {"finding": "F2", "query": "immune cell tissue zones exclusion"}], "tissue": "human tonsil"},
        {"findings": [{"finding": "F1", "earlier": "known", "source": "src_1", "says": "It was reported.",
                       "quote": "words this paper does not hold at all"}]},
        write, match]
    out = ideas.think(world.id, pay=True)
    assert out["made"] and out["problem"] is None and out["ideas"] == 2
    assert [t for t, _, _ in _Scripted.asked] == [ideas.TASK_READ, ideas.TASK_READ, ideas.TASK_WRITE, ideas.TASK_READ]
    # The model reads a bounded digest: findings and verdicts, never an image name.
    digest = _Scripted.asked[2][2]
    assert "F1" in digest and len(digest) < 6000
    # Ideas are written from the biology alone: the analyses that can run are shown to the matching call only.
    assert "CAN RUN HERE" not in digest and "neighborhoods:" not in digest and "CAN RUN HERE" in _Scripted.asked[3][2]
    # One search for each finding asked about and one for each idea; a query asked twice in a round is sent once.
    assert searched == ["immune cell tissue zones exclusion", "immune cell zones tissue exclusion", "staining batch multiplexed imaging"]
    book = ideas.load(world.id)
    # The summary stays as written; the figure the findings do not hold is named beside it.
    assert book["summary"]["text"] == "The cell types keep to their own areas. It is 12345 times sure."
    assert book["summary"]["unresolved"] == ["12345"]
    assert book["made"]["paid"] and len(book["made"]["calls"]) == 4 and book["made"]["notes"] == 1
    assert book["tissue"] == "human tonsil" and book["made"]["searches"] == 3
    said = _ledger(world, "?ideas=1&findings=1")
    written = [i for i in said["ideas"]["ideas"] if i["by"] == "assistant"]
    assert len(written) == 1 and written[0]["known"][0]["title"] == "Where the cells sit"
    assert written[0]["earlier"]["word"] == "Known" and written[0]["earlier"]["paper"]["url"] == "https://doi.org/x"
    assert said["findings"]["short"]["by"] == "assistant" and "Not in the findings: 12345." in said["findings"]["short"]["note"]
    assert [i["test"]["tool"] for i in said["ideas"]["ideas"]] == ["neighborhoods"]
    # A quote its paper does not hold: the finding says how many papers were read, and no more.
    assert [e["word"] for e in said["ideas"]["earlier"].values()] == ["Not in 1 paper read"] * len(said["ideas"]["earlier"])
    assert said["ideas"]["earlier"]
    # The artifact is no idea to follow: it stands on the card of the finding it doubts.
    assert [c["kind"] for c in said["ideas"]["checks"]] == ["confounder"]
    cards = said["research"]
    assert [s["id"] for s in cards["ideas"]["sections"]] == ["known"]
    assert any(k.get("idea") == said["ideas"]["checks"][0]["id"] for c in cards["findings"] for k in c["checks"])
    # Asked again with the same findings, nothing is looked up twice for them.
    _Scripted.asked, _Scripted.replies, searched[:] = [], [write, match], []
    ideas.think(world.id, pay=True)
    assert [t for t, _, _ in _Scripted.asked] == [ideas.TASK_WRITE, ideas.TASK_READ]
    assert "immune cell tissue zones exclusion" not in searched[:1] or len(searched) <= 2


def test_a_cohort_of_hundreds_costs_what_four_images_do():
    found = [_found(f"T{i} cells and U{i} cells sit together", cell=f"c{i % 7}",
                    pair={"a": f"T{i} cell", "b": f"U{i} cell", "effect": 1}) for i in range(400)]
    assert len(story.leading(found, story.DIGEST["found"])) == story.DIGEST["found"]


def test_the_image_registry_reads_hundreds_of_projects_in_one_pass():
    names = [f"p{i:03d}" for i in range(400)]
    built = images.build({"context": {"projects": names}}, {"images": names, "image_counts": {n: 5 for n in names}})
    assert len(built["entries"]) == 400 and built["unresolved"] == []
    assert all(e["project"] == e["value"] and e["status"] == images.MATCHED for e in built["entries"])
    assert all(v == {"values": [p], "primary": p, "status": "one"} for p, v in built["projects"].items())


def test_an_idea_taken_up_leads_from_its_finding_to_the_step_it_started(world, quiet):  # noqa: F811
    first, _ = demo_cohort.step(world.id, "interaction")
    _written(world.id, first)
    idea = next(i for i in _ledger(world, "?ideas=1")["ideas"]["ideas"] if i["test"])
    then, job = demo_cohort.step(world.id, idea["test"]["tool"])
    assert job["status"] == "done"
    # Said once its step has run: the steps no longer suggest it, and it is still the idea that was acted on.
    assert world.post("/ideas", do="started", idea=idea["id"], cell=then).status_code == 200
    said = _ledger(world, "?ideas=1&map=1")
    kept = next(i for i in said["ideas"]["ideas"] if i["id"] == idea["id"])
    assert kept["step"]["cell_id"] == then and kept["test"] is None
    # Its analysis is not offered again, by an idea or as a next step.
    tool = idea["test"]["tool"]
    assert all((i["test"] or {}).get("tool") != tool for i in said["ideas"]["ideas"])
    assert all(m["tool"] != tool for m in said["ideas"]["more"])
    graph = said["map"]
    node = next(n for n in graph["nodes"] if n["id"] == idea["id"])
    assert node["status"] == "taken"
    led = [(e["from"], e["to"]) for e in graph["edges"] if e["kind"] == "led"]
    assert (first, idea["id"]) in led and (idea["id"], then) in led
    layer = graph["layers"]
    assert layer[first] < layer[idea["id"]] < layer[then] and questions.loops(graph) == []
