"""The Check quality flow of 2026-12-18: the step names its checks on one line before and during the run
(ScimapQc.checkLine), lists what it found after it (ScimapQc.checkRows), and the card's way into the review counts the checks that found something."""

from __future__ import annotations

from plexora.plugins.scimap.tests.test_names_accept_qc_ignore import _DOM, STATIC, _node

_ROWS = _DOM + r"""
load(process.argv[1]); load(process.argv[2]);
const Q = window.ScimapQc;
const line = (p) => ({ text: text(p), parts: p.querySelectorAll("span").filter((x) => /is-/.test(x.className)).map((x) => ({ cls: x.className,
    current: x.getAttribute("aria-current"), tip: x.getAttribute("data-tooltip") })) });
const rows = (list) => list.querySelectorAll("li.sm-qr-card-check").map((li) => ({
    cls: li.className, text: text(li), current: li.getAttribute("aria-current"),
    spin: Boolean(li.querySelector("span.sm-spin")), ring: Boolean(li.querySelector("span.sm-qr-card-check-ring")),
    dot: Boolean(li.querySelector("span.sm-qr-card-check-dot")) }));
const running = Q.checkLine([
    { title: "Image QC", state: "done" }, { title: "Cell size", state: "current" }, { title: "Position", state: "waiting" }]);
const planned = Q.checkLine([{ title: "Nuclear stain", text: "Cells with the faintest nuclear stain", state: "planned" },
    { title: "Cell size", state: "planned" }]);
const ctx = { ws: { id: "ws" }, local: () => ({}) };
const card = (status) => {
    const cell = { id: "q", tool: "quality", state: "done", run: { run_id: "rq" }, review_status: status };
    const c = Q.card(cell, ctx, { flagged: 4119, n_cells: 35000 }, () => null);
    return { rows: rows(c), quiet: c.querySelectorAll("p.sm-qr-card-line").map(text), go: text(c.querySelector("button.sm-qr-card-go")) };
};
process.stdout.write(JSON.stringify({
    running: line(running), planned: line(planned),
    open: card({ state: "open", reviewed: 0, checks: [
        { key: "image_qc", title: "Image QC", findings: 2, flagged: 1200 },
        { key: "size", title: "Cell size", findings: 2, flagged: 0 },
        { key: "position", title: "Position", findings: 3, flagged: 2919 }] }),
    older: card({ state: "open", reviewed: 0 }),
}));
"""


def test_the_steps_checks_are_one_line_and_only_what_it_found_is_listed():
    got = _node(_ROWS, str(STATIC / "scimapApi.js"), str(STATIC / "scimapQc.js"))
    assert got["running"]["text"].endswith("Cell size, Position")
    done, current, waiting = got["running"]["parts"]
    assert "is-done" in done["cls"] and done["current"] is None
    assert "is-current" in current["cls"] and current["current"] == "step"
    assert "is-waiting" in waiting["cls"]
    assert got["planned"]["text"] == "Nuclear stain, Cell size"
    assert got["planned"]["parts"][0]["tip"] == "Cells with the faintest nuclear stain"
    image, position = got["open"]["rows"]
    assert image["dot"] and image["text"] == "Image QC1,200 cells · 3.4%"
    assert position["dot"]
    assert got["open"]["quiet"] == ["Nothing found: Cell size"]
    # The way in counts the checks that found something; a status from before the checks were kept reads as before.
    assert got["open"]["go"] == "Review 2 results"
    assert got["older"]["rows"] == [] and got["older"]["go"] == "Review findings"
