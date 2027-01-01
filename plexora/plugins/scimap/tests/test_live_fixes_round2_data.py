"""What the second live AI test (2026-12-31) found about files: two Plexora libraries on a table in one folder shared one
working file, and the second one's Prepare removed the first one's results without a word."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("scimappro")

from plexora import paths  # noqa: E402
from plexora.plugins.scimap.server import notebooks, sharing, store, working  # noqa: E402
from plexora.plugins.scimap.tests.test_scimap_flow import _add, _ok, _run, client  # noqa: E402,F401
from plexora.plugins.scimap.tests.test_two_phase_commit import API, _idle  # noqa: E402


def _library(monkeypatch, folder):
    """Work from here on as another person's Plexora: its own notebooks, the same tables."""
    _idle()
    monkeypatch.setattr(paths, "scimap_root", lambda: Path(folder))


def _prepared(client, title):  # noqa: F811
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil", "title": title}))
    nb, cell = made["notebook_id"], made["view"]["notebook"]["cells"][0]["id"]
    _run(client, nb, cell)
    return nb, cell, Path(store.load(nb)["working"]["path"])


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_preparing_never_writes_over_a_file_another_library_made(client, tmp_path, monkeypatch):  # noqa: F811
    _library(monkeypatch, tmp_path / "alice")
    alice, hers, first = _prepared(client, "Alice's")
    _run(client, alice, _add(client, alice, "cluster", {"method": "kmeans", "k": 4, "label": "groups"}))
    before = _digest(first)

    _library(monkeypatch, tmp_path / "bob")
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil", "title": "Bob's"}))
    bob, his = made["notebook_id"], made["view"]["notebook"]["cells"][0]["id"]
    assert not (store.load(bob).get("working") or {}).get("path"), "it would write its steps into her file"
    planned = notebooks.prepare_plan(store.load(bob))
    _run(client, bob, his)
    second = Path(store.load(bob)["working"]["path"])
    assert second != first and second.parent == first.parent
    assert Path(planned["path"]) == second and not planned["exists"], "the card names the file that will be made"
    assert _digest(first) == before

    # Each one's next Prepare remakes its own file, and no third one.
    _run(client, bob, his)
    assert Path(store.load(bob)["working"]["path"]) == second and _digest(first) == before
    _library(monkeypatch, tmp_path / "alice")
    kept = _digest(second)
    _run(client, alice, hers)
    assert Path(store.load(alice)["working"]["path"]) == first and _digest(first) != before
    assert _digest(second) == kept
    assert sorted(p.name for p in first.parent.glob("*.h5ad")) == sorted([first.name, second.name])


def test_a_file_from_before_the_library_was_recorded_is_still_its_notebooks_own(client, tmp_path, monkeypatch):  # noqa: F811
    _library(monkeypatch, tmp_path / "alice")
    nb, cell, path = _prepared(client, "Old")
    with working.writing(str(path)):
        held = working.read_record(path)
        held.pop("library")
        working.write_record(str(path), held)
    _run(client, nb, cell)
    assert Path(store.load(nb)["working"]["path"]) == path


def test_a_file_someone_else_prepared_over_ones_own_is_neither_prepared_over_nor_deleted(client, tmp_path, monkeypatch):  # noqa: F811
    """A clash from before this was fixed: both libraries' notebooks point at the one file, which is the second's now."""
    _library(monkeypatch, tmp_path / "alice")
    alice, hers, path = _prepared(client, "Alice's")
    with working.writing(str(path)):
        working.write_record(str(path), {**working.read_record(path), "prepared_at": 1.0, "library": "lib_of_bob"})
    before = _digest(path)
    assert not sharing.ours(path)
    _run(client, alice, hers)
    assert Path(store.load(alice)["working"]["path"]) != path and _digest(path) == before

    store.mutate(alice, lambda doc: doc["working"].update(path=str(path)))
    gone = notebooks.delete_notebooks([alice], data=True)
    assert path.is_file() and str(path) not in gone["removed"]


def test_a_kept_file_of_a_deleted_notebook_opens_again_and_is_not_prepared_over(client, tmp_path, monkeypatch):  # noqa: F811
    _library(monkeypatch, tmp_path / "alice")
    nb, _cell, path = _prepared(client, "First")
    notebooks.delete_notebooks([nb], data=False)
    before = _digest(path)
    made = _ok(client.post(API, json={"kind": "project", "ref": "tonsil", "title": "Again"}))
    again = made["notebook_id"]
    assert store.load(again)["working"]["path"] == str(path), "this library made it: its results are there to read"
    _run(client, again, made["view"]["notebook"]["cells"][0]["id"])
    assert store.load(again)["working"]["path"] != str(path) and _digest(path) == before
