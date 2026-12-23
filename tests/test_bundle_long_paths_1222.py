"""A copy of a project in a deep data root (2026-12-22).

Separate samples copies the image's project once per piece (bundles.copy_project). The copy is staged under
`<root>/.importing-<bundle id>/projects/<id>/state/<name>.db`, and renaming its rows wrote SQLite's rollback
journal beside it, `<name>.db-journal`. In a data root 114 characters deep, with image names 42 characters
long, the journal's path came to 260 characters, which Windows refuses (long paths off): every write failed
with "unable to open database file", no piece got a project, and the Gate step then refused different gates
for two pieces of one image.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest

from plexora.server.models import bundles

LIMIT = 260


def _db_at(base: Path, journal_length: int) -> Path:
    """A database whose rollback journal's path would be `journal_length` characters long."""
    name = "p.db"
    need = journal_length - len(str(base)) - 1 - len(name) - len("-journal") - 1
    parts = []
    while need > 0:
        n = min(60, need)
        parts.append("f" * n)
        need -= n + 1
    folder = base.joinpath(*parts)
    folder.mkdir(parents=True)
    # Written where it is short (written there, its own journal would be over the limit), then moved in.
    made = base / name
    connection = sqlite3.connect(str(made))
    with connection:
        connection.execute("CREATE TABLE channels (datasource TEXT, value TEXT)")
        connection.execute("INSERT INTO channels VALUES ('old', 'a'), ('other', 'b')")
    connection.close()
    db = folder / name
    os.replace(made, db)
    return db


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' 260-character path limit")
def test_rows_are_renamed_where_a_journal_would_be_over_the_path_limit(tmp_path):
    if len(str(tmp_path)) > 180:
        pytest.skip("the temporary folder is too deep to build the case")
    db = _db_at(tmp_path, LIMIT)
    assert len(str(db)) < LIMIT <= len(str(db) + "-journal")
    assert bundles.rename_rows(db, "old", "new") == 1
    connection = sqlite3.connect(str(db))
    try:
        assert connection.execute("SELECT datasource, value FROM channels").fetchall() == [("new", "a")]
    finally:
        connection.close()
    assert not os.path.exists(str(db) + "-journal")


def test_rows_are_renamed_and_other_names_dropped(tmp_path):
    db = tmp_path / "p.db"
    connection = sqlite3.connect(str(db))
    with connection:
        connection.execute("CREATE TABLE gates (datasource TEXT, marker TEXT)")
        connection.execute("CREATE TABLE notes (body TEXT)")
        connection.execute("INSERT INTO gates VALUES ('old', 'CD3'), ('stray', 'CD4')")
    connection.close()
    assert bundles.rename_rows(db, "old", "new") == 1
    connection = sqlite3.connect(str(db))
    try:
        assert connection.execute("SELECT datasource, marker FROM gates").fetchall() == [("new", "CD3")]
        # In-memory for that one connection: the file keeps its own journal mode.
        assert connection.execute("PRAGMA journal_mode").fetchone()[0].lower() == "delete"
    finally:
        connection.close()


def test_the_staging_folder_name_is_short():
    source = Path(bundles.__file__).read_text(encoding="utf-8")
    assert 'stage_dir = Path(root) / f".importing-{bundle_id[:12]}"' in source
