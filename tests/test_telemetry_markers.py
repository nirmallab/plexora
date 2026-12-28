"""Marker discovery: which names may leave the machine, once, and never a
gene's, a person's, or anything while it is not allowed."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from plexora.telemetry import config, markers, uploader
from plexora.telemetry.queue import default_path

PATH = markers.MARKERS_PATH
#: Two names no knowledge base has, one it has, and two that are no marker.
PANEL = ["DAPI", "CD45", "ZNF831_AF488", "Qwertin-7", "Channel 3"]

needs_resolver = pytest.mark.skipif(markers._versions() is None,
                                    reason="the installed biocognia_markers has no identify()")


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setenv("BIOCOGNIA_MARKER_GRAPH", str(tmp_path / "graph" / "overlay.json"))
    markers._reset_for_tests()
    yield
    markers._reset_for_tests()


@pytest.fixture
def on(telemetry_enabled, monkeypatch):
    """Telemetry started, reports allowed, against the fake service."""
    t, fake = telemetry_enabled
    monkeypatch.setattr(config, "marker_reports_allowed", lambda mode=None: True, raising=False)
    monkeypatch.setattr(uploader, "start", lambda _telemetry: False)
    t.start(None, "terminal")
    assert t._ready.wait(20)
    return t, fake


def settle(t):
    """Everything offered so far has been read and sent."""
    t.sync(20)
    for thread in threading.enumerate():
        if thread.name == "plexora-telemetry-markers":
            thread.join(20)


def answer(fake, status=202, times=1):
    fake.script(PATH, status, {"accepted": 2, "dropped": 0}, times=times)


# -- sanitize ----------------------------------------------------------------------


@pytest.mark.parametrize("name", [
    "ZNF831", "03_ZNF831_AF488", "PD-L1 (SP142)", "Histone H3.1 (K27me3)", "CK5/6", "HLA-A/B/C", "HLA-A*02",
    "TCRα/β", "4-1BB", "Ki-67 #2", "cPARP+cCASP3", "71790Dy162Di Foo1", "MARCO-1", "DEC1", "SEPT9",
    "x" * 40, "Granzyme B", "2'-5'-OAS"])
def test_a_marker_name_may_be_sent(name):
    assert markers.sanitize(name) == name


@pytest.mark.parametrize("name", [
    "", " ", "-", "7", "x" * 41, "CD3\nCD4", "CD3\x00", "CD3\u202e", "<script>alert(1)</script>",
    # numbers that identify
    "123456", "123-456", "10.0.0.1", "00:1a:2b:3c", "CD3_1234567", "MRN 12345", "617-555-1234", "12 34 56 78 90", "１２３４５６ab",
    # dates
    "2024-03-15", "CD3 2024-03", "3/15/2024", "3/15/24", "1-2-3", "15.03.24", "Foo 12 Mar 2024", "Mar 12, 2024", "03_Mar_24",
    "20240315",
    # addresses, paths and URLs
    "jane@lab.org", "jane.doe at lab.org", "/Users/jane/x", "~/data", "C:\\data", "C:data", "data/smith/img", "CD3 \u0418\u0432\u0430\u043d", "..",
    "image.ome.tif", "cells.csv", "https://x.y", "http:foo", "www.lab.edu", "lab.edu", "s3://bucket", "\\\\host\\share",
    # ids and people
    "3f2504e0-4f89-11d3-9a0c", "0123456789abcdef", "patient 12", "Subject_4", "Doe, Jane", "a=b&c", "x?y", "{x}",
    "`x`", '"x"', "$HOME", "%PATH%", "x;y", "x|y"])
def test_anything_else_is_dropped(name):
    assert markers.sanitize(name) is None


def test_the_users_own_names_are_dropped():
    own = markers._Own(whole=["Melanoma_study", "LSP11385", "ab"], words=["jdoe", "alexander"])
    for name in ("Melanoma_study", "melanoma study", "LSP-11385", "AB", "jdoe", "stain_jdoe", "JDOE-2",
                 "alexanderlab", "Alexander_AF488"):
        assert markers.sanitize(name, own) is None, name
    # One word of a longer name of theirs: a surname in the project's name.
    assert markers.sanitize("Smith", markers._Own(whole=["Smith_biopsy.ome.tif"])) is None
    assert markers.sanitize("04_smith_AF488", markers._Own(whole=["Smith biopsy"])) is None
    assert markers.sanitize("ZNF831", own) == "ZNF831"


# -- what is read ---------------------------------------------------------------------


@needs_resolver
def test_preview_holds_only_what_the_knowledge_base_lacks():
    body = markers.preview([*PANEL, "CK_1", "jane@lab.org"], "multiplex", "study")
    assert [(n["name"], n["key"], n["status"]) for n in body["names"]] == [
        ("ZNF831_AF488", "znf831", "unresolved"), ("Qwertin-7", "qwertin7", "unresolved"),
        ("CK_1", "ck1", "ambiguous")]
    assert set(body) == {"schema", "product", "kb_version", "resolver_version", "modality", "names"}
    assert body["product"] == "plexora" and body["schema"] == 1
    assert "study" not in json.dumps(body)


@needs_resolver
def test_a_name_is_dropped_when_its_marker_part_is_the_project():
    assert markers.preview(["03_Melstudy_AF488"], "multiplex", "melstudy")["names"] == []


@needs_resolver
def test_a_name_the_user_taught_carries_what_it_was_taught_as():
    from plexora.ai import vocabulary

    vocabulary.clear_cache()
    try:
        assert vocabulary.learn([{"canonical": "ZNF831", "role": "state", "compartment": "nuclear"}],
                                source="user") == ["ZNF831"]
        assert vocabulary.learn([{"canonical": "Qwertin", "role": "state", "compartment": "nuclear"}],
                                source="ai") == ["Qwertin"]
        names = markers.preview(["ZNF831_AF488", "Qwertin"], "multiplex", "study")["names"]
        assert names == [
            {"name": "ZNF831_AF488", "key": "znf831", "status": "taught", "taught_as": "m:znf831"},
            {"name": "Qwertin", "key": "qwertin", "status": "unresolved"}]
    finally:
        vocabulary.clear_cache()


@pytest.mark.parametrize("modality", ["transcripts", "xenium", "visium", "visium_hd", "expression", "rna",
                                      "he", "xenium_morphology", "none", "", None, "something new"])
def test_genes_are_never_read(on, modality):
    t, fake = on
    assert markers.offer(["Qwertin7"], modality, "study") is False
    assert markers.preview(["Qwertin7"], modality, "study")["names"] == []
    settle(t)
    assert markers.waiting() == [] and not fake.of(PATH)


@needs_resolver
def test_a_gene_table_is_not_a_panel_whatever_it_says(on, monkeypatch):
    t, fake = on
    assert markers.offer([f"Qwertin{i}" for i in range(markers.MAX_PANEL + 1)], "multiplex", "study") is False
    spots = SimpleNamespace(name="study", bundles=(), all_layers=[SimpleNamespace(modality="transcripts", src=None)])
    monkeypatch.setattr(markers, "_project", lambda _key: spots)
    assert markers.offer(PANEL, "multiplex", "study") is True
    settle(t)
    assert markers.waiting() == [] and not fake.of(PATH)


@needs_resolver
def test_sample_data_and_tutorials_are_left_out(on, monkeypatch):
    from plexora import samples

    t, fake = on
    assert markers.offer(PANEL, "multiplex", "study", driver="tutorial") is False
    sample = SimpleNamespace(name="mine", bundles=(), all_layers=[
        SimpleNamespace(modality="multiplex", src=str(samples.folder() / "exemplar-001" / "image.ome.tif"))])
    monkeypatch.setattr(markers, "_project", lambda _key: sample)
    markers.offer(PANEL, "multiplex", "mine")
    settle(t)
    assert markers.waiting() == [] and not fake.of(PATH)
    monkeypatch.setattr(markers, "_project", lambda key: SimpleNamespace(name=key, bundles=(), all_layers=[]))
    markers.offer(PANEL, "multiplex", "exemplar-001")
    settle(t)
    assert not fake.of(PATH)


@needs_resolver
def test_at_most_64_names(on):
    names = markers.preview([f"Qwertin{'abcdefghijklmnop'[i // 16]}{'abcdefghijklmnop'[i % 16]}" for i in range(100)],
                            "multiplex", "study")["names"]
    assert len(names) == 64


# -- sending ----------------------------------------------------------------------------


@needs_resolver
def test_what_is_sent_is_the_preview_and_only_once(on):
    t, fake = on
    answer(fake, times=3)
    expected = markers.preview(PANEL, "multiplex", "study")
    assert markers.offer(PANEL, "multiplex", "study") is True
    settle(t)
    markers.offer(PANEL, "multiplex", "study")
    settle(t)
    (request,) = fake.of(PATH)
    assert request["json"] == expected
    assert request["headers"]["Authorization"] == "Bearer PLEXORAT1.test.token"
    assert t.client_block()["install_id"] not in request["body"].decode()
    markers.offer(PANEL, "multiplex", "another study")
    settle(t)
    assert len(fake.of(PATH)) == 2
    assert "study" not in default_path().with_name(markers.LEDGER).read_text()


@needs_resolver
def test_a_new_knowledge_base_or_resolver_is_reported_to_again(on, monkeypatch):
    t, fake = on
    answer(fake, times=2)
    markers.offer(PANEL, "multiplex", "study")
    settle(t)
    monkeypatch.setattr(markers, "_versions", lambda: ("99", "2099-01-01.1"))
    markers.offer(PANEL, "multiplex", "study")
    settle(t)
    assert [r["json"]["resolver_version"] for r in fake.of(PATH)][-1] == "99" and len(fake.of(PATH)) == 2


@needs_resolver
@pytest.mark.parametrize("status, attempts", [(503, 2), (429, 2), (404, 1), (400, 1)])
def test_a_failure_is_tried_once_more_at_most_and_is_silent(on, capsys, status, attempts):
    t, fake = on
    answer(fake, status, times=9)
    for _ in range(4):
        markers.offer(PANEL, "multiplex", "study")
        settle(t)
    assert len(fake.of(PATH)) == attempts
    assert t.enabled and capsys.readouterr().err == ""


@needs_resolver
def test_not_allowed_starts_no_thread_and_sends_nothing_but_can_be_shown(on, monkeypatch):
    t, fake = on
    monkeypatch.setattr(config, "marker_reports_allowed", lambda mode=None: False, raising=False)
    monkeypatch.setattr(markers, "threading", SimpleNamespace(
        Thread=lambda *a, **k: pytest.fail("a thread was started")))
    markers.offer(PANEL, "multiplex", "study")
    t.sync(20)
    assert not fake.requests
    assert markers.waiting() == [{"name": "ZNF831_AF488", "key": "znf831", "status": "unresolved"},
                                 {"name": "Qwertin-7", "key": "qwertin7", "status": "unresolved"}]
    assert not default_path().with_name(markers.LEDGER).exists()


@needs_resolver
def test_a_missing_permission_is_a_no(on, monkeypatch):
    t, fake = on
    monkeypatch.delattr(config, "marker_reports_allowed", raising=False)
    markers.offer(PANEL, "multiplex", "study")
    settle(t)
    assert not fake.requests


def test_off_reads_nothing():
    from plexora.telemetry.client import telemetry

    assert not telemetry.enabled
    assert markers.offer(PANEL, "multiplex", "study") is False
    assert markers.waiting() == []


@needs_resolver
def test_waiting_is_bounded(on, monkeypatch):
    t, _fake = on
    monkeypatch.setattr(markers, "MAX_WAITING", 3)
    answer(_fake, times=5)
    for number, word in enumerate(("Aqwert", "Bqwert", "Cqwert", "Dqwert", "Eqwert")):
        markers.offer([word], "multiplex", f"study {number}")
    settle(t)
    assert [entry["name"] for entry in markers.waiting()] == ["Cqwert", "Dqwert", "Eqwert"]


def test_offering_costs_the_caller_almost_nothing(on, monkeypatch):
    """The knowledge base, the projects and the network are the worker's."""
    t, _fake = on
    held = []
    monkeypatch.setattr(t, "defer", held.append)
    for forbidden in ("_build", "_versions", "_project", "_own_names", "_ledger"):
        monkeypatch.setattr(markers, forbidden, lambda *a, **k: pytest.fail("work on the calling thread"))
    names = [f"Marker{i}" for i in range(markers.MAX_PANEL)]
    best = min(_timed(lambda: markers.offer(names, "multiplex", "study")) for _ in range(200))
    assert best < 0.0005 and len(held) == 200


def _timed(call):
    started = time.perf_counter()
    call()
    return time.perf_counter() - started


def test_offer_never_raises(on):
    for names in (None, 7, [], [None], object()):
        markers.offer(names, "multiplex", "study")
    settle(on[0])
