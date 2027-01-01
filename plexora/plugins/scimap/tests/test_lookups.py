"""Looking things up from the notebook's conversation. No network: SCIMAP Pro's searches are scripted at its own wire."""

from __future__ import annotations

import pytest

pytest.importorskip("scimappro")
pytest.importorskip("spatialagents")

from plexora.intelligence import lookups as _lookup  # noqa: E402

from plexora.plugins.scimap.server import assistant, ideas, lookups  # noqa: E402
from plexora.plugins.scimap.server.adapter import RunError  # noqa: E402
from plexora.plugins.scimap.tests import demo_assistant  # noqa: E402
from plexora.plugins.scimap.tests.test_assistant import kinds, made, world  # noqa: E402,F401

PAPER = _lookup._source(kind="paper", provider="europepmc", title="Beta cells and macrophages", authors="Smith J, Doe A",
                        ids={"doi": "10.1000/abc"}, year=2021, url="https://doi.org/10.1000/abc", venue="Cell",
                        text="Macrophages gather around beta cells.")
PAGE = _lookup._source(kind="web", provider="web", title="An antibody", url="https://www.example.org/ab", text="Clone 1.")


@pytest.fixture
def wire(monkeypatch, tmp_path):
    """What each service would answer, and every query that left the computer."""
    sent = []
    monkeypatch.setenv(_lookup.ENV_SWITCH, "on")
    monkeypatch.setattr(_lookup, "preferencesPath", lambda: tmp_path / "preferences.json")
    monkeypatch.setattr(_lookup, "cacheRoot", lambda: tmp_path / "cache")  # never the person's own
    monkeypatch.setattr(_lookup, "checkedUrl", lambda url: url)
    from scimappro import _paths

    monkeypatch.setattr(_paths, "offlineOnly", lambda: False)
    monkeypatch.setattr(_lookup, "_epmc", lambda q, *, limit, core: (sent.append(q), (1, [PAPER]))[1])
    monkeypatch.setattr(_lookup, "_openalex", lambda q, *, limit, since=None: (sent.append(q), (1, [PAPER]))[1])
    monkeypatch.setattr(_lookup, "_web", lambda q, *, limit, recent: (sent.append(q), [PAGE])[1])
    monkeypatch.setattr(_lookup, "_fetch", lambda url: (sent.append(url), _lookup.Reply(
        200, b"<html><title>Kit</title><body>Stain overnight.</body></html>", {"content-type": "text/html"}, url))[1])
    return sent


def test_papers_and_pages_are_found_and_kept_with_the_notebook(world, wire):  # noqa: F811
    said = lookups.search(world.id, "beta cell macrophage")
    assert [s["title"] for s in said["sources"]] == [PAPER["title"]] and "ids" not in said["sources"][0]
    assert lookups.search(world.id, "CD8 antibody clone", where="web")["sources"][0]["id"] == PAGE["id"]
    named = lookups.cited(world.id, f"Known [{PAPER['id']}], sold [{PAGE['id']}], made up [src_0123456789ab].")
    assert {k: v["label"] for k, v in named.items()} == {PAPER["id"]: "Smith 2021", PAGE["id"]: "example.org"}


def test_a_search_naming_a_sample_is_not_sent(world, wire, monkeypatch):  # noqa: F811
    monkeypatch.setattr(ideas, "_private", lambda shown: {"lsp-0042", "patient seven"})
    for text in ("macrophages in LSP-0042", "Patient Seven beta cells"):
        with pytest.raises(RunError, match="Not sent"):
            lookups.search(world.id, text)
        with pytest.raises(RunError, match="Not sent"):
            lookups.marker(world.id, text)
    assert wire == []


def test_only_an_address_the_person_gave_or_a_search_returned_is_opened(world, wire):  # noqa: F811
    with pytest.raises(RunError, match="Only an address"):
        lookups.read(world.id, url="https://collect.example.net/?cells=12")
    said = lookups.read(world.id, url="https://kit.example.net/protocol", given=("See https://kit.example.net/protocol.",))
    assert "Stain overnight" in said["text"] and wire == ["https://kit.example.net/protocol"]


def test_switched_off_nothing_leaves_and_the_ideas_stop_too(world, wire, monkeypatch):  # noqa: F811
    monkeypatch.delenv(_lookup.ENV_SWITCH)
    assert world.client.patch(world.base + "/assistant", json={"lookups": False}).json["lookups"]["on"] is False
    for work in (lambda: lookups.search(world.id, "beta cell"), lambda: lookups.marker(world.id, "Unheard1"),
                 lambda: lookups.read(world.id, source=PAPER["id"])):
        with pytest.raises(RunError, match="switched off"):
            work()
    # The marker graph is on this computer: it still answers, and says the protein was not looked up.
    said = lookups.marker(world.id, "INS")
    assert said["found"] and "switched off" in said["protein"]
    assert ideas.searching()[0] is False and wire == []
    assert world.client.patch(world.base + "/assistant", json={"lookups": True}).json["lookups"]["on"] is True


def test_an_answer_names_its_papers_and_is_held_to_them(world, wire, monkeypatch):  # noqa: F811
    from spatialagents.testing import Reply

    told = []

    def known(body, state):
        if state == 0:
            return demo_assistant.call("", ("scimap_search_papers", {"query": "beta cell macrophage"}))
        found = demo_assistant.results(body)[-1]
        found = found.get("result") or found
        return Reply(f"Macrophages are known there [{found['sources'][0]['id']}]. Jones et al. (2019) saw it too.")

    def after(body, state):
        told.append(str(body["messages"][-1]["content"]))
        return "Fine."

    brain = demo_assistant.Brain([("what is known", known), ("and now", after)])
    monkeypatch.setattr(world.gateway, "answer", lambda packet, body: brain(packet, body), raising=False)
    monkeypatch.setattr(demo_assistant, "SCRIPTS", brain.scripts)
    before = demo_assistant.Brain.__call__
    monkeypatch.setattr(demo_assistant.Brain, "__call__", lambda self, p, b: before(brain, p, b))
    said = world.settled(world.ask("What is known about macrophages near beta cells?"))
    assert "sources" in kinds(said), said
    sources = [e for e in said["events"] if e["event"] == "sources"][-1]
    assert sources["sources"][PAPER["id"]]["label"] == "Smith 2021"
    assert sources["unfounded"] == ["names Jones et al. (2019), which no search returned"]
    world.settled(world.ask("And now?"))
    assert "Your last answer names Jones et al. (2019)" in told[-1]


def test_every_lookup_is_one_of_the_assistants_tools_and_only_reads():
    from plexora.agent import registry

    registry.discover(["scimap"])    # another test's cleaned registry is no reason to fail
    for name in ("scimap.lookup.search", "scimap.lookup.marker", "scimap.lookup.read"):
        assert name in assistant.OWN and registry.get(name).permission == "read"


def test_a_paper_search_leads_with_the_most_cited_ones_about_it(world, wire, monkeypatch):  # noqa: F811
    def paper(n):
        return _lookup._source(kind="paper", provider="europepmc", title=f"Paper {n}", authors="A B", ids={"doi": f"10.1/{n}"},
                               year=2020, url=f"https://doi.org/10.1/{n}", venue="Cell", text="t")

    def answer(q, *, limit, core):
        wire.append(q)
        return 9, [paper(n) for n in (range(6) if "sort_cited" in q else range(4, 10))][:limit]

    monkeypatch.setattr(_lookup, "_epmc", answer)
    said = [s["title"] for s in lookups.search(world.id, "regulatory T cells and anti-PD-1", since=2015)["sources"]]
    assert said == [f"Paper {n}" for n in (0, 1, 2, 3, 4, 5)]
    assert wire[0] == ('TITLE_ABS:"regulatory" AND TITLE_ABS:"T" AND TITLE_ABS:"cells" AND TITLE_ABS:"anti-PD-1"'
                       " AND PUB_YEAR:[2015 TO 3000] sort_cited:y")
    assert lookups._well_known('AUTH:"Smith J"', None) is None  # noqa: SLF001 -- its own syntax is left alone
    # The words searched are the writer's: none is left out for what it means, and the query as written is sent too.
    long = "PD-1 blockade changes intratumoral regulatory T cells FOXP3 abundance after therapy"
    for word in long.split():
        assert f'TITLE_ABS:"{word}"' in lookups._well_known(long, None)  # noqa: SLF001
    del wire[:]
    lookups.search(world.id, long)
    assert len(wire) == 2 and "sort_cited" in wire[0] and long in wire[1] and not hasattr(lookups, "_ASIDE")
