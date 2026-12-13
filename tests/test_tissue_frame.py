"""The first view on the tissue, not the glass (services/tissueFrame.js).

    node tests/js/tissue_frame_probe.mjs

The probe runs the real script on synthetic overviews and a stand-in viewer.
Each mutation below breaks one thing it holds, and the probe has to notice: a
probe that passes whatever the code does is no test.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCE = REPO_ROOT / "plexora" / "client" / "src" / "js" / "services" / "tissueFrame.js"
PROBE = REPO_ROOT / "tests" / "js" / "tissue_frame_probe.mjs"
BASE = REPO_ROOT / "plexora" / "client" / "templates" / "base.html"
VIEWER = REPO_ROOT / "plexora" / "client" / "src" / "js" / "views" / "imageViewer.js"


def _run(*extra):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    proc = subprocess.run([node, str(PROBE), *map(str, extra)], capture_output=True,
                          text=True, cwd=REPO_ROOT, timeout=120)
    try:
        return proc.returncode, json.loads(proc.stderr)
    except json.JSONDecodeError:  # pragma: no cover - only on a broken probe
        return proc.returncode, {"checked": 0, "failures": [proc.stderr or proc.stdout]}


def test_the_probe_passes_and_checks_something():
    returncode, result = _run()
    assert returncode == 0, result["failures"]
    assert result["checked"] >= 40


@pytest.mark.parametrize("old, new", [
    # Dust beside a core stretches the box over glass.
    ("const keep = found.filter((piece) => piece.area >= Math.max(MIN_PIECE_PIXELS, largest * MIN_PIECE_OF_LARGEST));",
     "const keep = found;"),
    # Only the first channel read: tissue stained in another is missed.
    ("        for (const plane of planes) {\n            const same",
     "        for (const plane of planes.slice(0, 1)) {\n            const same"),
    # Glass noise cut at Otsu's threshold is a box of nothing.
    ("if (contrast < MIN_CONTRAST) return null;", ""),
    # Tissue everywhere framed as if it were somewhere.
    ("if (area > MAX_COVER * width * height) return null;", ""),
    # A view someone moved, pulled back.
    ("if (worthGlide(current, target) && sameView(home, current)) {", "if (worthGlide(current, target)) {"),
    # A mask's tiles read as a channel.
    ("if (!source || source.tileFormat === 32 || !Number.isInteger(source.srcIdx)) return null;",
     "if (!source || !Number.isInteger(source.srcIdx)) return null;"),
    # THE FIRST PICTURE FIRST: overviews asked before the first tiles are in.
    ("if (!(await settled(item)) || left() <= 0) return null;", ""),
    # ...or asked anyway when the picture is slow to settle.
    ("if (!(await settled(item)) || left() <= 0) return null;", "await settled(item);"),
    # A late overview still moving the view.
    ("if (late || left() <= 0) return null;", ""),
    # A late request left running.
    ("                    abort?.abort();\n", ""),
    # Every channel on screen asked for, not two.
    ("names.slice(0, MAX_CHANNELS)", "names"),
    # A glide that refetches a view's tiles to show the same picture.
    ("if (worthGlide(current, target) && sameView(home, current)) {", "if (sameView(home, current)) {"),
    # Overviews asked at the tiles' own priority.
    ('{ priority: "low", ...(signal ? { signal } : {}) }', "{ ...(signal ? { signal } : {}) }"),
    # Brightfield's colour overview read as a stain.
    ('if (["brightfield", "rgb", "blank"].includes(imageKind)) return Promise.resolve(null);', ""),
])
def test_the_probe_catches(tmp_path, old, new):
    text = SOURCE.read_text(encoding="utf-8")
    assert old in text, f"the code this test mutates has moved or been renamed: {old!r}"
    mutated = tmp_path / SOURCE.name
    mutated.write_text(text.replace(old, new, 1), encoding="utf-8")
    returncode, result = _run("--source", mutated)
    assert returncode != 0 and result["failures"]


def test_the_viewer_page_loads_it_and_the_viewer_attaches_it():
    page = BASE.read_text(encoding="utf-8")
    assert "js/services/tissueFrame.js?v=" in page
    assert page.index("services/tissueFrame.js") < page.index("views/imageViewer.js")
    assert "PlexoraTissueFrame?.attach(this.viewer" in VIEWER.read_text(encoding="utf-8")
