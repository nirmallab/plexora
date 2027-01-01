// What stands out in the notebook, and the page folding out of the way while the assistant works.
//
// The page has three parts of equal weight: the tools, the steps and the plot sidebar. What is not in use recedes
// (Settings > General, "Notebook focus"; the server draws the page with the choice, routes.py `focus`):
//   - spotlight (the default): the step in view stands out; the other steps and both sidebars recede. The step is
//     the one the plot sidebar follows (scimapFollow.js), and while the assistant works and the page goes along
//     with it, the step it is on. At the top of the notebook no step is in view, and none recedes.
//   - quiet: both sidebars recede, every step is clear.
//   - follow: the part under the pointer, or with the keyboard in it, stands out.
//   - fold: both sidebars start as thin strips.
//   - even: nothing recedes.
// Receding is a change of colours, never of opacity (scimapFocus.css): words stay readable and a plot keeps its own
// colours, which are data.
//
// When the assistant is used, in any mode, both sidebars fold out of its way: a message in the middle of the page says
// it started, the sidebars ease shut, and a tip says how to open them and leaves by itself. They never open again on
// their own (owner, 2026-12-31): the person opens them. One opened while it works stays open until the next message.
window.ScimapFocus = (function () {
    "use strict";
    const { h, icon, button } = window.ScimapDom;

    const MODES = ["spotlight", "quiet", "follow", "fold", "even"];
    //: The pointer rests this long on a part before that part stands out, so crossing one changes nothing.
    const REST = 220;
    //: The start, in ms from it: the sidebars begin to fold, the message leaves, the tip comes and goes.
    const FOLD_AT = 900;
    const LEAVE_AT = 2500;
    const TIP_AT = 3000;
    const TIP_OFF = TIP_AT + 10000;
    //: How long a sidebar takes to fold or come back, and the strip it folds to.
    const EASE_MS = 1000;
    const STRIP = 52;
    //: The work has ended once nothing has run for this long: a message queued behind it, and a run's next move,
    //: follow within it.
    const OVER = 900;
    //: Under this width the plot sidebar is a sheet over the steps (scimapWorkspace.js layoutInspector).
    const WIDE = 1180;
    const TIP_SEEN = "plexora:scimap-fold-tip";

    const WORDS = {
        auto: ["Auto-investigation started", "BioCognia Intelligence is working on your question. Stop it anytime.", "Auto-investigating"],
        cowork: ["Investigating together", "BioCognia Intelligence will ask you when a choice matters.", "Investigating together"],
        manual: ["Investigation started", "BioCognia Intelligence will ask you before every step.", "Investigating"],
        plan: ["Planning started", "BioCognia Intelligence is writing a plan. Nothing runs until you agree.", "Planning"],
    };

    /** The preferences the page was drawn with, repaired. */
    function read(text) {
        let given = {};
        try { given = JSON.parse(text || "{}") || {}; } catch (err) { /* the defaults */ }
        return { focus: MODES.includes(given.focus) ? given.focus : "spotlight",
            ai_fold: given.ai_fold !== false, ai_message: given.ai_message !== false };
    }

    /** The parts that recede: `{side, inspector, steps}`. `at` is the part in use, `spot` whether a step stands out. */
    function quiet(focus, at, spot) {
        if (focus === "spotlight") return { side: true, inspector: true, steps: Boolean(spot) };
        if (focus === "quiet") return { side: true, inspector: true, steps: false };
        if (focus === "follow") return { side: at !== "side", inspector: at !== "inspector", steps: at !== "steps" };
        return { side: false, inspector: false, steps: false };
    }

    const still = () => Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

    class Focus {
        constructor(ws) {
            this.ws = ws;
            this.prefs = read(ws.root.dataset.focus);
            this.at = "steps";
            this.on = false;        // the assistant is working
            this.before = null;     // which sidebars folded for it
            this.touched = {};
            this.shut = false;      // the plot sidebar was folded for the assistant and not opened since
            this.timers = [];
        }

        /** Whether the sidebars start folded. */
        get folded() { return this.prefs.focus === "fold"; }

        /** The page's body was drawn (again). */
        attach(body) {
            this.body = body;
            this.strip = null;
            ["pointerover", "focusin"].forEach((t) => body.addEventListener(t, (e) => this.enter(e)));
            this.paint();
        }

        destroy() {
            this.gone = true;
            clearTimeout(this.rest);
            clearTimeout(this.ending);
            this.clear();
        }

        /** The choice changed in the notebook's settings: at once, without opening the page again. */
        set(prefs) {
            const was = this.folded;
            this.prefs = read(JSON.stringify(prefs));
            this.ws.root.dataset.focus = JSON.stringify(this.prefs);
            this.at = "steps";
            if (this.folded !== was) this.refold();
            this.paint();
        }

        /** Folded sidebars was chosen, or left: then each is as the person last had it. */
        refold() {
            const ws = this.ws;
            const open = this.folded ? { side: false, inspector: false } : ws.keptOpen();
            if (!this.folded) { this.unfold(open); return; }
            if (!ws.collapsed) this.turnSide(true, still(), { keep: true });
            if (ws.inspectorOpen) this.quietly(() => ws.closeInspector({ keep: true }));
        }

        // -- what recedes --------------------------------------------------------------------

        enter(e) {
            if (this.prefs.focus !== "follow" || !e.target.closest) return;
            const at = e.target.closest(".sm-sidebar") ? "side" : e.target.closest(".sm-inspector") ? "inspector"
                : e.target.closest(".sm-main") ? "steps" : null;
            clearTimeout(this.rest);
            if (at && at !== this.at) this.rest = setTimeout(() => { this.at = at; this.paint(); }, REST);
        }

        /** The step that stands out, or null. */
        spot() {
            if (this.prefs.focus !== "spotlight") return null;
            const a = this.ws.assistant;
            // The page goes along with the assistant: the step it is on, or the last one it made.
            if (a && a.running && a.sticky) {
                const turn = a.lastTurn();
                const id = turn && (turn.doing || turn.cells[turn.cells.length - 1]);
                if (id && this.ws.cellNodes.has(id)) return id;
            }
            const f = this.ws.follow;
            const id = f ? (f.pin ? f.pin.cell : f.applied) : null;
            return id && this.ws.cellNodes.has(id) ? id : null;
        }

        paint() {
            if (!this.body) return;
            // A collapsed step has nothing to light: the steps are left even while it is the one in view.
            const at = this.spot();
            const spot = at && !this.ws.cellNodes.get(at).classList.contains("is-folded") ? at : null;
            this.ws.cellNodes.forEach((node, id) => node.classList.toggle("is-spot", id === spot));
            const q = quiet(this.prefs.focus, this.at, spot);
            const set = this.body.classList;
            set.toggle("is-quiet-side", q.side);
            set.toggle("is-quiet-inspector", q.inspector);
            set.toggle("is-quiet-steps", q.steps);
            set.toggle("is-follow", this.prefs.focus === "follow");
            this.paintStrip();
        }

        /** The plot sidebar folded to a strip with its one button: while it is folded for the assistant, and
         *  whenever it is closed with Folded sidebars. */
        paintStrip() {
            const want = !this.ws.inspectorOpen && window.innerWidth >= WIDE
                && (this.folded || this.shut);
            if (!want) {
                if (this.strip) this.strip.remove();
                this.strip = null;
                return;
            }
            if (this.strip && this.strip.isConnected) return;
            this.strip = h("aside.sm-focus-strip", { "aria-label": "Plot settings, folded" },
                h("button.sm-rail-btn", { type: "button", "aria-label": "Show the plot sidebar", title: "Show the plot sidebar  ]",
                    onclick: () => this.ws.toggleInspector() }, icon("panelClose")));
            this.body.append(this.strip);
        }

        // -- the assistant at work -----------------------------------------------------------

        /** The way it works now (a research run works by itself), or null. */
        mode() {
            const a = this.ws.assistant;
            if (!a) return null;
            if (this.run()) return "auto";
            const mode = a.state && a.state.settings && a.state.settings.mode;
            return WORDS[mode] ? mode : null;
        }

        /** A research run is working: its moves are turns, with a pause between them. */
        run() {
            const r = this.ws.assistant && this.ws.assistant.run;
            return Boolean(r && r.run && r.run.state === "working");
        }

        /** What the status line opens with while the page is out of the way, or null. */
        badge() {
            return this.on ? WORDS[this.said][2] : null;
        }

        /** The assistant began or stopped working. `opened`: the page opened on work already under way. */
        working(on, opened) {
            clearTimeout(this.ending);
            if (on) {
                if (!this.on) this.begin(opened);
                return;
            }
            if (!this.on) return;
            const look = () => {
                if (this.gone || (this.ws.assistant && this.ws.assistant.running)) return;
                if (this.run()) this.ending = setTimeout(look, OVER);
                else this.finish();
            };
            this.ending = setTimeout(look, OVER);
        }

        begin(opened) {
            const mode = this.mode();
            if (!mode || !this.body || !this.body.isConnected) return;
            this.clear();
            this.on = true;
            this.said = mode;
            this.touched = {};
            this.before = null;
            // A run started on this page is followed as one found under way: it was started here all the same.
            const r = this.ws.assistant.run;
            if (r && r.run && r.started === r.run.id) opened = false;
            const say = this.prefs.ai_message && !opened;
            if (say) {
                this.say(WORDS[mode]);
                this.later(LEAVE_AT, () => this.unsay());
            }
            // A page opened on work under way keeps its sidebars as the person left them.
            if (!this.prefs.ai_fold || opened) return;
            this.later(say ? FOLD_AT : 0, () => this.fold());
            this.later(TIP_AT, () => this.tell());
            this.later(TIP_OFF, () => this.untell());
        }

        /** The work is over. What folded stays folded, and the message and the tip leave in their own time. */
        finish() {
            this.on = false;
            this.paint();
        }

        later(ms, run) { this.timers.push(setTimeout(() => { if (!this.gone) run(); }, ms)); }

        clear() {
            this.timers.forEach(clearTimeout);
            this.timers = [];
            this.unsay();
            this.untell();
        }

        /** The person opened or closed a sidebar: it stays as they left it. */
        chose(side) {
            if (this.moving) return;
            if (side === "inspector") this.shut = false;
            this.touched[side] = true;
            this.untell();
        }

        // -- folding ------------------------------------------------------------------------

        /** Kept as the person's own closing is: a page opened again later does not bring them back either. */
        fold() {
            const ws = this.ws;
            const wide = window.innerWidth >= WIDE;
            this.before = { side: !ws.collapsed && !this.touched.side, inspector: Boolean(ws.inspectorOpen && !this.touched.inspector) };
            if (this.before.side) this.turnSide(true, still());
            if (this.before.inspector) {
                const node = ws.inspector.root;
                const shut = () => {
                    if (this.gone || this.touched.inspector || !ws.inspector || ws.inspector.root !== node) return;
                    this.shut = true;
                    this.quietly(() => ws.closeInspector());
                    this.paint();
                };
                // Under WIDE it is a sheet over the steps, closed at once.
                if (still() || !wide) shut();
                else this.ease(node, ws.inspector.width, STRIP, shut);
            }
            this.paint();
        }

        unfold(sides) {
            const ws = this.ws;
            const now = still();
            if (sides.side && ws.collapsed) this.turnSide(false, now, { keep: true });
            if (sides.inspector && !ws.inspectorOpen && window.innerWidth >= WIDE) {
                this.quietly(() => ws.openInspector());
                if (!now) this.ease(ws.inspector.root, STRIP, ws.inspector.width, () => ws.reflow());
            }
        }

        turnSide(shut, now, options) {
            const body = this.body;
            body.classList.toggle("is-easing", !now);
            this.quietly(() => this.ws.toggleSidebar(options));
            clearTimeout(this.eased);
            this.eased = setTimeout(() => { body.classList.remove("is-easing"); this.ws.reflow(); }, EASE_MS + 50);
        }

        /** The plot sidebar's width, eased; its contents keep their own width and are clipped, so nothing in them re-flows. */
        ease(node, from, to, done) {
            if (!node.animate) { done(); return; }
            node.classList.add("is-easing");
            const run = node.animate([{ width: from + "px" }, { width: to + "px" }],
                { duration: EASE_MS, easing: "cubic-bezier(0.2, 0, 0, 1)" });
            const end = () => { node.classList.remove("is-easing"); done(); };
            run.finished.then(end, () => node.classList.remove("is-easing"));
        }

        /** The page's own opening and closing: not the person's. */
        quietly(run) {
            this.moving = true;
            try { run(); } finally { this.moving = false; }
        }

        // -- the message and the tip ---------------------------------------------------------

        say([title, text]) {
            const card = h("div.sm-focus-card", { role: "status" }, h("span.sm-focus-mark", { "aria-hidden": "true" }, window.ScimapIcons.intelligence()),
                h("strong", null, title), h("span", null, text));
            const said = this.card = h("div.sm-focus-say", null, card);
            this.body.append(said);
            requestAnimationFrame(() => requestAnimationFrame(() => said.classList.add("is-in")));
        }

        /** The message goes into the line over the box that says what it is doing from here on. */
        unsay() {
            const said = this.card;
            if (!said) return;
            this.card = null;
            const line = this.ws.assistant && [this.ws.assistant.status, this.ws.assistant.strip].find((n) => n && n.offsetHeight);
            const a = said.firstChild.getBoundingClientRect();
            const b = line ? line.getBoundingClientRect() : null;
            if (b) said.style.setProperty("--to", Math.round(b.top + b.height / 2 - a.top - a.height / 2) + "px");
            said.classList.remove("is-in");
            said.classList.add("is-out");
            setTimeout(() => said.remove(), still() ? 0 : 600);
        }

        /** How to open what folded. Not shown again once it was answered. */
        tell() {
            const folded = this.before && ((this.before.side && this.ws.collapsed) || (this.before.inspector && !this.ws.inspectorOpen));
            if (!folded || this.touched.side || this.touched.inspector) return;
            try { if (window.localStorage.getItem(TIP_SEEN)) return; } catch (err) { /* shown */ }
            const both = this.before.side && this.before.inspector;
            const key = (k) => h("kbd", null, k);
            const how = both ? ["Open either one anytime: click its icon, or press ", key("["), " or ", key("]"), "."]
                : ["Open it anytime: click its icon, or press ", key(this.before.side ? "[" : "]"), "."];
            this.tip = h("div.sm-focus-tip" + (this.before.side ? "" : ".is-right"), { role: "status" },
                h("strong", null, both ? "Your sidebars are folded" : "Your sidebar is folded"), h("p", null, ...how),
                button("Got it", { onclick: () => {
                    try { window.localStorage.setItem(TIP_SEEN, "1"); } catch (err) { /* this visit only */ }
                    this.untell();
                } }));
            this.body.append(this.tip);
        }

        untell() {
            if (this.tip) this.tip.remove();
            this.tip = null;
        }
    }

    return { Focus, read, quiet, WORDS };
})();
