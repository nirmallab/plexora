"""The SCIMAP notebook's Cell types builder opens with its tree every time (owner, 2026-12-22, desktop
0.0.74: the second open of a cell type was an empty grey sheet until View data had been opened and
closed).

Closing a notebook sheet goes Back over the history entry it pushed (scimapSheet.js). The router's
popstate listener was registered first, so it answered that Back as a navigation: it fetched the notebook
page again and remounted it, under the sheet that was still fading out. The fade (fill: forwards) on the
builder's body -- one node, moved into each sheet -- then outlived the sheet out of the document, where
getAnimations() no longer finds it, and the next sheet showed that body at opacity 0.

Driven in Chrome through the real router, with the notebook reached as a page fragment and every fetch
slowed a little (tests/browser/scimap_sheet_reopen.mjs): appRouter.js leaves a Back to the page already
on screen alone, and the sheet cancels its own fades by reference, so a remount that does race a closing
sheet (the page's own redraw) cannot blank the next one either.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "tests" / "browser" / "scimap_sheet_reopen.mjs"
D3 = ROOT / "plexora" / "client" / "node_modules" / "d3" / "dist" / "d3.min.js"


def _playwright_core():
    """Where tests/browser/lib.mjs will find playwright-core, or None."""
    named = os.environ.get("PLEXORA_PLAYWRIGHT_CORE")
    if named:
        return Path(named)
    modules = os.environ.get("PLEXORA_PLAYWRIGHT_MODULES")
    base = Path(modules) if modules else ROOT / "tools" / "poc_browser_node" / "node_modules"
    return base / "playwright-core"


pytestmark = pytest.mark.skipif(
    not shutil.which("node") or not (_playwright_core() / "index.mjs").is_file() or not D3.is_file(),
    reason="needs node, playwright-core (tools/poc_browser_node, or PLEXORA_PLAYWRIGHT_CORE) and the client's d3")


@pytest.fixture(scope="module")
def driven():
    done = subprocess.run(["node", str(DRIVER)], capture_output=True, text=True, encoding="utf-8",
                          timeout=300, cwd=ROOT)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def _drawn(probe):
    """The builder is on screen with its tree: one sheet, its body shown, cell types seen in the canvas."""
    assert probe["sheets"] == 1 and probe["scrims"] == 1, probe
    assert probe["mainInSheet"] and probe["mainOpacity"] == "1", probe
    assert probe["canvas"][0] > 0 and probe["canvas"][1] > 0, probe
    assert probe["nodes"] > 0 and probe["seen"] == probe["nodes"], probe


def test_every_open_after_done_draws_the_tree(driven):
    assert len(driven["opens"]) == 3
    for probe in driven["opens"]:
        _drawn(probe)


def test_done_closes_the_sheet_without_loading_the_notebook_again(driven):
    for probe in driven["closes"]:
        assert probe["sheets"] == 0 and probe["scrims"] == 0, probe
        assert probe["url"] == "/nb"
    # One fetch of the notebook page and one mount, however many times the builder was closed.
    assert [p["fragments"] for p in driven["closes"]] == [1, 1, 1]
    assert [p["mounts"] for p in driven["closes"]] == [1, 1, 1]


def test_back_closes_the_builder_and_leaves_the_notebook_alone(driven):
    closed = driven["backCloses"]
    assert closed["sheets"] == 0 and closed["remounted"] == 0 and closed["url"] == "/nb", closed
    _drawn(driven["afterBack"])


def test_back_and_forward_between_pages_still_route(driven):
    moves = driven["backForward"]
    assert moves["back"] == {"url": "/nb", "fragments": 1}
    assert moves["forwardUrl"] == "/other" and moves["otherFetches"] == 2


def test_a_remount_racing_the_close_does_not_blank_the_next_open(driven):
    _drawn(driven["raced"])


def test_nothing_threw(driven):
    assert driven["errors"] == []
