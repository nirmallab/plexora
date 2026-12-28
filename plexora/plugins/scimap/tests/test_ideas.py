"""What the steps found, said plainly (server/story.py), and the ideas that lead on from it (server/ideas.py):
free from the steps, then papers, then two cheap readings and one writing call. Nothing here reaches a network."""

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
    assert apart["title"] == "CD8 T cells and Beta cells keep apart" and apart["way"] == "down"
    assert apart["stat"] == {"value": "0.68\u00d7", "label": "chance"} and "in all 4 images" in apart["detail"]
    own = story._pair(_row("B cell", "B cell", 1.0), "image")  # noqa: SLF001
    assert own["title"] == "B cells gather with their own kind"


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
    assert "too few to test" in story.in_short([_found("t", strength="trend")])["note"]


# -- ideas lead on, never back ---------------------------------------------------------------------


def test_a_rule_idea_is_tested_by_another_analysis_and_never_one_already_run():
    found = [_found("A cells and B cells keep apart", pair={"a": "A cell", "b": "B cell", "effect": -1})]
    can = {"interaction", "neighborhoods", "distance", "compare"}
    made_ = ideas.rules(found, can, ran={"interaction"}, groups=[{"name": "arm"}], few=3)
    assert {i["tool"] for i in made_} == {"neighborhoods", "distance", "compare"}
    assert all(i["basis"] == ["c1"] and i["by"] == "steps" for i in made_)
    assert next(i for i in made_ if i["tool"] == "compare")["params"] == {"what": "result", "by": "arm"}
    again = ideas.rules(found, can, ran={"interaction", "neighborhoods", "distance", "compare"}, groups=[{"name": "arm"}])
    assert again == []
    # A type beside its own kind leads nowhere new.
    assert ideas.rules([_found("own", pair={"a": "A cell", "b": "A cell", "effect": 1})], can) == []


def test_a_trend_in_few_samples_asks_for_more_samples_not_another_run():
    found = [_found("A cells and B cells sit together", strength="trend", pair={"a": "A cell", "b": "B cell", "effect": 1})]
    idea, = ideas.rules(found, set(), few=3)
    assert idea["tool"] is None and "3 samples" in idea["needs"] and "new samples" in idea["text"]


def test_a_group_difference_leads_to_where_it_sits_and_no_analysis_is_offered_a_third_time():
    found = [_found(f"{n} is lower in x than in y", cell=f"c{i}", tool="compare", way="down",
                    groups={"of": "x", "against": "y", "about": n}) for i, n in enumerate(("Macrophage", "B cell"))]
    found += [_found("A cells and B cells sit together", cell="c9", pair={"a": "A cell", "b": "B cell", "effect": 1})]
    made_ = ideas.rules(found, {"neighborhoods", "survival", "distance"}, ran={"compare", "interaction"})
    tools = [i["tool"] for i in made_]
    assert tools.count("neighborhoods") == ideas.PER_TOOL and "survival" in tools and "compare" not in tools
    # One idea from each finding in turn.
    assert len({i["basis"][0] for i in made_[:3]}) == 3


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


def test_a_note_needs_its_papers_own_words():
    sources = {"s1": {"id": "s1", "title": "Islets", "text": "CD8 T cells reside in the exocrine pancreas of donors."}}
    found = [_found("x")]
    said = {"kept": [{"source": "s1", "finding": "F1", "says": "They sit outside islets.",
                      "quote": "reside in the exocrine pancreas"},
                     {"source": "s1", "finding": "F1", "says": "Twice.", "quote": "reside in the exocrine pancreas"},
                     {"source": "s9", "finding": "F1", "says": "Not a paper found.", "quote": "reside in the exocrine"}]}
    note, = ideas.kept_notes(said, sources, found)
    assert note["source"] == "s1" and note["cell"] == "c1"
    for note in said["kept"]:
        note["quote"] = "words the paper never wrote at all"
    assert ideas.kept_notes(said, sources, found) == []


def test_a_summary_keeps_only_the_figures_the_findings_gave():
    kept = ideas.kept_summary("They keep apart, 0.68 times chance. It is 99 percent certain. A novel finding.", {"0.68"})
    assert kept == "They keep apart, 0.68 times chance."


def test_a_written_idea_is_held_to_the_notebook():
    found = [_found("CD8 T cells and Beta cells keep apart", pair={"a": "CD8 T cell", "b": "Beta cell", "effect": -1})]
    notes = [{"source": "s1", "says": "x", "cell": "c1"}]
    forms = {"types": [{"name": "phenotype", "values": ["CD8 T cell", "Beta cell", "Macrophage"]}],
             "shapes": [{"id": "neighbors"}]}
    said = {"ideas": [
        {"text": "Beta cells keep apart from CD8 T cells.", "tool": "distance", "findings": ["F1"]},          # a finding again
        {"text": "CD8 T cells live in exocrine tissue outside the islets.", "tool": "hotspots", "findings": ["F1"],
         "sources": ["s1", "s7"], "kind": "mechanism", "why": "w", "shows": "s"},
        {"text": "Islet edges hold the few CD8 T cells that touch beta cells.", "tool": "interaction",
         "findings": ["F1"], "a": "cd8 t cell", "b": "beta cell", "expect": "less"},                          # the same test
        {"text": "Macrophages stand between the two.", "tool": "interaction", "findings": ["F1"],
         "a": "macrophage", "b": "Beta cell", "expect": "more"},                                              # another pair
        {"text": "It is a new and unexplored thing entirely.", "tool": "nothing_here"},                        # leads nowhere
        {"text": "This is a novel discovery about islets.", "tool": "hotspots"}]}
    kept = ideas.kept_ideas(said, found, notes, {"hotspots", "interaction", "distance"}, forms,
                            known=["Do macrophages gather near vessels?"])
    assert [i["tool"] for i in kept] == ["hotspots", "interaction"]
    assert kept[0]["sources"] == ["s1"] and kept[0]["basis"] == ["c1"] and kept[0]["by"] == "assistant"
    assert kept[1]["declared"]["a"] == "Macrophage" and kept[1]["declared"]["way"] == "more"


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


def test_the_page_gets_highlights_ideas_and_a_map_that_only_leads_on(world, quiet):  # noqa: F811
    mine, job = demo_cohort.step(world.id, "interaction")
    assert job["status"] == "done"
    said = _ledger(world, "?findings=1&ideas=1&map=1")
    found = said["findings"]["highlights"]
    assert found and all(h["cell_id"] == mine and h["title"] and h["strength"] in ("tested", "trend") for h in found)
    assert said["findings"]["short"]["text"] and said["findings"]["short"]["by"] == "steps"
    thought = said["ideas"]
    assert thought["ideas"] and all(i["by"] == "steps" for i in thought["ideas"]) and not thought["can_pay"]
    # No idea is tested by the analysis its finding came from, and none opens a step the notebook has.
    assert all((i["test"] or {}).get("tool") != "interaction" for i in thought["ideas"])
    assert all(m["tool"] != "interaction" for m in thought["more"]) and len(thought["more"]) <= 4
    graph = said["map"]
    assert {n["column"] for n in graph["nodes"]} >= {"finding", "idea"} and questions.loops(graph) == []
    layer = graph["layers"]
    assert all(layer[e["from"]] < layer[e["to"]] for e in graph["edges"] if e["kind"] != "made_from")


def test_an_idea_set_aside_or_taken_up_is_not_offered_again(world, quiet):  # noqa: F811
    demo_cohort.step(world.id, "interaction")
    first = _ledger(world, "?ideas=1")["ideas"]["ideas"]
    gone = first[0]
    said = world.post("/ideas", do="dismiss", idea=gone["id"])
    assert said.status_code == 200, said.json
    left = _ledger(world, "?ideas=1")["ideas"]
    assert gone["id"] not in [i["id"] for i in left["ideas"]] and left["hidden"] == 1
    assert ideas.load(world.id)["past"][gone["id"]] == gone["text"]
    world.post("/ideas", do="restore")
    assert gone["id"] in [i["id"] for i in _ledger(world, "?ideas=1")["ideas"]["ideas"]]


class _Scripted:
    """The three calls of a round, answered from a list."""

    replies: list = []
    asked: list = []

    def __init__(self, notebook_id, stamp):
        self.n, self.charged, self.served = 0, 0, []

    def ask(self, task, system, prompt, schema_, max_tokens, capability="text_routine"):
        type(self).asked.append((task, prompt))
        self.n += 1
        self.charged += 100_000
        self.served.append({"task": task, "model": "m", "credits": 0.1, "in": 1, "out": 1})
        return type(self).replies.pop(0)


def test_a_paid_round_is_three_calls_and_what_it_writes_is_checked(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(story, "ALPHA", 1.0)
    mine, _ = demo_cohort.step(world.id, "interaction")
    found = story.leading(story.highlights(world.id), 9)
    pair = next(h for h in found if h["pair"] and h["pair"]["a"] != h["pair"]["b"])
    paper = {"id": "src_1", "title": "Where the cells sit", "year": 2020, "venue": "J", "url": "https://doi.org/x",
             "text": "the two cell types occupy separate zones of the tissue in every donor", "cited_by": 9}
    monkeypatch.setattr(ideas, "searching", lambda: (True, None))
    monkeypatch.setattr(ideas, "can_pay", lambda: True)
    monkeypatch.setattr(ideas, "_search", lambda notebook_id, queries: ({"src_1": paper}, ["src_1"], None))
    monkeypatch.setattr(ideas, "_Calls", _Scripted)
    _Scripted.asked = []
    _Scripted.replies = [
        {"queries": ["immune cell tissue zones exclusion", "x"], "tissue": ""},
        {"kept": [{"source": "src_1", "finding": "F1", "says": "The two types live in separate zones.",
                   "quote": "occupy separate zones of the tissue"}]},
        {"summary": "The cell types keep to their own areas. It is 12345 times sure.",
         "ideas": [{"text": pair["title"] + ".", "tool": "neighborhoods", "findings": ["F1"]},
                   {"text": "The two types live in separate zones of the tissue, not side by side.", "kind": "mechanism",
                    "tool": "neighborhoods", "findings": ["F1"], "sources": ["src_1"], "why": "w", "shows": "s"}]}]
    out = ideas.think(world.id, pay=True)
    assert out["made"] and out["problem"] is None and out["ideas"] == 1
    assert [t for t, _ in _Scripted.asked] == [ideas.TASK_READ, ideas.TASK_READ, ideas.TASK_WRITE]
    # The model reads a bounded digest: findings and verdicts, never an image name.
    digest = _Scripted.asked[2][1]
    assert "F1" in digest and len(digest) < 6000
    book = ideas.load(world.id)
    assert book["summary"]["text"] == "The cell types keep to their own areas."
    assert book["made"]["paid"] and len(book["made"]["calls"]) == 3 and book["made"]["notes"] == 1
    said = _ledger(world, "?ideas=1&findings=1")
    written = [i for i in said["ideas"]["ideas"] if i["by"] == "assistant"]
    assert len(written) == 1 and written[0]["known"][0]["title"] == "Where the cells sit"
    assert said["findings"]["short"]["by"] == "assistant"
    # A rule idea that would open the same analysis steps aside for the written one.
    assert [i["test"]["tool"] for i in said["ideas"]["ideas"]].count("neighborhoods") == 1


def test_a_cohort_of_hundreds_costs_what_four_images_do():
    found = [_found(f"T{i} cells and U{i} cells sit together", cell=f"c{i % 7}",
                    pair={"a": f"T{i} cell", "b": f"U{i} cell", "effect": 1}) for i in range(400)]
    assert len(story.leading(found, story.DIGEST["found"])) == story.DIGEST["found"]
    assert len(ideas.rules(found, {"neighborhoods", "distance"})) <= ideas.RULE_PAIRS * 2


def test_the_image_registry_reads_hundreds_of_projects_in_one_pass():
    names = [f"p{i:03d}" for i in range(400)]
    built = images.build({"context": {"projects": names}}, {"images": names, "image_counts": {n: 5 for n in names}})
    assert len(built["entries"]) == 400 and built["unresolved"] == []
    assert all(e["project"] == e["value"] and e["status"] == images.MATCHED for e in built["entries"])
    assert all(v == {"values": [p], "primary": p, "status": "one"} for p, v in built["projects"].items())


def test_an_idea_taken_up_leads_from_its_finding_to_the_step_it_started(world, quiet):  # noqa: F811
    first, _ = demo_cohort.step(world.id, "interaction")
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
