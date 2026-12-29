// Where to click next, shown by a shimmer through its words.
//
// One thing at a time: the setting a step still needs, then its Run, then the
// step after it; in a sheet, the sheet's own way on (add the read ROIs, Save,
// Use for analysis). Nothing moves or grows: a light runs through the
// words of the button, twice.
//
//   - Only in a pause: the shimmer waits until the person has done nothing for a
//     moment, and goes the instant they do.
//   - At most twice for one thing, so what is left on purpose is left alone.
//   - A kind of button pressed often enough is known: from then on it is shown
//     once, after a longer pause.
//   - Never while a step runs, a menu or dialog is open, or something is being
//     typed; never on what is off the screen, covered or switched off.
//   - With reduced motion, a still underline.
//
// `find` lists the places in order. A new way on is a line in it.
window.ScimapCue = (function () {
    "use strict";

    const TICK = 600;
    /** The pause (ms) before the shimmer, and before it shows once more. */
    const PAUSE = 1500, AGAIN = 14000;
    /** For one who has pressed this kind of button `KNOWN` times. */
    const KNOWN = 8, PAUSE_KNOWN = 7000;
    const TIMES = 2;
    const STORE = "scimap.cue.known";
    // Open over the page: the person is in the middle of something.
    const BUSY = ".sm-menu, .sm-vpick, .sm-ui-pop:not(.sm-rg-namer), .sb-confirm, .modal.show, [role=menu], [role=listbox].is-open";

    // -- the rules, pure (tests drive them with plain data) -----------------------------

    /** Whether the shimmer shows now. `s`: `{now, moved, shown, last, known, wait}` -- the time, when the person last did
     *  something, how often this was shown and when, how often its kind was pressed, its own pause. */
    function due(s) {
        const known = (s.known || 0) >= KNOWN;
        if ((s.shown || 0) >= (known ? 1 : TIMES)) return false;
        if (s.now - s.moved < Math.max(s.wait || PAUSE, known ? PAUSE_KNOWN : 0)) return false;
        return !s.shown || s.now - s.last >= AGAIN;
    }

    /** The places to go next, first to last: `[{kind, el, wait, area}]`, `area` where a press
     *  is the answer. `at` says what is open: a dialog, a sheet, the notebook. */
    function find(at) {
        const out = [];
        const add = (kind, el, wait, area) => { if (el) out.push({ kind, el, wait: wait || PAUSE, area: area || el }); };
        const q = (root, sel) => (root ? root.querySelector(sel) : null);
        // A setting: the control pressed, not its whole row.
        const control = (row) => q(row, "button:not(:disabled), select, input") || row;
        if (at.dialog) return out;
        // The cell types' own Run, in the note over its button.
        const run = q(at.over, "#ctb-goRun:not(:disabled)");
        if (run) { add("types-run", run); return out; }
        if (at.sheet) {
            const s = at.sheet;
            // -- ROIs --
            // An outline just drawn: its Add. Overlaps: what to fix, before anything can be saved.
            add("roi-name", q(at.over, ".sm-rg-namer .sm-btn-primary:not(:disabled)"));
            if (q(at.over, ".sm-rg-namer")) return out;
            add("roi-fix", q(s, ".sm-rg-state.is-bad:not([hidden]):not(:disabled)"));
            // From a file: its image, then Add; with no file read, where to drop one.
            add("roi-image", control(q(s, ".sm-rg-file [data-cue=image]")));
            add("roi-add", q(s, ".sm-rg-foot .sm-btn-primary:not(:disabled)"));
            add("roi-drop", q(s, ".sm-rg-files.is-empty .sm-rg-drop"));
            // Drawn or added and not saved: a longer pause, more may be on its way.
            add("roi-save", q(s, ".sm-rg-save:not(.is-waiting):not(:disabled)"), 4000);
            // Not while a drawing tool is in hand: the map is next.
            if (!q(s, ".sm-rg-stage[data-tool]:not([data-tool=select])")) add("roi-draw", q(s, ".sm-rg-empty .sm-btn-primary"));
            // -- Subsets: its first condition, the condition set, then using it, then back to the steps --
            const panel = q(s, ".sbb:not([hidden])");
            if (panel) {
                add("subset-choose", q(panel, ".sb-adds [data-cue=first]"));
                // Choosing from a list: its heading, any row of it is the answer.
                const list = q(panel, ".sbb-kinds, .sbb-list");
                if (list) add("subset-pick", q(panel, ".sbb-steprow strong"), 2500, list);
                // Its value still to set: the line that says how.
                if (q(panel, ".sbb-foot .sbb-btn.is-primary:disabled")) add("subset-value", q(panel, "[data-cue=value]") || q(panel, ".sbb-steprow strong"), 2500, q(panel, ".sbb-value"));
                if (!out.length) add("subset-condition", q(panel, ".sbb-foot .sbb-btn.is-primary:not(:disabled)"), 2500);
                return out;
            }
            add("subset-first", q(s, ".sb-add-first"));
            add("subset-use", q(s, ".sb-use.is-primary:not(:disabled)"), 2500);
            if (q(s, ".sb-use.is-inuse")) add("subset-done", q(s, ".sb-done"), 4000);
            // -- Cell types: how to start, a rule written, what is wrong, then Done once something was changed --
            const start = q(s, "#ctb-chooser:not([hidden])");
            if (start) {
                add("types-start", q(start, "#ctb-chCust"));
                return out;
            }
            add("types-enter", q(s, "#ctb-cGo:not(.idle):not(:disabled)"));
            // What the composer asks for: the first cell type, a name, its markers.
            add("types-write", q(s, "#ctb-composer [data-cue=ask]"), 2500, q(s, "#ctb-composer"));
            add("types-fix", q(s, "#ctb-pp"), 2500);
            if (q(s, "#ctb-bUndo:not(:disabled)")) add("types-done", q(s, "#ctb-bClose"), 6000);
            // -- Quality review: on to the decisions, applied, done --
            add("quality-apply", q(s, ".sm-qr-foot-apply:not(:disabled)"), 5000);
            return out;
        }
        if (at.setup) {
            add("setup-run", q(at.root, '[data-guide="setup.run"]:not(:disabled)'));
            add("setup-next", q(at.root, '[data-guide="setup.next"]:not(:disabled)'), 3000);
            add("setup-drop", q(at.root, '[data-guide="setup.drop"]'));
            return out;
        }
        // The notebook: the step chosen, else the first not run yet.
        const steps = at.steps || [];
        const order = steps.filter((s) => s.id === at.selected).concat(steps.filter((s) => s.id !== at.selected));
        // (A failed one is not: its Run would fail again.)
        order.filter((s) => !s.done && !s.failed).forEach((s) => {
            const row = q(s.node, "[data-needs]");
            if (row && row.dataset.needs) add("field", control(q(s.node, '[data-guide="field:' + row.dataset.needs + '"]')));
            add("run", q(s.node, ".sm-btn-primary[data-run]:not(:disabled)"));
            add("open", q(s.node, ".sm-btn-primary[data-opens]:not(:disabled)"));
        });
        const last = steps[steps.length - 1];
        // After a result: time to read it first.
        if (last && last.done) {
            add("next", q(last.after, ".sm-wf-stepfoot.is-next .sm-btn-primary:not(:disabled)"), 4000);
            add("next", q(last.after, ".sm-next-step"), 4000);
        }
        if (!steps.length) add("start", q(at.root, ".sm-suggest button:not(:disabled)"), 2500);
        return out;
    }

    // -- the page ---------------------------------------------------------------------------

    function readKnown() {
        try { return JSON.parse(window.localStorage.getItem(STORE) || "{}") || {}; } catch (_) { return {}; }
    }

    /** On screen, not covered; a button already under the pointer is found. */
    function reachable(el) {
        if (!el.isConnected) return false;
        const r = el.getBoundingClientRect();
        if (r.width < 4 || r.height < 4) return false;
        const x = r.left + r.width / 2, y = r.top + r.height / 2;
        if (x < 0 || y < 0 || x > window.innerWidth || y > window.innerHeight) return false;
        const top = document.elementFromPoint(x, y);
        return Boolean(top && (el === top || el.contains(top))) && !el.matches("button:hover");
    }

    function typing() {
        const a = document.activeElement;
        // A cell type's rule is entered by the button beside it: that one is shown.
        return Boolean(a && a.matches && a.matches("textarea, [contenteditable=true]") && a.id !== "ctb-cIn" && (a.value || a.textContent || "").trim());
    }

    /** Whether a computed colour is light (white words on a primary button). */
    function isLight(color) {
        const v = (String(color).match(/[\d.]+/g) || []).map(Number);
        return v.length >= 3 && 0.299 * v[0] + 0.587 * v[1] + 0.114 * v[2] > 150;
    }

    /** The words of a place: its own title when it has more than one line, else all of it; null for an icon. */
    function words(el) {
        const label = el.querySelector("strong") || el;
        return label.textContent.trim().length > 1 ? label : null;
    }

    /** The shimmer: a light runs through the words, rests, and runs once more. The button itself stays as it is.
     *  An icon with no words takes the light's colour and gives it back, at the same pace. With reduced motion the
     *  words are simply underlined for a moment. Returns a way to take it off. */
    function shimmer(el) {
        if (!el.animate) return () => {};
        const label = words(el), node = label || el;
        const own = window.getComputedStyle(node).color, light = isLight(own) ? "rgb(148, 163, 184)" : "rgb(203, 213, 225)";   // silver
        const play = (frames, options) => { const made = node.animate(frames, options); return () => made.cancel(); };
        if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
            const still = label ? { textDecoration: "underline", textUnderlineOffset: "3px" } : { color: light };
            return play([still, still], { duration: 2600 });
        }
        const clips = window.CSS && window.CSS.supports && window.CSS.supports("background-clip", "text");
        if (!label || !clips) {
            return play([{ color: own }, { color: light, offset: 0.35 }, { color: own, offset: 0.7 }, { color: own }],
                { duration: 2200, iterations: 2, easing: "ease-in-out" });
        }
        // Painted through the letters: the words' own colour, with the light in it. The second layer keeps the
        // button's ground (a ground colour is cut to the last layer's shape).
        const band = "linear-gradient(100deg, " + own + " 42%, " + light + " 50%, " + own + " 58%)";
        const at = (x) => ({ backgroundImage: band + ", none", backgroundClip: "text, border-box",
            backgroundSize: "300% 100%, auto", backgroundRepeat: "no-repeat", backgroundPosition: x + " 0, 0 0" });
        const made = node.animate([Object.assign(at("100%"), { easing: "ease-in-out" }), Object.assign(at("0%"), { offset: 0.8 }), at("0%")],
            { duration: 2200, iterations: 2 });
        // The letters let the light through only while it runs (no browser animates this one).
        const fill = "-webkit-text-fill-color";
        node.style.setProperty(fill, "transparent");
        const end = () => node.style.removeProperty(fill);
        made.onfinish = end;
        return () => { end(); made.cancel(); };
    }

    class Cue {
        constructor(ws) {
            this.ws = ws;
            this.moved = Date.now();
            this.at = [0, 0];
            this.shows = new Map();
            this.off = null;
            this.known = readKnown();
            this.onAct = (e) => {
                // A page moving under a still pointer is no act of the person's.
                if (e.type === "pointermove") {
                    if (Math.abs(e.clientX - this.at[0]) + Math.abs(e.clientY - this.at[1]) < 4) return;
                    this.at = [e.clientX, e.clientY];
                    this.moved = Date.now();
                    return;
                }
                this.moved = Date.now();
                this.stop();
                if (e.type === "click") this.learn(e.target);
            };
            this.events = ["pointermove", "pointerdown", "click", "keydown", "wheel"];
            this.events.forEach((t) => document.addEventListener(t, this.onAct, { capture: true, passive: true }));
            this.timer = setInterval(() => this.look(), TICK);
        }

        state() {
            const ws = this.ws, root = ws.root;
            const sheet = window.ScimapSheet && window.ScimapSheet.current;
            const nb = ws.view && ws.view.notebook;
            return {
                root, over: document, dialog: Boolean(document.querySelector(".sm-dialog")), sheet: sheet && !sheet.closing ? sheet.el : null,
                setup: Boolean(ws.setupOpen), selected: ws.selectedId,
                steps: ((nb && nb.cells) || []).map((c) => {
                    const node = ws.cellNodes && ws.cellNodes.get(c.id);
                    return node ? { id: c.id, done: c.state === "done", failed: c.state === "failed", node, after: node.smAfter || node } : null;
                }).filter(Boolean),
            };
        }

        /** The first place that can be reached, or null. */
        target() {
            const ws = this.ws;
            if (!ws.root || !ws.root.isConnected || document.hidden || typing()) return null;
            if ([...document.querySelectorAll(BUSY)].some((n) => n.getClientRects().length)) return null;
            // A guided analysis points at things itself (core services/guide.js).
            if (window.PlexoraGuide && window.PlexoraGuide.snapshot && window.PlexoraGuide.snapshot()) return null;
            if ((ws.busy && ws.busy()) || (ws.assistant && ws.assistant.running)) return null;
            return find(this.state()).find((t) => reachable(t.el)) || null;
        }

        look() {
            const now = Date.now();
            if (now - this.moved < PAUSE || this.off) return;
            const t = this.target();
            if (!t) return;
            // By what it is, not by its node: a page drawn again makes its buttons anew.
            const step = t.el.closest("[data-cell]");
            const key = [t.kind, step ? step.dataset.cell : "", t.el.textContent.trim().slice(0, 60)].join("|");
            const seen = this.shows.get(key) || { shown: 0, last: 0 };
            if (!due({ now, moved: this.moved, shown: seen.shown, last: seen.last, known: this.known[t.kind], wait: t.wait })) return;
            this.shows.set(key, { shown: seen.shown + 1, last: now });
            this.off = shimmer(t.el);
            this.offTimer = setTimeout(() => this.stop(), 4600);
        }

        stop() {
            clearTimeout(this.offTimer);
            if (this.off) this.off();
            this.off = null;
        }

        /** A press on what the shimmer would show counts towards knowing it. */
        learn(target) {
            if (!target || !target.closest) return;
            const hit = find(this.state()).find((t) => t.area.contains(target));
            if (!hit || (this.known[hit.kind] || 0) >= KNOWN) return;
            this.known[hit.kind] = (this.known[hit.kind] || 0) + 1;
            try { window.localStorage.setItem(STORE, JSON.stringify(this.known)); } catch (_) { /* private mode */ }
        }

        destroy() {
            this.stop();
            clearInterval(this.timer);
            this.events.forEach((t) => document.removeEventListener(t, this.onAct, { capture: true }));
        }
    }

    return { Cue, find, due, isLight, PAUSE, AGAIN, KNOWN, PAUSE_KNOWN, TIMES };
})();
