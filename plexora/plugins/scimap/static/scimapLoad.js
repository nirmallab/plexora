// The notebook's loader: a 2 px bar under the top bar and the thinking orb in
// the middle, from the first paint until the notebook is drawn.
//
// The markup is static in the template (templates/scimap/workspace.html), so
// it shows before any script runs. This file drives it by the boot's real
// phases -- status and tools, the notebook's view, the setup's data, the first
// paint -- and the bar only ever moves forward: a phase reported late never
// pulls it back. Between phases it creeps toward the next mark, so a slow
// answer still reads as work going on, never as a stall at a round number.
window.ScimapLoad = (function () {
    "use strict";

    //: Where each phase leaves the bar (a share of its width).
    const MARKS = { start: 0.08, status: 0.3, view: 0.62, setup: 0.82, paint: 1 };
    const ORDER = ["start", "status", "view", "setup", "paint"];

    let node = null;     // the .sm-boot layer
    let fill = null;     // the bar's fill
    let label = null;    // the line under the orb
    let orb = null;      // PlexoraOrb's handle
    let at = 0;          // the bar's position, never lower than before
    let goal = 0;        // the mark the creep heads for
    let creeper = 0;
    let finished = false;

    function reduced() {
        return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    }

    function paint() {
        if (fill) fill.style.transform = "scaleX(" + at.toFixed(4) + ")";
    }

    function move(to) {
        if (to <= at) return;
        at = Math.min(1, to);
        paint();
    }

    // Toward the next phase's mark, ever slower, never reaching it.
    function creep() {
        clearInterval(creeper);
        if (reduced()) return;
        creeper = setInterval(() => {
            if (finished) { clearInterval(creeper); return; }
            const room = goal - at;
            if (room > 0.004) move(at + room * 0.06);
        }, 160);
    }

    /** Take the template's loader over (or draw one, for a page without it). */
    function start(root) {
        if (!root) return;
        finished = false;
        node = root.querySelector(".sm-boot");
        if (!node) {
            node = document.createElement("div");
            node.className = "sm-boot";
            node.innerHTML = '<div class="sm-load-bar"><span class="sm-load-fill"></span></div>' +
                '<div class="sm-load-middle"><canvas class="sm-load-orb"></canvas>' +
                '<span class="sm-load-text">Opening the notebook…</span></div>';
            root.append(node);
        }
        fill = node.querySelector(".sm-load-fill");
        label = node.querySelector(".sm-load-text");
        // The template's CSS already shows the first mark; carry on from it.
        at = MARKS.start;
        if (orb) { orb.destroy(); orb = null; }
        paint();
        const canvas = node.querySelector(".sm-load-orb");
        if (canvas && !orb && window.PlexoraOrb && typeof window.PlexoraOrb.mount === "function") {
            try {
                orb = window.PlexoraOrb.mount(canvas, { state: "searching", size: 32, display: 40, dark: false,
                    tint: getComputedStyle(root).getPropertyValue("--sm-primary").trim() || "#2b324b" });
            } catch (err) {
                canvas.setAttribute("data-orb", "static");
            }
        }
        goal = MARKS.status;
        creep();
    }

    /** A boot phase is over: "status", "view", "setup" or "paint". */
    function phase(name, text) {
        if (!node || finished) return;
        if (MARKS[name] !== undefined) move(MARKS[name]);
        const next = ORDER[ORDER.indexOf(name) + 1];
        goal = next ? MARKS[next] : 1;
        if (text && label) label.textContent = text;
        if (name === "paint") done();
        else creep();
    }

    /** Keep the loader on the page across a redraw of the root. */
    function keep(root) {
        if (node && !finished && root && node.parentNode !== root) root.append(node);
    }

    /** The bar sits under the top bar once there is one. */
    function under(header) {
        if (!node) return;
        node.style.setProperty("--sm-load-top", header ? header.offsetHeight + "px" : "0px");
        node.classList.toggle("has-header", Boolean(header));
    }

    function done() {
        if (!node || finished) return;
        finished = true;
        clearInterval(creeper);
        move(1);
        const leaving = node;
        leaving.classList.add("is-done");
        setTimeout(() => {
            leaving.remove();
            if (orb) { orb.destroy(); orb = null; }
        }, reduced() ? 0 : 320);
        node = null;
    }

    /** The boot ended on a page of its own (an error, the licence): no notebook to wait for. */
    function stop() {
        done();
    }

    return { start, phase, keep, under, done, stop, active: () => Boolean(node && !finished) };
})();
