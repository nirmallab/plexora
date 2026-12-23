"""What the client-side router routes, refuses to route, and keeps alive.

appRouter.js exists so that walking away from a slide and back does not destroy
the OpenSeadragon viewer, its WebGL context, its decoded tiles and its viewport.
The rule it enforces is that the viewer is rebuilt when, and only when, the
PROJECT changes -- and every part of that rule is a decision made in JavaScript
against a click, which nothing on the Python side can see.

So the checks live in tests/js/app_router_probe.mjs, run against the shipped
file. This wrapper runs it and pins its lines, so that a future edit which
quietly drops a check does not read as a passing test.

The server half of the same feature -- that every page can be rendered as a
fragment, and that the fragment is the same page -- is tests/test_app_shell.py.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE = REPO_ROOT / "tests" / "js" / "app_router_probe.mjs"
VIEWER_CSS = REPO_ROOT / "plexora" / "client" / "src" / "css" / "viewer.css"

#: Every line the probe prints. Two of them carry the whole feature:
#: "fetches nothing at all" is what makes the return instantaneous, and "a link
#: to a different project" is what stops it being a lie.
CHECKS = (
    "a page link routes and never touches the viewer",
    "a script a tool loaded after the router started is not run again",
    "a fragment's scripts load side by side, and an inline one waits for those before it",
    "coming back to the viewer fetches nothing at all",
    "the viewer announces going and coming back",
    "a link to a different project is left to the browser",
    "a modified click is the browser's, not the router's",
    "a Tools row, a download and a new tab are all left alone",
    "a script the document already ran is not run again",
    "the page's controllers are mounted, and the last page's dropped",
    "a fragment that will not load becomes a real navigation",
    "a redirect to another project is handed to the browser",
    "a link to a project this page has never heard of is handed to the browser",
    "a page queued behind a hand-off is dropped",
    "a redirect elsewhere pushes where the content came from",
    "returning with ?tool= opens it, and only if it is shut",
    "a page's stylesheet is disabled on the way out, not removed",
    "back and forward route without pushing a new entry",
    "back to the page already on screen fetches nothing",
    "a burst of Back presses lands where the last one asked",
    "a document with no viewer stands down but still navigates",
)


@pytest.fixture(scope="module")
def probe():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    return subprocess.run(
        [node, str(PROBE)], capture_output=True, text=True, cwd=REPO_ROOT, timeout=60
    )


def test_the_router_probe_passes(probe):
    assert probe.returncode == 0, f"{probe.stdout}\n{probe.stderr}"


@pytest.mark.parametrize("line", CHECKS)
def test_each_check_ran(probe, line):
    assert line in probe.stdout


def test_no_check_was_quietly_dropped(probe):
    assert f"{len(CHECKS)} checks passed" in probe.stdout


def test_nothing_in_the_viewer_asserts_its_own_visibility():
    """How the router hides the viewer, and the one way to defeat it.

    `#container.plexora-view-hidden` sets `visibility: hidden` and every
    descendant INHERITS it -- that is the whole mechanism, chosen over
    `display: none` because OSD's autoResize would take the viewport down with
    it. Inheritance is also its one weakness: a descendant that declares
    `visibility: visible` for itself does not inherit, and goes on painting
    over whatever page the router has put in the viewer's place.

    That is not hypothetical. `.layer-card-body > *` and `.tool-card-body > *`
    carried one, to undo the shut state's `hidden` -- so an open tool card's
    plugin panel and an open layer card's controls stayed on screen over
    Samples, Settings and the figure library, in a sidebar whose own background
    had correctly gone. Collapsed cards were fine, which is why it read as "the
    plugin that is open stays in view".

    The fix is always the same: an open state does not need to say `visible`,
    because not saying anything IS visible, and only inheriting can be
    overridden from above. If a future rule genuinely needs to reveal something
    inside a subtree IT hid, scope the declaration to that subtree so it cannot
    match while the router's class is on.
    """
    css = re.sub(r"/\*.*?\*/", "", VIEWER_CSS.read_text(encoding="utf-8"), flags=re.S)

    assert not re.search(r"visibility:\s*visible", css), (
        "viewer.css declares `visibility: visible`, which survives the "
        "`visibility: hidden` appRouter.js puts on #container -- so whatever "
        "it applies to will paint over the page the user has navigated to"
    )
