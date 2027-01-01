// BioCognia Intelligence in the notebook: the message box under the steps, and
// the conversation between them.
//
// The box belongs to the notebook, not to the assistant alone: "/" and "+" add
// a step or a question with no licence and no credit, and words the assistant
// cannot answer now are matched against the analyses instead. What is said
// stands between the steps it is about (scimapTalk.js decides where); what is
// done is an ordinary step, marked with who added it.
//
// The page follows a running answer with a held request
// (`/assistant/events`), and a step it announces with the notebook's own
// view, as a step run by hand is followed. Nothing is asked of the server
// while nothing runs.
window.ScimapAssistant = (function () {
    "use strict";
    const { h, icon, button, iconButton, n } = window.ScimapDom;
    const Talk = window.ScimapTalk;

    const FOLDED = "plexora:scimap-assistant-folded";
    const NAME = "BioCognia Intelligence";
    //: How softly the page follows what arrives, in ms: about two thirds of the way in each.
    const GLIDE = 170;
    //: How long the box takes to fold into its strip and back, in ms.
    const FOLD_MS = 280;
    //: No assistant for this account: the box starts as its strip.
    const WITHOUT = new Set(["no_access", "unavailable"]);
    //: What a sentence that cites no step is (scimapTalk.js `statements`), said on hover.
    const UNCITED = { Reading: "An interpretation, not a result", Assumed: "Taken as given, not tested", Known: "From outside this data" };
    // What each asks before doing, as the server holds it (spatialagents policy.ASKS): Automatic waits only for what cannot
    // be undone, Co-working also for a write to the person's own file, Manual for every step or change. A step in the
    // notebook's own copy, and removing one (it can be restored), are neither.
    const MODES = [
        ["auto", "Automatic", "Auto", "Asks only before what cannot be undone"],
        ["cowork", "Co-working", "Co-working", "Asks before writing to your file, and before what cannot be undone"],
        ["manual", "Manual", "Manual", "Asks before every step and every change"],
        ["plan", "Plan Mode", "Plan", "Writes a plan. Runs nothing until you agree"],
    ];

    /** The last child that takes room. */
    function visible(node) {
        let last = node.lastElementChild;
        while (last && !last.offsetHeight) last = last.previousElementSibling;
        return last;
    }

    /** What the person chose: true folded, false open, null never said. */
    function foldChosen() {
        try {
            const kept = window.localStorage.getItem(FOLDED);
            return kept === null ? null : kept === "1";
        } catch (err) { return null; }
    }

    class Assistant {
        constructor(ws) {
            this.ws = ws;
            this.talk = Talk.blank();
            this.nodes = new Map();
            this.open = new Set();     // folded lines and check groups opened
            this.state = null;         // GET /assistant
            this.credits = null;
            this.running = false;
            this.pending = [];
            this.queued = null;
            this.pointed = undefined;  // the step the next message is about: undefined follows the selected step
            this.poll = 0;
            this.build();
            this.onFocus = () => this.returned();
            window.addEventListener("focus", this.onFocus);
        }

        get api() { return window.ScimapApi.assistant; }
        get id() { return this.ws.notebookId; }
        cells() { return (this.ws.view && this.ws.view.notebook.cells) || []; }
        cell(id) { return this.cells().find((c) => c.id === id) || null; }
        number(id) { return this.cells().findIndex((c) => c.id === id) + 1; }
        usable() { return Boolean(this.state && this.state.available); }
        /** Whether a run (scimapRun.js) is on that takes what is typed. */
        running_() { return Boolean(this.run && this.run.steers()); }
        canSend() { return !this.credits || this.credits.can_send; }
        /** No message can be sent (no credits, a limit reached, AI off): the box says so and there is nothing to type in. */
        locked() { return this.usable() && !this.canSend() && !this.running; }

        destroy() {
            this.gone = true;
            this.poll += 1;
            clearInterval(this.clock);
            clearTimeout(this.chase);
            if (this.grown) this.grown.disconnect();
            window.removeEventListener("focus", this.onFocus);
            if (this.run) this.run.destroy();
            clearInterval(this.heart);
            this.dock.remove();
            this.nodes.forEach((v) => v.node.remove());
        }

        // -- what the page opens with ----------------------------------------------------

        async load() {
            try {
                this.state = await this.api.state(this.id);
            } catch (err) {
                this.state = { available: false };
            }
            if (this.gone) return;
            if (this.state.summaries && this.ws.view) {
                this.ws.view.notebook.summaries = this.state.summaries;
                this.ws.paintColumn();
            }
            // Notebook AI held back from this licence: nothing of the assistant is shown, the notebook is as it was.
            this.held = Boolean(this.state.held);
            if (this.held) return;
            // A Plexora that cannot hold a conversation (the website, an install without its AI parts) keeps
            // the notebook as it was.
            const credits = this.usable() ? this.readCredits() : null;
            if (this.usable() && this.state.current) this.follow(this.state.current);
            const said = foldChosen();
            // Never folded or opened by hand: it waits a moment for the account, so it does not open only to fold.
            if (said === null && credits) await Promise.race([credits, new Promise((done) => setTimeout(done, 1500))]);
            if (this.gone) return;
            this.fold(said !== null ? said : !this.usable() || Boolean(this.credits && WITHOUT.has(this.credits.state)), { still: true });
            this.dock.hidden = false;
            this.dock.classList.toggle("is-plain", !this.usable());
            this.dock.classList.add("is-in");
            if (this.starters().length && this.ws.view) this.ws.paintColumn();
            if (this.usable() && window.ScimapRun && !this.run) this.run = new window.ScimapRun.Run(this);
            if (this.usable() && window.ScimapTasks) window.ScimapTasks.count(this.ws);
            if (this.usable() && window.ScimapJobs) window.ScimapJobs.watch(this);
            this.paintBox();
        }

        async readCredits(refresh) {
            try {
                const said = await this.api.credits(this.id, refresh);
                if (this.gone) return;
                this.credits = said.credits;
            } catch (err) {
                return;
            }
            this.paintRing();
            this.paintBox();
            this.paintNotice();
            this.paintEntries();
        }

        /** Back on the page: credits bought in another tab show at once, and a paused answer can go on. */
        returned() {
            if (!this.usable() || this.running) return;
            const paused = this.lastTurn() && this.lastTurn().state === "paused";
            if (paused || !this.canSend() || (this.credits && this.credits.state === "low")) this.readCredits(true);
        }

        /** The conversation moved in another tab: what was said there comes here, and an answer under way is followed. */
        async elsewhere() {
            if (!this.usable() || this.running || this.sending) return;
            if (!this.conversation) {
                try { this.state = await this.api.state(this.id); } catch (err) { return; }
                if (this.gone || this.conversation || !this.usable() || !this.state.current) return;
                this.follow(this.state.current);
                return;
            }
            this.follow(this.conversation, this.after);
        }

        lastTurn() { return this.talk.turns[this.talk.turns.length - 1] || null; }

        /** To what it is waiting for: the end of the steps, where it asks. */
        toAsk() {
            if (this.ws.questions && this.ws.questions.mode !== "steps") this.ws.questions.show("steps");
            this.fold(false);
            this.sticky = true;
            this.keepInView();
        }

        // -- following a conversation --------------------------------------------------------

        /** Show `conversation` and follow it while it runs. */
        async follow(conversation, from) {
            const mine = this.poll += 1;
            if (conversation !== this.conversation || from === undefined) {
                this.talk = Talk.blank();
                this.after = 0;
            }
            if (from !== undefined && conversation === this.conversation) this.after = Math.min(this.after || 0, from);
            this.conversation = conversation;
            let failures = 0;
            let first = true;
            while (!this.gone && this.poll === mine && this.conversation === conversation) {
                let said;
                try {
                    said = await this.api.events(this.id, conversation, this.after, first ? 0 : 12);
                    failures = 0;
                    this.lost = false;
                } catch (err) {
                    failures += 1;
                    if (err.status && err.status < 500) { this.setRunning(false); return; }
                    // Plexora closed or out of reach: looked for again for as long as the page is open.
                    this.lost = failures > 1;
                    if (this.lost && this.running) this.paintStatus();
                    await new Promise((done) => setTimeout(done, Math.min(5000, 800 * failures)));
                    continue;
                }
                if (this.gone || this.poll !== mine) return;
                this.heard(said, first);
                first = false;
                if (!said.running && !said.events.length) return;
                // A server that cannot hold a request (one worker) is asked at a walking pace instead.
                if (said.running && !said.events.length) await new Promise((done) => setTimeout(done, 250));
            }
        }

        heard(said, first) {
            this.after = said.after;
            this.pending = said.pending || [];
            const before = JSON.stringify(this.shape());
            Talk.reduce(this.talk, said.events);
            if (!said.running && !said.events.length) Talk.cut(this.talk);
            const steps = !first && said.events.some((e) => e.event === "step" || e.event === "decided" || e.event === "show"
                || (e.event === "tool_result" && e.tool === "scimap_change_step"));
            const show = first ? null : said.events.filter((e) => e.event === "show").pop();
            const was = this.running;
            this.fresh = !first;    // what comes from here on arrives while it is watched
            // A page opened on work under way (back from the viewer, say) goes along with it.
            if (first && said.running && !this.running) {
                this.sticky = true;
                this.chasing = true;
                const at = (((this.talk.turns[this.talk.turns.length - 1] || {}).at) || 0) * 1000;
                // Its clock goes on from when it was asked (the server's clock can be off: then from now).
                if (Date.now() - at > 0 && Date.now() - at < 864e5) this.since = at;
            }
            this.setRunning(said.running, first && !this.sending && !this.running);
            const read = steps ? this.readSteps() : null;
            const now = this.lastTurn();
            // Not away from steps it is adding, unless the person asked to see this one.
            if (show && (show.asked || !(now && now.cells.length))) this.bring(show.cell_id, read);
            if (JSON.stringify(this.shape()) !== before) this.paintEntries();
            else this.paintLive();
            if (was && !said.running) this.finished();
            this.keepInView();
        }

        /** The page goes to a step the assistant shows, and stays there: the end of the notebook is not followed on. */
        async bring(id, read) {
            this.sticky = false;
            this.away = Infinity;
            await read;
            // Where the page was gliding to the end, its last scroll events are not a wish to follow the end again.
            this.away = Date.now() + 1500;
            if (!this.gone && this.cell(id)) this.goTo(id);
        }

        /** What of the conversation is laid out: when it stays the same, only the words being written move. */
        shape() {
            return this.talk.turns.map((t) => [t.n, t.state, t.decided, t.last, t.shown, t.cells.length, t.items.map((i) => [i.kind, i.after, i.live, i.status,
                i.calls && i.calls.map((c) => c.ok), i.cites, i.tested, i.sources, i.unfounded, i.checks, i.live ? null : (i.text || "").length])]);
        }

        async readSteps() {
            if (this.reading) { this.readAgain = true; return; }
            this.reading = true;
            try {
                const answer = await window.ScimapApi.view(this.id);
                if (!this.gone) this.ws.apply(answer.view);
            } catch (err) { /* the page's own poll reads it */ }
            this.reading = false;
            if (this.readAgain) { this.readAgain = false; this.readSteps(); }
        }

        finished() {
            this.readCredits();
            this.readSteps();
            // Its last figures are still being drawn: the answer under them stays in view until they are, which takes a
            // busy computer longer.
            clearTimeout(this.chase);
            const since = Date.now();
            let calm = since;
            const rest = () => {
                if (this.gone || this.running) return;
                const now = Date.now();
                if (this.gliding) calm = now;
                if (now - since < 30000 && (now - since < 6000 || now - calm < 2000)) { this.chase = setTimeout(rest, 500); return; }
                this.chasing = false;
                this.letGo(true);
            };
            this.chase = setTimeout(rest, 500);
            if (window.ScimapQuestions && this.ws.questions) this.ws.questions.changed();
            if (this.queued) {
                const next = this.queued;
                this.queued = null;
                this.send(next);
            }
        }

        /** `opened`: the page opened on work already under way. */
        setRunning(on, opened) {
            if (this.running === Boolean(on)) { if (on) this.paintStatus(); return; }
            this.running = Boolean(on);
            if (this.ws.focus) this.ws.focus.working(this.running, opened);
            this.box.classList.toggle("is-running", this.running);
            clearInterval(this.clock);
            if (this.running) {
                this.since = this.since || Date.now();
                this.clock = setInterval(() => this.paintStatus(), 1000);
            } else {
                this.since = null;
                // A turn ended: it may have left something for the person.
                if (window.ScimapTasks) window.ScimapTasks.count(this.ws);
            }
            this.paintBox();
            this.paintStatus();
        }

        // -- sending ------------------------------------------------------------------------

        async send(given, options) {
            const o = options || {};
            const text = String(given || "").trim();
            if (!text || this.sending) return;
            // While a run is on, what is said steers it: it becomes the next move.
            if (this.running_() && !o.origin) return this.run.steer(text);
            if (this.running) {
                // Said while it works: it goes next, as one more message.
                this.queued = this.queued ? this.queued + "\n" + text : text;
                this.input.value = "";
                this.grow();
                this.paintStatus();
                return;
            }
            if (!this.usable()) {
                const step = this.named(text);
                if (!step) { this.instead(text); return; }
                this.suggested = null;
                this.input.value = "";
                this.grow();
                this.paintBox();
                if (step.after) this.ws.addTool(step.tool, step.params, step.after);
                else this.ws.pickTool(step.tool);
                return;
            }
            if (!this.canSend()) {
                await this.readCredits(true);
                if (!this.canSend()) { this.fold(false); return; }
            }
            this.sending = true;
            if (window.ScimapJobs) window.ScimapJobs.dismiss(this);
            this.paintBox();
            const cells = this.cells();
            const about = o.about !== undefined ? o.about : this.about();
            try {
                await this.ws.flush();
                if (this.ws.questions && this.ws.questions.mode !== "steps") this.ws.questions.show("steps");
                const sent = await this.api.message(this.id, { text, after: cells.length ? cells[cells.length - 1].id : null,
                    about: about || null, conversation: this.conversation || null, origin: o.origin || null });
                if (!o.origin) { this.input.value = ""; this.grow(); }
                this.pointed = undefined;
                this.suggested = null;
                this.sticky = true;
                this.chasing = true;
                this.sending = false;
                this.setRunning(true);
                this.follow(sent.conversation, sent.conversation === this.conversation ? sent.after : undefined);
            } catch (err) {
                this.sending = false;
                if (err.code === "no_credit") {
                    this.credits = err.body.credits || this.credits;
                    this.paintRing();
                    this.instead(text);
                } else this.ws.refusal(err);
            }
            this.paintBox();
        }

        /** Work the server started in a conversation (a quick check, a run): shown as if it was asked here. */
        followOn(conversation) {
            this.sticky = true;
            this.chasing = true;
            this.setRunning(true);
            this.follow(conversation, undefined);
        }

        /** The assistant cannot answer now: the analyses the words name, which run without it. */
        async instead(text) {
            this.fold(false);
            this.suggested = { text, found: null };
            this.paintNotice();
            try {
                const said = await window.ScimapApi.findTools(text, 4);
                this.suggested = { text, found: said.found.filter((f) => f.tool === "function" || this.ws.tools[f.tool]) };
            } catch (err) {
                this.suggested = { text, found: [] };
            }
            this.paintNotice();
        }

        stop() {
            if (!this.conversation) return;
            this.stopping = true;
            this.paintStatus();
            this.api.stop(this.id, this.conversation).catch((err) => this.ws.refusal(err)).then(() => { this.stopping = false; });
        }

        async configure(fields) {
            const was = this.state.settings.mode;
            if (fields.mode === "plan" && was !== "plan") this.usual = was;
            try {
                const said = await this.api.configure(this.id, fields);
                this.state.settings = said.settings;
                this.state.lookups = said.lookups || this.state.lookups;
            } catch (err) { this.ws.refusal(err); }
            this.paintBox();
        }

        /** Go on with another conversation, brought into view at `turn` or its last one; null starts a new one. */
        async choose(conversation, turn) {
            this.poll += 1;
            this.setRunning(false);
            this.conversation = conversation || null;
            this.talk = Talk.blank();
            this.after = 0;
            this.paintEntries();
            try {
                await this.api.choose(this.id, conversation || null);
            } catch (err) { this.ws.refusal(err); return; }
            this.state.current = conversation || null;
            if (conversation) {
                this.toShow = turn || "last";
                this.follow(conversation);
            } else {
                this.fold(false);
                this.input.focus();
            }
        }

        async decide(turn, keep) {
            try {
                const said = await this.api.turn(this.id, this.conversation, turn.n, keep);
                turn.decided = keep ? "kept" : "discarded";
                if (said.view) this.ws.apply(said.view);
                if (!keep) this.ws.toast(said.cells.length + (said.cells.length === 1 ? " step" : " steps") + " discarded. The notebook menu restores them.");
            } catch (err) { this.ws.refusal(err); }
            this.paintEntries();
        }

        async answer(item, yes) {
            item.status = yes ? "approved" : "denied";
            this.paintEntries();
            try {
                await this.api.approve(this.id, this.conversation, item.approval, yes);
            } catch (err) {
                item.status = "pending";
                this.paintEntries();
                this.ws.refusal(err);
            }
        }

        // -- the conversation between the steps -------------------------------------------------

        /** Before the column's steps are placed: what stands where. */
        begin() {
            const ids = this.cells().map((c) => c.id);
            // A step it added is about to run: never the open settings of a step someone has still to run.
            const turn = this.running && this.lastTurn();
            const next = turn && turn.doing && this.cell(turn.doing);
            const live = turn && turn.items.some((i) => i.kind === "live" && i.open && i.cell === turn.doing);
            if (next && next.state === "idle" && next.by && next.by.kind === "assistant") Object.assign(next, live ? { state: "running", live: true } : { state: "queued" });
            this.plan = new Map();
            const add = (at, p) => { if (!this.plan.has(at || "")) this.plan.set(at || "", []); this.plan.get(at || "").push(p); };
            const kept = this.summaries();
            const parts = Talk.placed(this.talk, ids).map((p) => {
                const s = p.kind === "text" && p.item === Talk.closing(p.turn)
                    ? kept.find((x) => x.conversation && x.conversation === this.conversation && x.turn === p.turn.n) : null;
                if (!s) return p;
                const key = "sum:" + s.id;
                // The answer turns into its cell where it stands.
                if (!this.nodes.has(key) && this.nodes.has(p.key)) { this.nodes.set(key, this.nodes.get(p.key)); this.nodes.delete(p.key); }
                return Object.assign({}, p, { kind: "summary", key, summary: s });
            });
            // The summaries of other conversations are cells of the notebook all the same.
            kept.filter((s) => !s.removed && !parts.some((p) => p.summary === s))
                .forEach((s) => add(s.after, { kind: "summary", key: "sum:" + s.id, summary: s, after: s.after }));
            parts.filter((p) => !(p.summary && p.summary.removed)).forEach((p) => add(p.after, p));
            this.groups = new Map();
            Talk.checks(this.cells()).forEach((g) => g.cells.forEach((id) => this.groups.set(id, g)));
            this.used = new Set();
        }

        /** Before `cell`'s node: the line of a run of checks. Returns the last node placed. */
        before(cell, anchor) {
            const g = this.groups.get(cell.id);
            if (!g || g.cells[0] !== cell.id) return anchor;
            const cells = g.cells.map((id) => this.cell(id)).filter(Boolean);
            const busy = cells.filter((c) => c.state === "running" || c.state === "queued").length;
            const bad = cells.filter((c) => c.state === "failed").length;
            const open = this.open.has("checks:" + g.key);
            return this.put("checks:" + g.key, JSON.stringify([open, cells.length, busy, bad]), () =>
                h("button.sm-as-checks", { type: "button", "aria-expanded": String(open), onclick: () => this.toggle("checks:" + g.key) },
                    icon(open ? "chevD" : "chevR", "xs"), h("strong", null, "Checks"),
                    h("span", null, cells.length + (cells.length === 1 ? " step" : " steps")
                        + (busy ? " · running" : bad ? " · " + bad + " did not run" : ""))), anchor);
        }

        /** Whether `cell` is a check folded away. */
        tucked(cell) {
            const g = this.groups && this.groups.get(cell.id);
            return Boolean(g && !this.open.has("checks:" + g.key));
        }

        summaries() { return (this.ws.view && this.ws.view.notebook.summaries) || []; }

        /** Whether anything was said after `id`. */
        follows(id) { return Boolean(this.plan && (this.plan.get(id) || []).length); }

        /** After `id`'s node ("" for the top): what was said there. */
        place(id, anchor) {
            // What tells of a run of checks folds away with its steps.
            const g = this.groups.get(id);
            const away = Boolean(g && !this.open.has("checks:" + g.key));
            (this.plan.get(id) || []).forEach((p) => {
                const said = this.entry(p);
                if (said) anchor = this.put(p.key, said.sig, said.draw, anchor, said.slide);
                if (said) anchor.classList.toggle("is-tucked", away && Talk.narrates(p));
                if (said && anchor.smLive) anchor.smLive.show(p.item.projects);
            });
            return anchor;
        }

        put(key, sig, draw, anchor, slide) {
            let held = this.nodes.get(key);
            if (!held || held.sig !== sig) {
                const node = draw();
                const from = slide && held && held.node.isConnected ? held.node.getBoundingClientRect().height : null;
                if (held && slide && !held.node.classList.contains("sm-cell")) node.classList.add("is-made");
                if (held) held.node.replaceWith(node);
                if (from !== null) window.ScimapDom.slide(node, from);
                else if (this.fresh) node.classList.add("is-in");
                held = { sig, node };
                this.nodes.set(key, held);
            }
            this.used.add(key);
            if (anchor.nextSibling !== held.node) anchor.after(held.node);
            return held.node;
        }

        done() {
            for (const [key, held] of this.nodes) {
                if (this.used.has(key)) continue;
                if (held.node.smLive) held.node.smLive.close(); else held.node.remove();
                this.nodes.delete(key);
            }
            if (this.chip) this.paintChip();
            this.paintHint();
        }

        paintEntries() {
            if (this.gone || !this.ws.column) return;
            this.ws.paintColumn();
            this.paintStatus();
            if (this.toShow && this.talk.turns.length) {
                const turn = this.toShow === "last" ? this.lastTurn().n : this.toShow;
                this.toShow = null;
                this.showTurn(turn);
            }
        }

        showTurn(turn) {
            const held = this.nodes.get(turn + ":asked");
            if (held) held.node.scrollIntoView({ behavior: "smooth", block: "center" });
        }

        // -- summary cells (server/summaries.py) --------------------------------------------------

        /** A finished answer as a cell of the notebook: a step's own head, without a number (nothing reads it). */
        summary(s) {
            const open = !s.collapsed;
            const lead = Talk.lead(s.text);
            return { sig: JSON.stringify([open, s.text, this.citeKey(s), s.look_again || "", this.doubtKey(s)]), slide: true, draw: () => {
                const node = h("section.sm-cell.sm-as-summary" + (open ? ".is-open" : ".is-folded"), { "aria-label": "Summary", "data-summary": s.id },
                    h("div.sm-cell-head.is-toggle", null, icon("summary"), h("h2.sm-cell-title", null, "Summary"),
                        h("span.sm-cell-sub", null, open ? "" : lead),
                        iconButton(open ? "chevD" : "chevR", open ? "Collapse summary" : "Expand summary", () => this.foldSummary(s, open)),
                        iconButton("dots", "Summary menu", (e) => this.ws.menu(e.currentTarget, [
                            { label: "Copy text", icon: "copy", onSelect: () => this.copySummary(s) },
                            { label: open ? "Collapse" : "Expand", icon: open ? "collapse" : "expand", onSelect: () => this.foldSummary(s, open) },
                            { sep: true }, { label: "Delete summary", icon: "trash", onSelect: () => this.dropSummary(s) }])),
                        h("button.sm-icon-btn.sm-cell-x", { type: "button", "aria-label": "Delete summary", "data-tooltip": "Delete summary",
                            onclick: () => this.dropSummary(s) }, icon("x"))),
                    s.look_again ? h("div.sm-as-look-row", null, this.lookAgain(s.look_again)) : null,
                    open ? h("div.sm-as-text", null, this.prose(s)) : null);
                node.addEventListener("click", (e) => {
                    if (e.target.closest("button, a") || (open && !e.target.closest(".sm-cell-head"))) return;
                    if (window.getSelection && String(window.getSelection()).length) return;
                    this.foldSummary(s, open);
                });
                return node;
            } };
        }

        /** At once, before the server answers, as a step folds. */
        foldSummary(s, collapsed) {
            // The view was read again since it was drawn.
            (this.summaries().find((x) => x.id === s.id) || s).collapsed = collapsed;
            this.ws.paintColumn();
            this.ws.op({ op: "fold_summary", id: s.id, collapsed });
        }

        async dropSummary(s) {
            if (!(await this.ws.op({ op: "remove_summary", id: s.id }))) return;
            this.ws.toast("Summary deleted.", { label: "Undo", ms: 9000, run: () => this.ws.op({ op: "restore_summary", id: s.id }) });
        }

        /** Its words, with the steps' numbers as they are now. */
        async copySummary(s) {
            const text = s.text.replace(/\[steps?\s+([\d,\s\u2013and-]+)\]/gi, (all, said) => {
                const now = [...new Set((said.match(/\d+/g) || []).map((k) => this.number((s.cites || {})[k])).filter(Boolean))];
                return now.length ? "[step" + (now.length > 1 ? "s " : " ") + now.join(", ") + "]" : "";
            }).replace(/\s*\[src_[^\]]*\]/gi, "");
            try {
                await navigator.clipboard.writeText(text);
                this.ws.toast("Summary copied.");
            } catch (err) { this.ws.toast("The text could not be copied."); }
        }

        toggle(key) {
            if (this.open.has(key)) this.open.delete(key);
            else this.open.add(key);
            this.paintEntries();
        }

        /** Words arriving: the paragraph being written is drawn again alone. */
        paintLive() {
            const turn = this.lastTurn();
            const item = turn && turn.items[turn.items.length - 1];
            if (!item || item.kind !== "text") return;
            const held = this.nodes.get(turn.n + ":" + item.id);
            if (!held) return;
            held.node.replaceChildren(...this.prose(item));
        }

        entry(p) {
            const { turn, item } = p;
            if (p.kind === "asked") {
                if (turn.origin === "continue") return null;
                // A run's own instructions are not the person's words: a line says what it took up.
                if (turn.origin === "run" && turn.said) {
                    return { sig: "run" + turn.said, draw: () => h("p.sm-as-say.is-run", { "data-turn": turn.n }, turn.said) };
                }
                const about = turn.about && this.cell(turn.about) && turn.about !== turn.after ? turn.about : null;
                return { sig: JSON.stringify([turn.text, about && this.number(about)]), draw: () => h("div.sm-as-asked", { "data-turn": turn.n },
                    about ? this.stepLink(about, "sm-as-about") : null, h("div.sm-as-bubble", null, turn.text)) };
            }
            if (p.kind === "summary") return this.summary(p.summary);
            if (p.kind === "text" && item.aside) return this.setAside(p, item);
            if (p.kind === "text") {
                return { sig: JSON.stringify([item.live ? "live" : item.text, this.citeKey(item), item.look || "", this.doubtKey(item)]),
                    draw: () => h("div.sm-as-text", { "aria-live": item.live ? "polite" : null }, this.prose(item), this.lookAgain(item.look)) };
            }
            if (p.kind === "task") return this.taskCard(item);
            // One view for as long as it goes on: drawing it again would load the viewer again.
            if (p.kind === "live") return this.running ? { sig: "live", draw: () => window.ScimapLive.view(this.ws, item) } : null;
            if (p.kind === "say") return { sig: item.text, draw: () => h("p.sm-as-say", null, item.text) };
            if (p.kind === "file") {
                const href = window.ScimapApi.fileUrl(this.id, item.name);
                const line = () => h("div.sm-as-file", null, icon("file", "xs"),
                    h("span", { title: item.name }, item.name), h("small", null, Talk.size(item.size)),
                    item.figure ? h("a.sm-btn.sm-btn-sm", { href: this.ws.figurePage(item.figure), target: "_blank", rel: "noopener" }, icon("figure", "xs"), "Open in Figure Builder") : null,
                    h("a.sm-btn.sm-btn-sm", { href, download: item.name }, icon("download", "xs"), "Download"));
                return { sig: item.name + item.size, draw: () => /\.png$/i.test(item.name) ? h("figure.sm-as-picture", null,
                    h("img", { src: href + "?view=1", alt: item.name, loading: "lazy" }), line()) : line() };
            }
            if (p.kind === "viewer") {
                if (item.cell && !this.cell(item.cell)) return null;
                return { sig: JSON.stringify([item.title, item.cell, item.asked]), draw: () => h("div.sm-as-file", null, icon("image", "xs"),
                    h("span", { title: item.title }, item.title || "Image viewer"),
                    h("button.sm-btn.sm-btn-sm", { type: "button", onclick: () => this.ws.openMapInViewer(item.cell, item.asked) }, "View in tissue")) };
            }
            if (p.kind === "used") {
                const cells = item.cells.filter((id) => this.cell(id));
                return { sig: JSON.stringify(cells.map((id) => this.number(id))), draw: () => h("p.sm-as-used", null,
                    cells.length ? "Used " : "Used a step that was removed.",
                    cells.map((id, k) => [k ? " " : "", this.stepLink(id, "sm-as-cite")])) };
            }
            if (p.kind === "work") {
                // Every call is said elsewhere (a step, a task card): no folded line.
                if (!Talk.workWords(item)) return null;
                const key = "work:" + p.key;
                const open = this.open.has(key);
                return { sig: JSON.stringify([open, item.calls]), draw: () => h("div.sm-as-work", null,
                    h("button.sm-as-fold", { type: "button", "aria-expanded": String(open), onclick: () => this.toggle(key) },
                        icon(open ? "chevD" : "chevR", "xs"), h("span", null, Talk.workWords(item))),
                    // The same refusal twice in a row is said once.
                    open ? h("ul.sm-as-calls", null, item.calls.filter((c) => !c.held && (!c.step || c.ok === false))
                        .filter((c, k, all) => !(k && c.ok === false && all[k - 1].ok === false && Talk.callLine(c) === Talk.callLine(all[k - 1])))
                        .map((c) => h("li", { class: c.ok === false ? "is-bad" : null },
                        c.on && c.on.what ? [c.on.says || Talk.words(c.tool), " ", h("code", null, c.on.what), c.ok === false ? " · " + ((c.said && c.said.text) || "did not run") : null] : Talk.callLine(c)))) : null) };
            }
            if (p.kind === "approval") return this.approval(p, item);
            if (p.kind === "paused") return this.paused(p, item);
            if (p.kind === "limit") {
                return { sig: JSON.stringify([item.text, p.last, this.running]), draw: () => h("div.sm-as-line", null,
                    h("span", null, "Reached the limit of " + item.text + " for one message."),
                    p.last && !this.running ? button("Continue", { class: "sm-btn-sm", onclick: () => this.goOn() }) : null) };
            }
            if (p.kind === "cut") {
                return { sig: "cut" + p.last + this.running, draw: () => h("div.sm-as-line", null,
                    h("span", null, "Plexora stopped before this was done. The finished steps are kept."),
                    p.last && !this.running ? button("Continue", { class: "sm-btn-sm", onclick: () => this.goOn() }) : null) };
            }
            if (p.kind === "error") {
                return { sig: item.text + p.last, draw: () => h("div.sm-as-line.is-bad", { role: "alert" }, h("span", null, item.text),
                    p.last ? button("Try again", { class: "sm-btn-sm", onclick: () => this.goOn("Try that again.") }) : null) };
            }
            if (p.kind === "note") return { sig: item.text, draw: () => h("div.sm-as-line", null, h("span", null, item.text)) };
            if (p.kind === "end") return this.ending(p);
            return null;
        }

        approval(p, item) {
            const args = item.args || {};
            const live = item.status === "pending" && this.pending.some((a) => a.approval_id === item.approval);
            const on = Talk.onComputer(item.tool, args);
            if (on) {
                return { sig: JSON.stringify([item.status, live]), draw: () => (item.status === "pending" && (live || this.running)
                    ? h("section.sm-as-card", { role: "group", "aria-label": on.title },
                        h("div.sm-as-card-head", null, h("strong", null, on.title), h("span.sm-as-wait", null, "Waiting for you")),
                        on.says ? h("p", null, on.says) : null, on.what ? h("pre.sm-as-command", null, on.what) : null,
                        h("div.sm-as-actions", null, button("Allow", { kind: "primary", onclick: () => this.answer(item, true) }),
                            button("Skip", { onclick: () => this.answer(item, false) })))
                    : h("div.sm-as-line", null, h("span", null, item.status === "approved" ? "You allowed " : "Not allowed: ", h("code", null, on.what), "."))) };
            }
            const tool = this.ws.tools[args.tool];
            const gate = item.tool === "scimap_gate";
            const name = gate ? "Gate " + (args.markers || []).join(", ").replace(/, ([^,]*)$/, " and $1") : tool ? tool.name : Talk.words(item.tool);
            // Gating has two ways, and the free one is as much an answer as the paid one: both are named.
            const fits = gate && /Fitted to the data/.test(item.purpose);
            const keeps = gate && /keep them as they are/.test(item.purpose);
            const paid = gate && /credits/.test(item.purpose);
            const [yes, no] = paid ? ["Gate on the images", fits ? "Fit to the data" : keeps ? "Keep them" : "Skip"] : [gate ? "Gate" : "Run", "Skip"];
            // What the call does, in its own words (server/asking.py): "Remove 4 steps?", never "Run changed a step?".
            // A call with no words of its own is asked as what it is, by name: its past-tense line is not a title.
            const asks = gate ? null : item.asks || (tool ? null : { title: "Allow this?", done: "Allowed: " + Talk.words(item.tool) + ".",
                skipped: "Not run: " + String(item.tool || "").replace(/^(scimap|scimappro|plexora)_/, "").replace(/[_.]/g, " ") + "." });
            const title = asks ? asks.title : fits ? name.replace(/^Gate /, "How should ") + " be gated?" : gate ? name + "?" : "Run " + name + "?";
            const params = Object.entries(args.params || {}).filter(([, v]) => v !== null && v !== "").map(([k, v]) =>
                k.replace(/_/g, " ") + " " + (typeof v === "object" ? JSON.stringify(v) : v)).slice(0, 4).join(" · ");
            const between = args.between ? "Compared by " + args.between.by + (args.between.replicate ? ", one sample is one " + args.between.replicate : "") : "";
            return { sig: JSON.stringify([item.status, live]), draw: () => (item.status === "pending" && (live || this.running)
                ? h("section.sm-as-card", { role: "group", "aria-label": title },
                    h("div.sm-as-card-head", null, h("strong", null, title), h("span.sm-as-wait", null, "Waiting for you")),
                    gate ? h("p", null, item.purpose) : params || between ? h("p", null, [params, between].filter(Boolean).join(". "))
                        : asks && !item.asks && item.purpose ? h("p", null, item.purpose) : null,
                    h("div.sm-as-actions", null, button(yes, { kind: "primary", onclick: () => this.answer(item, true) }),
                        button(no, { onclick: () => this.answer(item, false) })))
                : h("div.sm-as-line", null, h("span", null, asks ? (item.status === "approved" ? asks.done : asks.skipped)
                    : item.status === "approved" ? (gate ? "You agreed to " + name.replace(/^G/, "g") + (paid ? " on the images" : "") : "You agreed to run " + name) + "."
                    : fits ? "You chose to fit the gates to the data." : keeps ? "The gates stay as they are." : "Not run: " + name + "."))) };
        }

        paused(p, item) {
            const c = this.credits || {};
            const ready = this.canSend();
            const money = !item.reason || c.state !== "ok" || /credit|payment|limit|ai_|licen/.test(item.reason);
            const text = !p.last ? "Paused here. " + (item.why ? item.why + "." : item.text) : ready ? "Paused here. The steps above are kept and it can go on."
                : "Paused. " + (c.message || item.text) + (p.turn.cells.length ? " The " + (p.turn.cells.length === 1 ? "step" : p.turn.cells.length + " steps")
                    + " above are kept." : "");
            return { sig: JSON.stringify([text, ready, p.last, this.running]), draw: () => h("section.sm-as-card", null,
                h("p", null, text),
                p.last && !this.running ? h("div.sm-as-actions", null,
                    button("Continue", { kind: ready ? "primary" : null, disabled: !ready, onclick: () => this.goOn() }),
                    !ready && c.action && money ? this.link(c.action) : null,
                    ready ? null : button("Check again", { kind: "quiet", onclick: () => this.readCredits(true) })) : null) };
        }

        /** Under a finished answer: keep or discard what it added, when that was more than a step or two. */
        ending(p) {
            const turn = p.turn;
            const cells = turn.cells.filter((id) => this.cell(id));
            if (turn.decided === "discarded" && !cells.length) {
                return { sig: "discarded", draw: () => h("p.sm-as-used", null, turn.cells.length + " steps discarded.") };
            }
            if (p.last && !this.running && this.state.settings.mode === "plan" && Talk.plans(turn)) {
                return { sig: "plan", draw: () => h("div.sm-as-line.is-end", null, h("span", null, "Nothing has run yet."),
                    button("Run this plan", { kind: "primary", class: "sm-btn-sm", onclick: () => this.agree() })) };
            }
            if (!p.last || turn.decided || cells.length < 2 || this.running) return null;
            return { sig: String(cells.length), draw: () => h("div.sm-as-line.is-end", null,
                h("span", null, "Added " + cells.length + " steps."),
                button("Keep", { class: "sm-btn-sm", onclick: () => this.decide(turn, true) }),
                button("Discard", { kind: "quiet", class: "sm-btn-sm", onclick: () => this.decide(turn, false) })) };
        }

        /** The plan is agreed to: back to how it worked before Plan Mode, and on with it. */
        async agree() {
            await this.configure({ mode: this.usual || "cowork" });
            if (this.state.settings.mode !== "plan") this.goOn("Run the plan.");
        }

        goOn(text) {
            this.send(text || "Continue where you stopped.", { origin: "continue", about: null });
        }

        citeKey(item) {
            return [item.cites ? Object.values(item.cites).map((id) => this.number(id)) : null, item.sources || null, item.unfounded || null, item.checks || null, item.tested || null];
        }

        /** An answer's words as nodes; `[step 4]` leads to that step, numbered as it is now. */
        prose(item) {
            const kinds = Talk.statements(item.checks);
            const part = (x) => {
                if (x.t === "b") return h("strong", null, x.s);
                if (x.t === "i") return h("em", null, x.s);
                if (x.t === "code") return h("code", null, x.s);
                if (x.t === "step") {
                    const id = item.cites && item.cites[x.s];
                    if (id && this.cell(id)) return this.stepLink(id, "sm-as-cite", true, kinds.at(id));
                    // A citation is of a step, not of a place in the list: once its step is gone it names no number, which
                    // by then is another step's.
                    return h("span.sm-as-cite.is-gone", { "data-tooltip": id ? "This step was deleted" : null }, id ? "deleted step" : "step " + x.s);
                }
                if (x.t === "src") {
                    const s = (item.sources || {})[x.s];
                    // Named when the answer is complete; an id no search returned is said under the answer instead.
                    return s ? h("a.sm-as-cite.is-source", { href: s.url || null, target: "_blank", rel: "noopener noreferrer",
                        "data-tooltip": (s.web ? "Web page: " : "") + s.title }, s.label) : null;
                }
                // A sentence that stands on no step says what it is, in the chip a cited step has.
                const cut = kinds.cut(x.s);
                return cut.length > 1 ? cut.map((s, i) => (i % 2 ? h("span.sm-as-cite.is-kind", { "data-tooltip": UNCITED[s] }, s) : s)) : x.s;
            };
            // The mark that ends a sentence stays with the citation before it: a period alone on the next line otherwise.
            const parts = (list) => {
                const out = [];
                let chip = -1;
                list.forEach((x) => {
                    if (x.t === "step" || x.t === "src") {
                        const node = part(x);
                        if (node) chip = out.push(node) - 1;
                        return;
                    }
                    const mark = chip >= 0 && x.t === "text" ? /^[.,;:!?)\u201d\u2019]+/.exec(x.s) : null;
                    if (mark) {
                        out[chip] = h("span.sm-as-tied", null, out[chip], mark[0]);
                        x = { t: "text", s: x.s.slice(mark[0].length) };
                    }
                    chip = -1;
                    if (x.s) out.push(part(x));
                });
                return out;
            };
            const nodes = Talk.blocks(item.text).map((b) => {
                if (b.kind === "ul" || b.kind === "ol") return h(b.kind, null, b.items.map((i) => h("li", null, parts(i))));
                if (b.kind === "h") return h("p.sm-as-h", null, h("strong", null, parts(b.parts)));
                if (b.kind === "pre") return h("pre", null, b.text);
                if (b.kind === "table") {
                    return h("div.sm-as-table", null, h("table", null, h("thead", null, h("tr", null, b.head.map((c) => h("th", null, parts(c))))),
                        h("tbody", null, b.rows.map((r) => h("tr", null, r.map((c) => h("td", null, parts(c))))))));
                }
                return h("p", null, parts(b.parts));
            });
            // How each tested step behind the answer was tested: the server's own sentence, numbered as the step is now.
            Object.entries(item.tested || {}).forEach(([id, how]) => {
                const n = this.cell(id) ? this.number(id) : null;
                if (n && how && how.text) nodes.push(h("p.sm-as-tested", null, h("strong", null, "Step " + n + ". "), how.text));
            });
            if ((item.unfounded || []).length) nodes.push(h("p.sm-as-unfounded", null, "Not checked: this answer " + item.unfounded.join("; it ") + "."));
            // What the results show to be wrong, apart from what could not be settled (answercheck.py): only what is
            // about the words shown here. A long point shows its first sentences and opens whole.
            const all = Talk.doubts(item);
            [["Doubts about this answer", all.filter((d) => d.settled)], ["Worth checking", all.filter((d) => !d.settled)]].forEach(([head, doubts]) => {
                if (!doubts.length) return;
                nodes.push(h("div.sm-as-doubts", { role: "note" }, h("div.sm-as-doubts-head", null, head),
                    doubts.map((d) => {
                        const key = "doubt:" + (item.id || "") + ":" + d.why;
                        const open = this.open.has(key);
                        return h("p", { "data-tooltip": d.quote ? "About: \u201c" + d.quote + "\u201d" : null },
                            h("span", null, d.short && !open ? d.short : d.why), d.short ? h("button.sm-as-doubts-more", { type: "button", "aria-expanded": String(open),
                                onclick: (e) => { e.stopPropagation(); this.toggle(key); } }, open ? "Less" : "More") : null);
                    })));
            });
            return nodes;
        }

        /** Which of an answer's long points stand open: part of what it is drawn from. */
        doubtKey(item) {
            return [...this.open].filter((k) => k.startsWith("doubt:" + (item.id || "") + ":"));
        }

        /** "Needs another look", with why: a step the words rest on no longer reads as it did (summaries.look_again). */
        lookAgain(why) {
            if (!why) return null;
            return h("p.sm-as-look", { role: "note" }, h("span.sm-as-look-tag", null, icon("refresh", "xs"), "Needs another look"),
                h("span.sm-as-look-why", null, why));
        }

        /** Answers written again. One a second reading sent back stands as the answer while its checks run, with a
         *  line saying what is checked, and after Stop, marked as not checked. One its steps contradict is never left
         *  showing as the answer: a line says it is checked again. Once the answer is there, every draft of the turn
         *  folds to one line, shown again on asking. */
        setAside(p, item) {
            const turn = p.turn;
            const running = turn.state === "running";
            const stands = Talk.stands(turn, item);
            const drafts = (p.drafts || [item]).filter((d) => !(stands && d === item));
            const why = item.aside.why;
            const checking = !stands && turn.revising && running;
            // The last one was written again only if an answer came after it.
            const again = drafts.length - (stands || Talk.closing(turn) ? 0 : 1);
            const line = again ? "Rewritten " + (again === 1 ? "once" : again + " times") + (stands || Talk.closing(turn) ? "." : ", then set aside.")
                : "Answer set aside" + (why ? ": " + why : "") + ".";
            const key = "aside:" + turn.n;
            const open = this.open.has(key);
            const words = (text) => Talk.blocks(text).map((b) => h("p", null, (b.parts || []).map((x) => x.t === "step" ? "step " + x.s : x.t === "src" ? "" : x.s).join("")
                || (b.items || []).map((i) => i.map((x) => x.s).join("")).join("; ") || b.text || ""));
            // What a draft was set aside for, where the line above does not say it already.
            const reason = (d, k) => {
                const said = d.aside.reading ? d.aside.checking : d.aside.why;
                if (drafts.length > 1) return "Draft " + (k + 1) + (said ? ": " + said + "." : "");
                return again && said ? said.charAt(0).toUpperCase() + said.slice(1) + "." : "";
            };
            const fold = () => h("div.sm-as-aside", null,
                h("div.sm-as-aside-line", null, h("span", null, line),
                    h("button.sm-as-aside-show", { type: "button", "aria-expanded": String(open), onclick: () => this.toggle(key) },
                        open ? "Hide" : drafts.length > 1 ? "Show drafts" : "Show it")),
                open ? drafts.map((d, k) => h("div.sm-as-aside-draft", null,
                    reason(d, k) ? h("div.sm-as-aside-why", null, reason(d, k)) : null,
                    h("div.sm-as-aside-text" + (d.aside.reading ? ".is-read" : ""), null, words(d.text)))) : null);
            const sig = JSON.stringify([checking, why, open, line, stands, running, turn.state, drafts.map((d) => [d.text, d.aside.why, d.aside.checking]),
                stands ? [item.text, item.aside.checking, this.citeKey(item), this.doubtKey(item)] : null]);
            if (!stands) {
                return { sig, draw: () => checking
                    ? h("div.sm-as-revising", { role: "status" }, h("span.sm-as-revising-dot", { "aria-hidden": "true" }),
                        h("span", null, "Checking its answer again" + (why ? ": " + why : "")))
                    : fold() };
            }
            return { sig, draw: () => h("div.sm-as-stands", null,
                h("div.sm-as-text", null, this.prose(item)),
                running ? h("div.sm-as-revising", { role: "status" }, h("span.sm-as-revising-dot", { "aria-hidden": "true" }),
                    h("span", null, Talk.checking(item)))
                    : h("div.sm-as-unchecked", null, h("span.sm-as-look-tag", { tabindex: "0", "data-tooltip": turn.state === "stopped"
                        ? "A check of this answer was stopped before it finished." : "A check of this answer did not finish." }, "Not checked")),
                drafts.length && !running ? fold() : null) };
        }

        // -- tasks left in the conversation (server/tasks.py, the For you page in scimapTasks.js) ----------------

        /** The tasks, read once and again whenever one appears that is not known yet. A small home of their own,
         *  so answering one draws the conversation again (scimapTasks.js `say`). */
        taskHome() {
            if (!this.tasksHome) {
                const ws = this.ws;
                this.tasksHome = { ws, busy: null, tasks: null, get id() { return ws.notebookId; },
                    views: { paint: () => this.paintEntries() },
                    sheet: (...args) => ws.questions && ws.questions.home().sheet(...args) };
            }
            return this.tasksHome;
        }

        async readTasks() {
            if (this.readingTasks) return;
            this.readingTasks = true;
            try {
                this.taskHome().tasks = (await window.ScimapApi.tasks(this.id)).tasks;
            } catch (err) { /* the card waits */ }
            this.readingTasks = false;
            this.paintEntries();
        }

        taskCard(item) {
            const home = this.taskHome();
            const all = home.tasks ? [...home.tasks.open, ...home.tasks.done] : [];
            const t = all.find((x) => x.id === item.task);
            if (!t) {
                if (!this.readingTasks && (!home.tasks || this.askedTask !== item.task)) { this.askedTask = item.task; this.readTasks(); }
                return null;
            }
            const done = home.tasks.done.includes(t);
            const answer = Array.isArray(t.answer) ? t.answer.join(", ") : t.answer;
            return { sig: JSON.stringify([t.id, t.state, answer, home.busy === t.id, done]), draw: () => h("section.sm-as-task", { "data-task": t.id },
                h("span.sm-as-task-tag", null, "For you"),
                h("div.sm-as-task-body", null,
                    h("strong", { "data-tooltip": [t.detail, t.why].filter(Boolean).join(" ") || null }, t.title),
                    done ? h("p", null, answer ? "Answered: " + answer : "Done")
                        : t.state === "later" ? null : window.ScimapTasks.controls(home, t))) };
        }

        stepName(id) {
            const cell = this.cell(id);
            if (!cell) return "";
            return window.ScimapFunction.toolOf(cell, this.ws.tools).name;
        }

        stepLink(id, cls, short, kind) {
            const num = String(this.number(id)).padStart(2, "0");
            const name = this.stepName(id);
            return h("button." + cls, { type: "button", "aria-label": "Go to step " + num + ", " + name, "data-tooltip": short ? name : null,
                onclick: () => this.goTo(id) }, short ? (kind ? kind + " · step " : "step ") + this.number(id) : num + " " + name);
        }

        goTo(id) {
            const g = this.groups && this.groups.get(id);
            if (g && !this.open.has("checks:" + g.key)) this.toggle("checks:" + g.key);
            this.ws.ctx().goStep(id);
        }

        /** The mark on a step the assistant added: back to the message it was added for. */
        async goToTurn(by) {
            if (by.conversation && by.conversation !== this.conversation) {
                if (!((this.state && this.state.conversations) || []).some((c) => c.id === by.conversation)) {
                    try { this.state = await this.api.state(this.id); } catch (err) { return; }
                }
                if (!((this.state || {}).conversations || []).some((c) => c.id === by.conversation)) {
                    this.ws.toast("That conversation was deleted.");
                    return;
                }
                await this.choose(by.conversation, by.turn);
                return;
            }
            this.showTurn(by.turn);
        }

        /** Follow the end of the notebook while it answers, unless the person scrolled away from it. The page glides
         *  there: a step or a plot arriving never makes it jump. */
        keepInView() {
            const main = this.ws.main;
            // Only the steps are followed: the other views stay where the person is reading.
            if (!main || !this.chasing || (this.ws.questions && this.ws.questions.mode !== "steps")) return;
            // The height that is held hides that what is in it got shorter: looked at now and then too.
            if (!this.minding) this.minding = setInterval(() => {
                if (!this.gone && this.chasing) { this.keepInView(); return; }
                clearInterval(this.minding);
                this.minding = 0;
            }, 400);
            this.hold();
            if (!this.sticky || this.gliding) return;
            this.gliding = true;
            // From far up a long notebook: straight to a little above the end, then the glide.
            const far = main.scrollHeight - main.clientHeight - main.scrollTop;
            if (far > 3 * main.clientHeight) main.scrollTop += far - main.clientHeight;
            const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            let was = performance.now();
            let pace = 0;
            const step = (now) => {
                // To the end of what is there, not of the height held under it.
                const last = this.floor && visible(this.ws.column);
                const spare = last ? Math.max(0, this.ws.column.getBoundingClientRect().bottom - this.under - last.getBoundingClientRect().bottom) : 0;
                const gap = main.scrollHeight - main.clientHeight - main.scrollTop - spare;
                if (this.gone || !this.sticky || !this.chasing || gap < 1) { this.gliding = false; return; }
                // A plot being drawn can hold a frame for long: the glide goes on from where it was, not ahead.
                const dt = Math.min(34, Math.max(1, now - was));
                was = now;
                // It sets off gently and slows down as it arrives.
                pace = Math.min(gap * (1 - Math.exp(-dt / GLIDE)), pace + dt * 0.25, dt * 3);
                main.scrollTop += still ? gap : Math.max(1, pace);
                requestAnimationFrame(step);
            };
            requestAnimationFrame(step);
        }

        /** A step drawn again is short until its plots are back. The column keeps its height meanwhile, and gives it
         *  up slowly when it is not needed after all: the page never springs back. */
        hold() {
            const column = this.ws.column;
            if (!column) return;
            const last = visible(column);
            if (!last) return;
            const own = last.getBoundingClientRect().bottom - column.getBoundingClientRect().top;
            if (!this.floor) this.under = parseFloat(window.getComputedStyle(column).paddingBottom) || 0;
            const needs = Math.ceil(own + this.under);
            if (needs >= (this.floor || 0)) {
                this.floor = needs;
                column.style.minHeight = needs + "px";
                clearTimeout(this.easing);
                this.easing = 0;
                this.releasing = false;
            } else if (!this.easing && !this.releasing) this.easing = setTimeout(() => this.letGo(), this.running ? 4000 : 1500);
        }

        /** `node`, a step drawn again, moves from `height` to the height it needs, which changes while its plots are
         *  drawn: growing at once, shrinking only when what was there has not come back. */
        easeStep(node, height) {
            if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
            const edge = node.offsetHeight - node.clientHeight;
            const needs = () => {
                const last = visible(node);
                return last ? last.getBoundingClientRect().bottom - node.getBoundingClientRect().top + edge / 2 : height;
            };
            let at = height, pace = 0, was = performance.now(), calm = was, short = 0;
            node.style.overflow = "hidden";
            node.style.height = at + "px";
            const step = (now) => {
                if (!node.isConnected) return;
                const dt = Math.min(34, Math.max(1, now - was));
                was = now;
                const gap = needs() - at;
                if (gap < -1 && !short) short = now;
                if (gap >= -1) short = 0;
                if (gap > 1 || (gap < -1 && now - short > 900)) {
                    pace = Math.min(Math.abs(gap) * (1 - Math.exp(-dt / GLIDE)), pace + dt * 0.25, dt * 3);
                    at += Math.sign(gap) * Math.min(Math.abs(gap), Math.max(1, pace));
                    node.style.height = at + "px";
                    calm = now;
                } else pace = 0;
                if (now - calm > 1500 && !short) {
                    node.style.overflow = "";
                    node.style.height = "";
                } else requestAnimationFrame(step);
            };
            requestAnimationFrame(step);
        }

        /** Give up the height that is held and not used, a little each frame. */
        letGo(all) {
            const column = this.ws.column;
            clearTimeout(this.easing);
            this.easing = 0;
            if (!column || !this.floor) return;
            const turn = {};
            this.releasing = turn;
            const step = () => {
                // What arrives meanwhile takes the height over again (hold).
                if (this.gone || this.releasing !== turn || !this.floor) return;
                const last = visible(column);
                const needs = Math.ceil(last.getBoundingClientRect().bottom - column.getBoundingClientRect().top + this.under);
                if (this.floor - needs > 1) {
                    this.floor = Math.max(needs, this.floor - Math.min(40, Math.max(1, (this.floor - needs) * 0.12)));
                    column.style.minHeight = this.floor + "px";
                    requestAnimationFrame(step);
                } else {
                    this.releasing = false;
                    if (!all) return;
                    this.floor = 0;
                    column.style.minHeight = "";
                }
            };
            requestAnimationFrame(step);
        }

        // -- the message box -----------------------------------------------------------------

        build() {
            this.notice = h("div.sm-as-notice", { hidden: true, role: "status" });
            this.status = h("div.sm-as-status", { hidden: true, role: "status" });
            this.input = h("textarea", { rows: "1", "aria-label": "Message", maxlength: "8000",
                oninput: () => { this.grow(); this.paintSend(); this.paintHint(); if (this.suggested && !this.input.value.trim()) { this.suggested = null; this.paintNotice(); } },
                onkeydown: (e) => this.typed(e) });
            this.tab = h("button.sm-as-tab", { type: "button", hidden: true, tabindex: "-1", onclick: () => this.take() }, "Tab");
            this.addButton = iconButton("plus", "Add", (e) => this.addMenu(e.currentTarget));
            this.slash = iconButton("slash", "Add a step  /", (e) => this.steps(e.currentTarget));
            this.chip = h("span.sm-as-chip", { hidden: true });
            // What the page shows, chosen here: twice, as the box folds into its strip.
            this.viewers = this.ws.questions ? ["", ".is-out"].map((kind) => h("button.sm-as-view" + kind, { type: "button", "aria-haspopup": "menu",
                onclick: (e) => this.ws.questions.views(e.currentTarget) })) : [];
            this.ring = h("button.sm-as-ring", { type: "button", "aria-haspopup": "dialog", onclick: (e) => this.creditCard(e.currentTarget),
                html: '<svg viewBox="0 0 18 18" aria-hidden="true"><circle class="sm-as-ring-track" cx="9" cy="9" r="7.6"/>'
                    + '<circle class="sm-as-ring-fill" cx="9" cy="9" r="2.8" pathLength="100"/></svg>' });
            this.ring.hidden = true;
            this.mode = h("button.sm-as-mode", { type: "button", "aria-haspopup": "menu", onclick: (e) => this.modeMenu(e.currentTarget) });
            this.go = h("button.sm-as-send", { type: "button", onclick: () => (this.running && !this.input.value.trim() && !this.running_() ? this.stop() : this.send(this.input.value)) });
            // Credits: said in the place of the words when there are none, and with the buttons when few are left, where
            // Get credits is either way.
            this.money = h("div.sm-as-money", { hidden: true, role: "status" });
            this.top = h("span.sm-as-top", { hidden: true });
            // Whose words these are, beside the credits. Pressed, it shows how to use it.
            this.brand = h("button.sm-as-brand", { type: "button", hidden: true, "aria-haspopup": "dialog", "aria-label": "How to use " + NAME,
                "data-tooltip": "How to use it", onclick: () => this.howTo() }, window.ScimapIcons.intelligence(), h("span", null, NAME));
            // Execution mode, said on the box: nothing else on the page tells it apart. Pressed, it opens Settings.
            this.work = h("button.sm-as-exec", { type: "button", hidden: true, "aria-haspopup": "dialog", "aria-label": "Execution mode. Open Settings",
                "data-tooltip": "Execution mode: runs what you ask, explains nothing. Change in Settings.", onclick: () => this.settings() },
            icon("playCircle", "sm"), h("span", null, "Execution"));
            this.box = h("div.sm-as-box", { onclick: (e) => { if (e.target === e.currentTarget || e.target.classList.contains("sm-as-row")) this.input.focus(); } },
                this.input, this.tab, iconButton("chevD", "Close " + NAME, () => this.fold(true, { chosen: true }), "sm-as-close"),
                this.money,
                h("div.sm-as-row", null, this.addButton, this.slash, this.viewers[0] || null, this.chip, h("span.sm-spacer"), this.work, this.brand, this.top, this.ring, this.mode, this.go));
            this.foot = h("p.sm-as-foot", { hidden: true });
            this.body = h("div.sm-as-body", null, this.notice, this.status, this.box, this.foot);
            this.strip = h("button.sm-as-strip", { type: "button", "aria-expanded": "false",
                onclick: () => {
                    this.fold(false, { chosen: true });
                    // It waits for an answer: gone to, at the end of the notebook.
                    if (this.running && this.waiting()) { this.sticky = true; this.keepInView(); }
                } });
            this.rest = h("div.sm-as-rest", { hidden: true }, this.viewers[1] || null, this.strip);
            this.inner = h("div.sm-as-inner", null, this.body, this.rest);
            this.dock = h("div.sm-as-dock", { hidden: true, role: "region", "aria-label": NAME }, this.inner);
            this.folded = false;
        }

        /** Fold the box into its strip, or open it again: one shape moves from the one to the other. `chosen`: the
         *  person did it, so it stays that way in every notebook. `still`: no motion. */
        fold(on, options) {
            const o = options || {};
            if (o.chosen) {
                try { window.localStorage.setItem(FOLDED, on ? "1" : "0"); } catch (err) { /* this visit only */ }
            }
            if (this.folded === on) return;
            if (this.moving) this.moving();
            const { inner, body, rest, strip, dock } = this;
            const main = this.ws.main;
            const still = o.still || dock.hidden || !dock.isConnected || !inner.animate
                || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            const inside = dock.contains(document.activeElement);
            const atEnd = main && main.scrollHeight - main.scrollTop - main.clientHeight < 2;
            const look = () => {
                const r = (this.folded ? strip : this.box).getBoundingClientRect(), all = inner.getBoundingClientRect();
                return { left: r.left - all.left, width: r.width, height: r.height, bottom: all.bottom - r.bottom, all: all.height,
                    radius: window.getComputedStyle(this.folded ? strip : this.box).borderTopLeftRadius };
            };
            const was = still ? null : look();
            this.folded = on;
            const settle = () => {
                body.hidden = this.folded;
                rest.hidden = !this.folded;
                dock.classList.toggle("is-folded", this.folded);
                if (dock.parentElement) dock.parentElement.classList.toggle("has-strip", this.folded);
            };
            this.paintStrip();
            settle();
            if (!on) this.grow();
            // The keyboard stays where it was: on what took the place of what it was on.
            if (o.chosen || inside) (on ? strip : this.locked() ? this.top.querySelector("a") || this.addButton : this.input).focus({ preventScroll: true });
            if (still) return;
            const now = look();
            const px = (v) => v + "px";
            const at = (s) => ({ left: px(s.left), width: px(s.width), height: px(s.height), bottom: px(s.bottom), borderRadius: s.radius });
            const timing = { duration: FOLD_MS, easing: "cubic-bezier(0.2, 0, 0, 1)", fill: "both" };
            const shape = h("div.sm-as-shape", { "aria-hidden": "true" });
            inner.prepend(shape);
            body.hidden = rest.hidden = false;
            dock.classList.add("is-moving");
            // What it is leaves at once, what it becomes arrives with the shape.
            const leave = [{ opacity: 1 }, { opacity: 0, offset: 0.35 }, { opacity: 0 }];
            const arrive = [{ opacity: 0 }, { opacity: 0, offset: 0.45 }, { opacity: 1 }];
            const runs = [shape.animate([at(was), at(now)], timing), inner.animate([{ height: px(was.all) }, { height: px(now.all) }], timing),
                body.animate(on ? leave : arrive, { ...timing, easing: "linear" }), rest.animate(on ? arrive : leave, { ...timing, easing: "linear" })];
            const end = () => {
                if (this.moving !== end) return;
                this.moving = null;
                runs.forEach((run) => run.cancel());
                shape.remove();
                dock.classList.remove("is-moving");
                settle();
                if (atEnd && main) main.scrollTop = main.scrollHeight;
            };
            this.moving = end;
            runs[0].finished.then(end, () => {});
            // The end of the notebook stays above the box as it opens.
            const keep = () => {
                if (this.moving !== end || !atEnd) return;
                main.scrollTop = main.scrollHeight;
                requestAnimationFrame(keep);
            };
            keep();
        }

        /** The strip's words: what it opens, or what the assistant is doing meanwhile. */
        paintStrip() {
            const asks = this.running && this.waiting();
            const words = this.running ? this.doing() : this.locked() ? this.credits.short || NAME : this.usable() ? "Ask " + NAME : "Find an analysis";
            const seconds = this.running ? Math.round((Date.now() - (this.since || Date.now())) / 1000) : 0;
            this.strip.classList.toggle("is-asking", Boolean(asks));
            this.strip.setAttribute("aria-label", words.includes(NAME) ? words : words + ". Open " + NAME);
            this.strip.replaceChildren(this.running ? h("span.sm-as-pulse", { "aria-hidden": "true" }) : this.usable() ? window.ScimapIcons.intelligence() : icon("search", "xs"),
                h("span.sm-as-strip-words", null, words), ...(seconds > 4 && !asks ? [h("span.sm-as-strip-time", null, window.ScimapDom.clock(seconds))] : []), icon("chevD", "xs"));
        }

        mount(main) {
            main.classList.add("has-dock");
            main.classList.toggle("has-strip", this.folded);
            main.append(this.dock);
            if (!this.onScroll) {
                // Only a hand on the page lets go of the end; the page's own moves (a figure drawing above) do not.
                // The message box is on that page too: pressing Send, or a key in the box, is not a hand on it.
                this.onHand = (e) => { if (!this.dock.contains(e.target)) this.hand = Date.now(); };
                this.onScroll = () => {
                    const m = this.ws.main;
                    if (m.scrollHeight - m.scrollTop - m.clientHeight < 80) { if (Date.now() > (this.away || 0)) this.sticky = true; }
                    else if (Date.now() - (this.hand || 0) < 600) this.sticky = false;
                };
            }
            main.addEventListener("scroll", this.onScroll, { passive: true });
            ["wheel", "touchmove", "pointerdown", "keydown"].forEach((kind) => main.addEventListener(kind, this.onHand, { passive: true }));
            if (this.grown) this.grown.disconnect();
            if (typeof ResizeObserver === "function") {
                this.grown = new ResizeObserver(() => this.keepInView());
                this.grown.observe(this.ws.column);
            }
            this.paintBox();
        }

        typed(e) {
            if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
                e.preventDefault();
                e.stopPropagation();
                this.send(this.input.value);
            } else if (e.key === "Tab" && !e.shiftKey && !e.altKey && !e.ctrlKey && !e.metaKey && !this.input.value && this.offered) {
                e.preventDefault();
                this.take();
            } else if (e.key === "/" && !this.input.value) {
                e.preventDefault();
                this.steps(this.slash);
            } else if (e.key === "Escape") {
                this.input.blur();
            }
        }

        /** What could come next, in grey in the empty box: the assistant's own suggestion when its answer was the last
         *  thing to happen, else the next analysis after the last step that finished. Only on the day it happened: a
         *  notebook opened later asks what to work on. */
        following() {
            const view = this.ws.view;
            const turn = this.lastTurn();
            if (!view || this.running || this.sending || this.queued || (turn && ["running", "paused"].includes(turn.state))) return null;
            const today = (at) => Boolean(at) && new Date(at * 1000).toDateString() === new Date().toDateString();
            const at = (c) => (c.run && c.run.status === "done" && c.run.finished_at) || 0;
            const done = this.cells().filter((c) => c.tool !== "prepare" && at(c)).sort((a, b) => at(b) - at(a));
            const last = done.length ? at(done[0]) : 0;
            const asks = this.usable() && this.canSend();
            // Execution mode takes orders: a research question is no example of one.
            const orders = this.executes();
            if (asks && !turn && !done.length) {
                const first = orders ? null : this.starters()[0];
                return first ? { text: first } : null;
            }
            if (asks && turn && turn.ended >= last && turn.decided !== "discarded") {
                if (!today(turn.ended) || turn.asks) return null;
                if (turn.next && !(orders && /\?\s*$/.test(turn.next))) return { text: turn.next };
            }
            if (!today(last)) return null;
            const has = (n) => this.cells().some((c) => window.ScimapCells.isNext(c, n));
            const a = view.availability || {};
            for (const cell of done) {
                const found = ((view.next_by_cell || {})[cell.id] || []).find((n) => n.ask && !has(n) && a[n.tool] && a[n.tool].enabled
                    && this.ws.tools[n.tool]);
                // Without the assistant the box takes an analysis by its name.
                const name = this.ws.tools[found && found.tool] && this.ws.tools[found.tool].name;
                if (found) return { text: orders ? "Run " + name : asks ? found.ask : name, tool: found.tool, params: found.params || {}, after: cell.id };
            }
            return null;
        }

        /** Whether it only runs what it is asked (Settings, Execution mode). */
        executes() {
            return this.usable() && Boolean(this.state.settings) && this.state.settings.work === "execution";
        }

        /** Questions to open a new notebook with, in its data's own words. */
        starters() {
            return (this.usable() && this.canSend() && this.state.starters) || [];
        }

        /** A starter question pressed: in the box, to send or to change. */
        ask(text) {
            this.fold(false);
            this.offered = { text };
            this.take();
        }

        /** Whether its last word was a question to the person. */
        askedBack() {
            const turn = this.lastTurn();
            return Boolean(turn && turn.state === "done" && turn.asks);
        }

        /** Tab: the suggestion becomes the message, to send or to change. */
        take() {
            if (!this.offered) return;
            this.input.value = this.offered.text;
            this.grow();
            this.paintSend();
            this.paintHint();
            this.input.focus();
            this.input.setSelectionRange(this.input.value.length, this.input.value.length);
        }

        /** Beside Research, the box is asked about the tab that is shown. */
        onResearch() {
            const q = this.ws.questions;
            return q && q.mode === "research" && !q.claim ? (q.tab === "ideas" ? "Ask for more ideas" : "Ask about these findings") : null;
        }

        /** The empty box's words. */
        paintHint() {
            this.offered = this.running_() || this.locked() ? null : this.following();
            const words = this.running_() ? this.run.hint() : this.offered ? this.offered.text : this.running ? "Add something while it works"
                : this.usable() ? (this.askedBack() ? "Write a reply" : this.executes() ? "What should it run? For example: cluster the cells and draw a UMAP"
                    : this.onResearch() || "What would you like to work on today?") : "Which analysis would you like to run?";
            if (this.input.placeholder !== words) this.input.placeholder = words;
            const shown = Boolean(this.offered) && !this.input.value;
            this.tab.hidden = !shown;
            this.box.classList.toggle("has-next", shown);
            if (shown) this.tab.setAttribute("aria-label", "Use the suggestion: " + words);
            this.input.setAttribute("aria-description", shown ? "Suggestion: " + words + ". Press Tab to use it." : "");
        }

        /** An analysis named in full, when the assistant cannot answer: its step, added. */
        named(text) {
            const name = text.toLowerCase();
            const next = this.offered || this.following();
            if (next && next.tool && next.text.toLowerCase() === name) return { tool: next.tool, params: next.params, after: next.after };
            const a = (this.ws.view || {}).availability || {};
            const tool = Object.values(this.ws.tools).find((t) => t.id !== "function" && String(t.name).toLowerCase() === name && (!a[t.id] || a[t.id].enabled !== false));
            return tool ? { tool: tool.id } : null;
        }

        grow() {
            this.input.style.height = "auto";
            this.input.style.height = Math.min(180, this.input.scrollHeight) + "px";
        }

        /** The step the next message is about: the one selected, unless the person let go of it. */
        about() {
            if (this.pointed !== undefined) return this.pointed;
            const id = this.ws.selectedId;
            return id && this.cell(id) && this.cell(id).tool !== "prepare" ? id : null;
        }

        /** The selection moved: the box is about that step again. */
        pointedAt() {
            this.pointed = undefined;
            this.paintChip();
        }

        paintChip() {
            if (!this.ws.view) return;
            const view = this.ws.questions ? this.ws.questions.mode : "steps";
            const id = view === "steps" ? this.about() : null;
            this.viewers.forEach((b) => {
                b.replaceChildren(h("span", null, this.ws.questions.name), icon("chevD", "xs"));
                b.setAttribute("aria-label", "Showing " + this.ws.questions.name + ". Choose what to show");
            });
            // Only a message about one step says what it is about: any other is about the whole notebook.
            this.chip.hidden = !id;
            if (!id) return;
            this.chip.setAttribute("data-tooltip", "The message is about this step");
            this.chip.replaceChildren(h("span.sm-as-chip-dot", { "aria-hidden": "true" }),
                h("span.sm-as-chip-name", null, String(this.number(id)).padStart(2, "0") + " " + this.stepName(id)),
                h("button.sm-as-chip-x", { type: "button", "aria-label": "Ask about the whole notebook instead",
                    onclick: () => { this.pointed = null; this.paintChip(); } }, icon("x", "xs")));
        }

        paintBox() {
            const settings = (this.state && this.state.settings) || { mode: "cowork" };
            const mode = MODES.find((m) => m[0] === settings.mode) || MODES[1];
            this.mode.hidden = !this.usable() || this.locked();
            this.mode.replaceChildren(icon("modes", "sm"), h("span", null, mode[2]));
            this.mode.setAttribute("aria-label", "How much it does by itself: " + mode[1]);
            this.mode.setAttribute("data-tooltip", mode[3]);
            this.paintHint();
            this.foot.hidden = !this.usable();
            this.foot.textContent = (this.state && this.state.disclosure) || "";
            this.brand.hidden = !this.usable();
            this.work.hidden = !this.executes() || this.locked();
            this.paintMoney();
            this.paintChip();
            this.paintSend();
            this.paintRing();
            this.paintNotice();
            this.paintStrip();
        }

        paintSend() {
            const stop = this.running && !this.input.value.trim() && !this.running_();
            const label = stop ? "Stop" : this.usable() && this.canSend() ? "Send" : "Find an analysis";
            this.go.setAttribute("aria-label", label);
            this.go.setAttribute("data-tooltip", label);
            this.go.hidden = this.locked();
            this.go.disabled = this.sending || (!stop && !this.input.value.trim());
            this.go.replaceChildren(icon(stop ? "stop" : this.usable() && this.canSend() ? "send" : "search", "sm"));
        }

        /** What the box says of credits, and with none, nothing to type in. */
        paintMoney() {
            const c = this.credits, locked = this.locked(), low = Boolean(c && c.state === "low" && this.usable());
            const had = this.top.contains(document.activeElement);
            this.box.classList.toggle("is-locked", locked);
            this.input.hidden = locked;
            this.money.hidden = !locked;
            this.top.hidden = !locked && !low;
            const said = JSON.stringify(locked || low ? [c.message, c.questions, c.action] : null);
            if (said === this.moneySaid) return;
            this.moneySaid = said;
            this.money.textContent = locked ? c.message : "";
            this.top.replaceChildren(...(!locked && !low ? [] : [
                low ? h("span.sm-as-low", { "data-tooltip": c.message }, c.questions ? "About " + n(c.questions) + (c.questions === 1 ? " question" : " questions") + " left" : "Credits low") : null,
                c.action ? this.link(c.action) : null].filter(Boolean)));
            if (had && !locked) this.input.focus({ preventScroll: true });
        }

        /** Whether the last message's work is held for an answer. */
        waiting() {
            const turn = this.lastTurn();
            return Boolean(turn && turn.items.some((i) => i.kind === "approval" && i.status === "pending"));
        }

        /** What it is doing now, in a few words. */
        doing() {
            const turn = this.lastTurn();
            const item = turn && turn.items[turn.items.length - 1];
            const open = item && item.kind === "work" ? item.calls.find((c) => c.ok === null && !c.step) : null;
            if (this.lost) return "Plexora is not answering. Trying again";
            if (this.stopping) return "Stopping…";
            if (this.waiting()) return "Waiting for you";
            if (turn && turn.retrying) {
                const left = Math.round(turn.retrying.until - Date.now() / 1000);
                return "The AI service is busy. Trying again" + (left > 4 ? " in " + window.ScimapDom.clock(left) : "");
            }
            if (turn && turn.reading) return "Checking the answer";
            if (turn && turn.doing && this.cell(turn.doing)) return "Running " + this.stepName(turn.doing);
            if (open) {
                return Talk.words(open.tool).replace(/^./, (c) => c.toUpperCase()).replace(/^Read /, "Reading ").replace(/^Looked /, "Looking ")
                    .replace(/^Searched /, "Searching ").replace(/^Ran /, "Running ").replace(/^Wrote /, "Writing ").replace(/^Changed /, "Changing ");
            }
            return item && item.live ? "Writing" : "Thinking";
        }

        /** While it works: what it is doing, for how long, and what was typed meanwhile. */
        paintStatus() {
            const turn = this.lastTurn();
            // A run says what it does in its own strip.
            this.status.hidden = !this.running || this.running_();
            this.box.classList.toggle("has-status", this.running && !this.running_());
            this.paintStrip();
            if (!this.running) return;
            const doing = this.doing();
            const seconds = Math.round((Date.now() - (this.since || Date.now())) / 1000);
            const made = turn ? turn.cells.length : 0;
            // By itself, with the page out of its way (scimapFocus.js): said first.
            const badge = this.ws.focus && this.ws.focus.badge();
            const parts = [h("span.sm-as-doing", null, h("span.sm-as-pulse", { "aria-hidden": "true" }), badge ? badge + " · " + doing : doing)];
            // The step it is on stands out while the page goes along with it.
            if (this.ws.focus) this.ws.focus.paint();
            if (made) parts.push(h("span", null, made + (made === 1 ? " step" : " steps")));
            if (seconds > 4) parts.push(h("span", null, window.ScimapDom.clock(seconds)));
            if (this.queued) {
                parts.push(h("span.sm-as-queued", null, "Next: " + this.queued), iconButton("x", "Take it back", () => {
                    this.input.value = this.queued;
                    this.queued = null;
                    this.grow();
                    this.paintStatus();
                    this.paintSend();
                }));
            }
            this.status.replaceChildren(...parts);
        }

        // -- credits ------------------------------------------------------------------------

        paintRing() {
            const c = this.credits;
            const tone = !c ? "" : c.state === "low" ? "is-low" : c.can_send || c.state === "never" ? "" : "is-out";
            this.ring.hidden = !c || !this.usable() || ["never", "no_access", "off", "unavailable"].includes(c.state);
            this.ring.className = "sm-as-ring " + tone;
            const share = c && typeof c.share === "number" ? c.share : 0;
            const fill = this.ring.querySelector(".sm-as-ring-fill");
            // A sliver stays visible for as long as there is any credit.
            fill.style.strokeDasharray = (c && c.credits ? Math.max(4, share * 100) : 0) + " 100";
            const label = c && c.state === "cap" ? "AI limit for this month reached" : this.known() ? n(c.credits) + " AI credits left" : "AI credits";
            this.ring.setAttribute("aria-label", label);
            this.ring.setAttribute("data-tooltip", label);
        }

        /** Whether the balance was read: offline, no number is said rather than 0. */
        known() {
            const c = this.credits;
            return Boolean(c && c.credits !== undefined && c.state !== "offline");
        }

        creditCard(anchor) {
            const c = this.credits || {};
            const days = c.days || [];
            const top = Math.max(1, ...days.map((d) => d.credits));
            const card = h("div.sm-as-credits", { role: "dialog", "aria-label": "AI credits" },
                h("div.sm-as-credits-head", null, h("strong", null, c.state === "cap" ? "Monthly limit reached" : this.known() ? n(c.credits) + " credits left" : "AI credits"),
                    c.questions ? h("span", null, "about " + n(c.questions) + (c.questions === 1 ? " question" : " questions")) : null),
                c.message ? h("p", null, c.message) : null,
                c.used !== undefined && this.known() && c.state !== "never" ? h("div.sm-as-credits-bar", { role: "img", "aria-label": Math.round((c.share || 0) * 100) + "% left" },
                    h("span", { style: { width: Math.round((c.share || 0) * 100) + "%" } })) : null,
                days.length > 1 ? h("div.sm-as-credits-days", { role: "img", "aria-label": "Credits used by day" },
                    days.slice(-30).map((d) => h("span", { style: { height: Math.max(6, d.credits / top * 100) + "%" }, "data-tooltip": d.day + ": " + n(d.credits) }))) : null,
                c.used !== undefined && this.known() && c.state !== "never" ? h("p.sm-as-credits-used", null, n(c.used) + " used in the last " + (c.days_counted || 30) + " days") : null,
                (c.recent || []).length ? h("ul", null, h("li.sm-as-credits-label", null, "In this notebook"),
                    c.recent.slice(0, 4).map((r) => h("li", null, h("span", null, r.title), h("span", null, n(r.credits))))) : null,
                h("div.sm-as-credits-foot", null, c.action || c.manage ? this.link(c.action || c.manage) : null,
                    h("span.sm-spacer"), button("Refresh", { kind: "quiet", class: "sm-btn-sm", onclick: () => {
                        this.readCredits(true).then(() => { if (card.isConnected) { window.ScimapUi.close(); this.creditCard(anchor); } });
                    } })));
            window.ScimapUi.float(anchor, card, { side: "up" });
        }

        link(action) {
            return h("a.sm-btn.sm-btn-sm", { href: action.url, target: "_blank", rel: "noopener" }, h("span", null, action.label), icon("external", "xs"));
        }

        /** Above the box, where there is no assistant to ask: the analyses the words name. */
        paintNotice() {
            const parts = [];
            if (this.suggested) {
                const s = this.suggested;
                parts.push(h("div.sm-as-notice-text", null, NAME + " is not available here.",
                    iconButton("x", "Close", () => { this.suggested = null; this.paintNotice(); })));
                if (s.found && s.found.length) {
                    parts.push(h("div.sm-as-notice-steps", null, h("span", null, "You can run these yourself:"),
                        s.found.slice(0, 3).map((f) => button(f.name, { class: "sm-btn-sm", title: f.purpose, onclick: () => this.addFound(f) }))));
                } else if (s.found) {
                    parts.push(h("div.sm-as-notice-steps", null, h("span", null, "No analysis matches those words."),
                        button("See every analysis", { class: "sm-btn-sm", onclick: () => this.ws.openLibrary() })));
                }
            }
            this.notice.hidden = !parts.length;
            this.notice.replaceChildren(...parts);
        }

        // -- its menus ----------------------------------------------------------------------

        addFound(f) {
            this.suggested = null;
            this.input.value = "";
            this.grow();
            this.paintBox();
            if (f.tool === "function") this.ws.addTool("function", { function: f.function }, null, { stage: false });
            else this.ws.pickTool(f.tool);
        }

        /** "/": every analysis by name, and SCIMAP Pro's other functions. */
        steps(anchor) {
            const a = this.ws.view.availability || {};
            const items = [];
            this.ws.catalog.forEach((group) => group.tools.forEach((t) => {
                if (t.id === "function" || (a[t.id] && a[t.id].enabled === false)) return;
                if (!items.some((i) => i.value === t.id)) items.push({ value: t.id, label: t.name });
            }));
            items.push({ value: "function", label: "SCIMAP Pro function…" });
            window.ScimapUi.pickList(anchor, { title: "Add a step", noun: "analyses", items, value: null, search: true, plain: true, onChange: (id) => {
                window.ScimapUi.close();
                if (id === "function") this.ws.addTool("function", {}, null, { stage: false });
                else this.ws.pickTool(id);
            } });
        }

        addMenu(anchor) {
            const items = [{ label: "Step…", icon: "plus", onSelect: () => this.steps(this.slash) }];
            if (this.ws.questions) items.push({ label: "Question…", icon: "question", onSelect: () => this.ws.questions.ask() });
            if (this.run) items.push({ label: "Research this…", icon: "flask", disabled: !this.canSend() || this.running_(), onSelect: () => this.run.open(this.input.value.trim()) });
            if (this.usable()) {
                items.push({ sep: true }, { label: "New conversation", icon: "pen", disabled: !this.conversation || this.running,
                    onSelect: () => this.choose(null) });
                const earlier = (this.state.conversations || []).filter((c) => c.id !== this.conversation).slice(0, 8);
                if (earlier.length) items.push({ label: "Earlier conversations", heading: true });
                earlier.forEach((c) => items.push({ label: c.title, icon: "history", disabled: this.running, onSelect: () => this.choose(c.id) }));
                if (this.conversation) {
                    items.push({ sep: true }, { label: "Delete this conversation", icon: "trash", danger: true, disabled: this.running,
                        onSelect: () => this.forget() });
                }
                // The list read at the boot misses conversations started since.
                this.api.state(this.id).then((s) => { this.state = s; }).catch(() => null);
            }
            this.ws.menu(anchor, items, { scroll: true });
        }

        forget() {
            const cid = this.conversation;
            this.ws.dialog((close) => [
                h("div.sm-dialog-head", null, h("div", null, h("h1", null, "Delete this conversation?"))),
                h("div.sm-dialog-body", null, h("p", null, "Its messages are deleted. The steps and summaries it added stay in the notebook.")),
                h("div.sm-dialog-foot", null, button("Cancel", { onclick: close }), button("Delete", { kind: "danger", onclick: async () => {
                    close();
                    try {
                        const said = await this.api.forget(this.id, cid);
                        this.state.conversations = said.conversations;
                    } catch (err) { this.ws.refusal(err); return; }
                    this.choose(null);
                } })),
            ], { alert: true, width: 420 });
        }

        modeMenu(anchor) {
            const now = this.state.settings.mode;
            const item = ([id, label, , what]) => ({ label, icon: id === now ? "check" : null, current: id === now, tip: what,
                onSelect: () => this.configure({ mode: id }) });
            this.ws.menu(anchor, [{ label: "Before it asks you", heading: true }, ...MODES.slice(0, 3).map(item), { sep: true }, item(MODES[3]),
                { sep: true }, { label: "Settings…", onSelect: () => this.settings() }]);
        }

        /** How to use it: one example, from the question to the answer. */
        howTo() {
            const part = (glyph, title, words, example) => h("section.sm-intro-part", null, h("span.sm-intro-glyph", { "aria-hidden": "true" }, icon(glyph, "sm")),
                h("div", null, h("strong", null, title), h("p", null, words), example));
            const step = (number, id) => h("span.sm-as-how-step", null, h("span", null, number), icon(this.ws.tools[id].icon, "sm"), this.ws.tools[id].name);
            this.ws.dialog((close) => {
                const go = button(this.locked() ? "Close" : "Try it", { kind: "primary", onclick: () => { close(); if (!this.locked()) this.tryIt(); } });
                go.setAttribute("data-autofocus", "");
                return [
                    h("div.sm-dialog-head.sm-intro-head", null, h("div", null, h("span.sm-intro-kicker", null, "How to use it"), h("h1", null, NAME)),
                        iconButton("x", "Close", close)),
                    h("div.sm-dialog-body.sm-intro-body", null,
                        part("pen", "Ask a question", "Write it as you would to a colleague.",
                            h("div.sm-as-how.is-asked", null, "Which cell types differ between responders and non-responders?")),
                        part("flask", "It runs the analysis", "Each analysis is a step in your notebook. Open, change or delete it like any other.",
                            h("div.sm-as-how.is-steps", null, step("04", "composition"), step("05", "compare"))),
                        part("check", "It answers from the results", "Each finding names the step it came from.",
                            h("div.sm-as-how", null, "CD8 T cells are more common in responders. ", h("span.sm-as-cite", null, "step 5")))),
                    h("div.sm-dialog-foot.sm-intro-foot", null, h("span.sm-foot-note", null, "An example, not your data."), go),
                ];
            }, { width: 520 });
        }

        /** From the example to the box: a question about this data where there is one, never over what is being written. */
        tryIt() {
            const first = this.starters()[0];
            if (first && !this.running && !this.input.value.trim()) this.ask(first);
            else { this.fold(false); this.input.focus(); }
        }

        /** The notebook's settings, on the assistant's own. */
        settings() { window.ScimapNotebookSettings.open(this.ws, "assistant"); }

        /** What one message may use, and what the assistant is always told in this notebook: the controls, and
         *  `read()` for what `configure` takes (scimapNotebookSettings.js shows and saves them). */
        settingsForm() {
            const s = this.state.settings;
            const ranges = this.state.ranges || {};
            const inputs = {};
            const field = (name, label, unit) => {
                const [low, high] = ranges[name] || [0, 100];
                inputs[name] = h("input.sm-input.is-number", { type: "number", min: low, max: high, value: String(s.limits[name] || (name === "credits" ? "" : 0)),
                    placeholder: name === "credits" ? "None" : null, "aria-label": label });
                return h("label.sm-as-limit", null, h("span", null, label), h("span.sm-as-limit-in", null, inputs[name], unit ? h("span", null, unit) : null));
            };
            const words = h("textarea.sm-input.sm-as-words", { rows: "4", maxlength: "4000", "aria-label": "Instructions",
                placeholder: "One sample is one patient. Batch 3 was stained again." });
            words.value = s.instructions || "";
            const look = this.state.lookups || {};
            const online = h("input", { type: "checkbox", checked: look.on || null, disabled: look.can_change ? null : true });
            const commands = h("input", { type: "checkbox", checked: s.commands || null });
            // A second model reads each conclusion (server review.py). Execution mode concludes nothing, so there it is off.
            const second = h("input", { type: "checkbox", checked: s.second_reading || null });
            let reads = second.checked;
            second.addEventListener("change", () => { reads = second.checked; });
            const secondRow = h("label.sm-as-online", null, second, h("span", null, h("strong", null, "Second reading")));
            // How it works, apart from how much it asks first: it thinks about what it runs, or it only runs.
            let work = s.work === "execution" ? "execution" : "intelligence";
            const ways = [["intelligence", "brain", "Intelligence mode", "Runs, interprets, and critically evaluates results.", "Default"],
                ["execution", "playCircle", "Execution mode", "Runs requested analyses without interpreting results. Uses fewer AI credits."]];
            const picks = ways.map(([key, glyph, name, says, badge]) => h("button.sm-as-way", { type: "button", role: "radio", "data-way": key,
                onclick: () => { work = key; mark(); } }, h("span.sm-as-way-icon", null, icon(glyph)),
            h("span.sm-as-way-text", null, h("strong", null, name, badge ? h("span.sm-as-way-badge", null, badge) : null), h("small", null, says)),
            h("span.sm-as-way-dot", { "aria-hidden": "true" })));
            const markWays = () => picks.forEach((node) => {
                const on = node.dataset.way === work;
                node.classList.toggle("is-on", on);
                node.setAttribute("aria-checked", on ? "true" : "false");
                // One stop for Tab; the arrows move between the two and choose.
                node.tabIndex = on ? 0 : -1;
            });
            const mark = () => {
                markWays();
                const runsOnly = work === "execution";
                second.disabled = runsOnly;
                second.checked = !runsOnly && reads;
                secondRow.dataset.tooltip = runsOnly ? "Not used in Execution mode." : "A second model checks each conclusion. Uses more AI credits.";
            };
            mark();
            const arrows = (e) => {
                const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
                if (!step) return;
                e.preventDefault();
                const to = picks[(picks.findIndex((node) => node.dataset.way === work) + step + picks.length) % picks.length];
                work = to.dataset.way;
                mark();
                to.focus();
            };
            return {
                nodes: [h("div.sm-as-ways", { role: "radiogroup", "aria-label": "How it works", onkeydown: arrows }, picks),
                    h("strong.sm-as-set-title", { "data-tooltip": "For this notebook" }, "One message may use"),
                    h("div.sm-as-limits", null, field("steps", "Steps"), field("plots", "Open plots"), field("minutes", "Time", "min"), field("credits", "Credits")),
                    h("strong.sm-as-set-title", null, "Always keep in mind"), words,
                    // What each switch does is on hover: no second line under it.
                    h("label.sm-as-online", { "data-tooltip": look.can_change || look.on ? "Papers, markers and web pages, for every notebook. Search words are sent, never your data."
                        : (look.why || "Not available") + "." }, online, h("span", null, h("strong", null, "Look things up online"))),
                    secondRow,
                    this.state.can_command ? h("label.sm-as-online", { "data-tooltip": "Commands and files, for this notebook. It asks before anything risky. Commands cannot be undone." },
                        commands, h("span", null, h("strong", null, "Use this computer"))) : null].filter(Boolean),
                read: () => {
                    const limits = {};
                    Object.entries(inputs).forEach(([k, node]) => { limits[k] = Number(node.value) || 0; });
                    return { work, limits, instructions: words.value, commands: commands.checked, second_reading: reads, ...(online.checked !== Boolean(look.on) ? { lookups: online.checked } : {}) };
                },
            };
        }
    }

    /** The workspace drew its shell: the assistant that belongs to it. */
    function attach(ws) {
        if (!ws.assistant) {
            ws.assistant = new Assistant(ws);
            ws.assistant.load();
        }
        ws.assistant.mount(ws.main);
        return ws.assistant;
    }

    /** The notebook menu's row: the message box, or its strip. */
    function menuItem(ws) {
        const folded = ws.assistant.folded;
        return { label: (folded ? "Show " : "Hide ") + NAME, icon: folded ? "eye" : "eyeOff",
            onSelect: () => ws.assistant.fold(!folded, { chosen: true }) };
    }

    /** Who added a step, in its head: a way back to the message it was added for. */
    function mark(cell, ctx) {
        const by = cell.by;
        if (!by || by.kind !== "assistant") return null;
        return h("button.sm-as-mark", { type: "button", "aria-label": "Added by " + NAME + ". Show the message",
            "data-tooltip": "Added by " + NAME + ". Change, run or delete it like any step.",
            onclick: (e) => { e.stopPropagation(); if (ctx.ws && ctx.ws.assistant) ctx.ws.assistant.goToTurn(by); } },
        window.ScimapIcons.intelligence(), h("span", null, "AI"));
    }

    /** The notebook a step's result was taken over from (server elsewhere.py), in its head. */
    function source(cell) {
        const run = cell.run && cell.run.status !== "done" && cell.run.previous ? cell.run.previous : cell.run;
        const from = run && run.adopted;
        if (!from || !from.notebook) return null;
        return h("span.sm-as-from", { "data-tooltip": "Made in " + from.notebook + " on the same data, with the same settings. Nothing was run again." },
            "From " + from.notebook);
    }

    return { attach, menuItem, mark, source };
})();
