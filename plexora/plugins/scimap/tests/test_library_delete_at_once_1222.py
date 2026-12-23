"""A notebook's card leaves the Single-cell analysis tab the moment its delete is confirmed (owner, 2026-12-22).

Deleted with its data (piece projects, the working file, imported tables), a notebook takes the server a while;
the dialog had closed and the card stood until the page was reloaded. `confirmDelete` now calls `onStart` with
every notebook it deletes as the request goes, and calls what that returns when the delete fails, so the
library drops the cards at once and puts them back on a failure. Checked live with a 5 s and a failing DELETE.
"""

from __future__ import annotations

import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "static" / "scimapLibrary.js").read_text(encoding="utf-8")


def test_both_delete_buttons_pass_the_start_hook():
    assert "confirmDelete(ws, chosen, gone, going)" in SRC         # the selection bar's Delete
    assert "confirmDelete(ws, nb, gone, going)" in SRC             # a card's trash button


def test_the_hook_runs_before_the_request_and_its_undo_on_failure():
    assert "async function confirmDelete(ws, which, onDone, onStart)" in SRC
    # Both dialogs (core's on the Samples page, the notebook's own): started before API.remove, undone in catch.
    paths = re.findall(r"const back = started\(\);\s*try \{(.*?)\} catch \(err\) \{\s*(?:done\(\);\s*)?if \(back\) back\(\);",
                       SRC, re.S)
    assert len(paths) == 2 and all("API.remove(" in p for p in paths)
    assert "onStart([...many.map((x) => x.id), ...also])" in SRC   # the other notebooks deleted with it too


def test_going_drops_the_cards_and_its_undo_puts_back_only_what_is_missing():
    body = SRC[SRC.index("const going = (ids) =>"):]
    body = body[:body.index("};\n", body.index("return () =>")) + 2]
    assert "all = all.filter((x) => !leaving.has(x.id));" in body and "paint();" in body
    assert "held.filter((x) => !here.has(x.id))" in body
