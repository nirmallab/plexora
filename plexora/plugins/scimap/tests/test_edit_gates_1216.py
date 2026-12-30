"""Cell types' Edit gates (owner, 2026-12-16): gate in the viewer or on the data, on the image the step's map
shows and the first marker overlaid there; Done comes back and recomputes the step as its next version, saying so
while it runs."""
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"


def _js(name):
    return (STATIC / name).read_text(encoding="utf-8")


def test_cell_types_footer_offers_both_ways_to_edit_gates():
    cells = _js("scimapCells.js")
    # On the map's bar, right after Tissue map | Image overlay (owner, 2026-12-16), not in the footer.
    views = _js("scimapViews.js")
    assert 'beside: s.cell.tool === "celltypes" && (pair || overlayToo)' in views
    embed = _js("scimapEmbed.js")
    assert "setBeside(nodes)" in embed and "embed.setBeside(options.beside)" in embed
    assert "editGatesButton(cell, ctx)] }" not in cells
    menu = cells[cells.index("function editGatesButton("):cells.index("async function gateInViewer(")]
    assert '"Gate in the viewer"' in menu and '"Gate on the data"' in menu
    # The marker is the first overlaid channel that is not a stain, from the server's list.
    looking = cells[cells.index("async function lookingAt("):cells.index("function editGatesButton(")]
    assert "stainsOf(ctx)" in looking and "window.ScimapEmbed.find(cell.id + \":\")" in looking
    assert "openGate(cell, ctx, at.marker, { image: at.image, back: cell.id })" in menu


def test_the_viewer_opens_on_the_image_and_marker_and_done_recomputes():
    work = _js("scimapWorkspace.js")
    assert 'marker: o.marker ? this.nameInViewer(o.marker, o.project) : null, marker_project: o.marker ? o.project || null : null' in work
    assert "this.afterRegate();" in work and "Cells().recompute(note.cell, this.ctx())" in work
    back = _js("scimapViewerReturn.js")
    assert 'if (gating.marker && gating.marker_project === here) openMarker(gating);' in back
    assert 'run("set_active_marker", { marker: gating.marker })' in back
    assert "window.sessionStorage.setItem(REGATE_KEY" in back
    # One key, both sides.
    assert 'const REGATE_KEY = "plexora:scimap-regate";' in work and 'const REGATE_KEY = "plexora:scimap-regate";' in back


def test_gate_on_the_data_done_folds_the_step_and_recomputes():
    gate = _js("scimapGate.js")
    done = gate[gate.index("    async function done(view) {"):gate.index("    async function finishBack(")]
    assert "await applyGates(view)" in done and "g.regateAfter = back" in done and "finishBack(view, back)" in done
    # A refusal (a conflict, GMM failing) stays on the step.
    assert "started === null) return" in done
    assert "if (g.regateAfter) {" in gate


def test_a_recompute_says_what_it_does_and_its_version():
    cells = _js("scimapCells.js")
    re = cells[cells.index("async function recompute("):cells.index("function regating(")]
    assert 'cell.state !== "outdated"' in re and "No gate changed" in re
    assert "version: (cell.versions || 0) + 1" in re and "ctx.run(cell.id)" in re
    line = cells[cells.index("function regateLine("):]
    assert "Applying your gates and recomputing the cell types as v" in line
