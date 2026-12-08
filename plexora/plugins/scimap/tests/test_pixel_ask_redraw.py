"""Setting a pixel size from a spatial step's note removes the note at once: the step's redraw signature
reads the note, so the view that comes back from the save redraws the step (owner report, 2026-12-07)."""
import re
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1] / "static" / "scimapWorkspace.js"


def test_the_cell_signature_reads_the_pixel_note():
    source = WORKSPACE.read_text(encoding="utf-8")
    body = re.search(r"signature\(cell\) \{(.*?)\n        \}", source, re.S).group(1)
    assert "cell.pixel_ask" in body
    assert "cell.unplaced" in body
