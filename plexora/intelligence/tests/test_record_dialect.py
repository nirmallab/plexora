"""All of the investigation's SQL is in one module, in the subset a server
database also takes, so a PostgreSQL store could replace it without
touching the science."""

from __future__ import annotations

import re
from pathlib import Path

import plexora.intelligence.record as inquiry

PACKAGE = Path(inquiry.__file__).parent
SQL = re.compile(r"\b(SELECT|INSERT INTO|UPDATE \w+ SET|DELETE FROM|CREATE TABLE)\b")


def sources():
    return {path.name: path.read_text(encoding="utf-8") for path in PACKAGE.glob("*.py")}


def test_only_the_store_imports_sqlite_or_writes_sql():
    for name, text in sources().items():
        if name == "store.py":
            continue
        assert "sqlite3" not in text, name
        assert not SQL.search(text), name


def test_the_store_keeps_to_a_portable_subset():
    text = sources()["store.py"]
    assert "INSERT OR REPLACE" not in text and "AUTOINCREMENT" not in text
    assert not re.search(r"\bjson_\w+\(", text)
    assert "rowid" not in text.lower()
    assert text.count('execute("BEGIN IMMEDIATE")') == 3        # transact, replay, importLog
    assert all("PRAGMA" not in line or "def " not in line for line in text.splitlines())
