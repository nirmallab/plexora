"""The owner's notes of 2026-12-16 on a notebook of four image pieces.

* Opening the notebook took 11 s, and every edit (adding UMAP) waited as long:
  a view asked each piece's gates some 60 times, and every reading loaded the
  whole table to know the markers' ranges. A reading is now kept while its
  table, its state database and the project registry are unchanged on disk.
* The project list parsed the 1.6 MB registry some 150 times a view; it is
  kept while the registry files are unchanged.
* Clicking UMAP again while the first click was still being answered added a
  second UMAP step, and nothing on the row said it was being added.
"""

from __future__ import annotations

import os
from pathlib import Path

from plexora.plugins.scimap.server import gates

STATIC = Path(__file__).resolve().parents[1] / "static"


def _touch(path):
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))


def test_a_projects_gates_are_read_again_only_when_a_file_they_come_from_changes(monkeypatch, tmp_path):
    from plexora import api, paths
    from plexora.plugins.gating.server import model
    from plexora.server.models import database_model

    table = tmp_path / "p1.csv"
    table.write_text("x\n1\n")
    db = tmp_path / "p1.db"
    db.write_bytes(b"rows")
    registry = tmp_path / "config.json"
    registry.write_text("{}")

    class Table:
        markers = ["CD3", "CD8"]

    class Ds:
        table = Table()

    reads = []
    monkeypatch.setattr(gates, "_table_of", lambda project: str(table))
    monkeypatch.setattr(database_model, "_db_path_for_datasource", lambda project: db)
    monkeypatch.setattr(paths, "config_path", lambda root=None: registry)
    monkeypatch.setattr(api, "project_data", lambda project: Ds())
    monkeypatch.setattr(model, "gate_rows", lambda ds: [{"channel": "CD3"}])
    monkeypatch.setattr(model, "revision", lambda ds: "r1")
    monkeypatch.setattr(model, "active_gates", lambda ds: reads.append(1) or {"CD3": (1.0, 9.0)})
    gates._seen.clear()
    gates._kept.clear()

    first = gates._gates_of("p1")
    assert first["active"] == {"CD3": (1.0, 9.0)} and len(reads) == 1
    for _ in range(5):
        assert gates._gates_of("p1") == first
    assert len(reads) == 1, "an unchanged project is not read again"

    for changed in (table, db, registry):
        _touch(changed)
        gates._gates_of("p1")
    assert len(reads) == 4, "a new table, gate store or registry is read again"


def test_a_reading_that_failed_is_not_kept(monkeypatch, tmp_path):
    from plexora import api, paths
    from plexora.plugins.gating.server import model
    from plexora.server.models import database_model

    table = tmp_path / "p1.csv"
    table.write_text("x\n")
    monkeypatch.setattr(gates, "_table_of", lambda project: str(table))
    monkeypatch.setattr(database_model, "_db_path_for_datasource", lambda project: tmp_path / "p1.db")
    monkeypatch.setattr(paths, "config_path", lambda root=None: tmp_path / "config.json")

    class Ds:
        class table:  # noqa: N801 -- the attribute the code reads
            markers = ["CD3"]

    calls = []

    def revision(ds):
        calls.append(1)
        raise OSError("store busy")

    monkeypatch.setattr(api, "project_data", lambda project: Ds())
    monkeypatch.setattr(model, "gate_rows", lambda ds: [])
    monkeypatch.setattr(model, "revision", revision)
    gates._seen.clear()
    gates._kept.clear()
    gates._gates_of("p1")
    gates._gates_of("p1")
    assert len(calls) == 2


def test_the_project_list_is_parsed_again_only_when_a_registry_changes(monkeypatch, tmp_path):
    from plexora import paths
    from plexora.api import records
    from plexora.server.models.project import Project

    root = tmp_path / "root"
    root.mkdir()
    (root / "config.json").write_text("{}")
    loads = []
    monkeypatch.setattr(paths, "roots", lambda: [root])
    monkeypatch.setattr(Project, "load_all", staticmethod(lambda data_root=None: loads.append(1) or {"b": {}, "a": {}}))
    records._listed.clear()

    assert records.list_projects() == ["a", "b"]
    names = records.list_projects()
    names.append("mine")
    assert records.list_projects() == ["a", "b"], "a caller's change to its list is its own"
    assert len(loads) == 1

    _touch(root / "config.json")
    records.list_projects()
    assert len(loads) == 2


def test_a_tool_picked_again_while_it_is_being_added_is_the_same_pick():
    source = (STATIC / "scimapWorkspace.js").read_text(encoding="utf-8")
    add = source[source.index("        addTool(toolId, params, after, opts) {"):source.index("        async addToolNow(")]
    assert "if (this.adding.has(key)) return this.adding.get(key);" in add
    assert 'node.classList.toggle("is-adding", on);' in add and ".finally(" in add
    css = (STATIC / "scimap.css").read_text(encoding="utf-8")
    assert ".sm-tool.is-adding::after" in css and ".sm-lib-card.is-adding::after" in css
