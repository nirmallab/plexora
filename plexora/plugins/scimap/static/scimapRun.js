// A run (server/runs.py): the assistant works an objective by itself within a budget.
//
// Two things on the page: the "Research this" sheet that starts one, and a strip at
// the top of the message box that says what it is doing, how much of the budget is
// used, and what can be done now (Pause, Undo a steer, Add credits, Finish). While a
// run is on, what is typed in the box steers it: it becomes the next move.
window.ScimapRun = (function () {
    "use strict";
    const { h, icon, button, iconButton } = window.ScimapDom;
    const API = window.ScimapApi;
    const POLL_MS = 1500;
    const ADD = 10;
    const SEEN = "scimap.run.seen";

    // How a background job was cut short.
    const ENDED = { by_person: "you stopped it", gave_way: "stopped for your message", closed: "stopped when Plexora closed",
        asks_first: "stopped, this notebook now asks before each step" };

    const n = (v) => Math.round(Number(v) || 0).toLocaleString("en-US");
    const many = (k, one, more) => k + " " + (k === 1 ? one : more || one + "s");

    class Run {
        constructor(assistant) {
            this.a = assistant;
            this.ws = assistant.ws;
            this.run = null;
            this.timer = 0;
            this.bar = h("div.sm-r-bar", { hidden: true, role: "status" });
            assistant.box.prepend(this.bar);
            this.read();
        }

        get id() { return this.ws.notebookId; }

        destroy() {
            this.gone = true;
            clearTimeout(this.timer);
            this.bar.remove();
        }

        active() { return Boolean(this.run && ["working", "waiting", "paused"].includes(this.run.state)); }

        /** What is typed steers it. A background job is not steered: a message ends it and is answered. */
        steers() { return this.active() && !this.run.job; }

        /** The box's empty words while a run is on. */
        hint() { return this.steers() ? "Steer it: say what to do next" : null; }

        async read() {
            clearTimeout(this.timer);
            if (this.gone) return;
            try {
                this.run = (await API.assistant.run(this.id)).run;
            } catch (err) {
                if (this.gone) return;
                // Out of reach for now: the run is as it was last seen, and looked for again.
                if (this.active()) this.timer = setTimeout(() => this.read(), 4 * POLL_MS);
                return;
            }
            if (this.gone) return;
            this.paint();
            const r = this.run;
            if (r && window.ScimapTasks) window.ScimapTasks.paintChip(this.ws, r.tasks || 0);
            // The moves are turns of the run's own conversation: the page shows it, and follows each move as it starts.
            // A background job's stays out of the person's way.
            if (r && !r.job && r.conversation && (this.active() || this.started === r.id)) {
                if (this.a.conversation !== r.conversation) this.a.followOn(r.conversation);
                else if (r.move && !this.a.running) { this.a.setRunning(true); this.a.follow(r.conversation, this.a.after || 0); }
            }
            if (r && (this.active() || r.alive)) this.timer = setTimeout(() => this.read(), POLL_MS);
            // It ended: what it found is read again where it is shown.
            else if (this.was && this.was !== (r && r.state) && this.ws.questions) this.ws.questions.changed();
            this.was = r && r.state;
        }

        async say(body) {
            try {
                this.run = (await API.assistant.sayRun(this.id, body)).run;
            } catch (err) { this.ws.refusal(err); return; }
            this.paint();
            this.read();
        }

        steer(text) {
            this.a.input.value = "";
            this.a.grow();
            this.a.paintSend();
            return this.say({ do: "steer", text });
        }

        // -- the strip ---------------------------------------------------------------------

        words() {
            const r = this.run;
            const open = r.open;
            if (r.state === "working") return r.steer ? ["run", "Next: " + r.steer.text] : ["run", r.move || "Choosing the next move"];
            if (r.state === "waiting") return ["idle", "Everything left waits for you"];
            if (r.state === "paused" && r.ended === "page_closed") return ["idle", "Paused when its page closed"];
            if (r.state === "paused") return ["idle", r.alive ? "Pausing after this move" : r.steer ? "Paused. Next: " + r.steer.text : "Paused" + (open ? ". " + many(open, "question") + " still open" : "")];
            if (r.state === "spent" && r.job) return ["idle", "Background job: budget used" + (open ? ". " + many(open, "question") + " open" : "")];
            if (r.state === "spent") return ["idle", "Stopped at the budget. " + (open ? many(open, "question") + " still open" : "Every question settled")];
            if (r.job && ENDED[r.ended]) return ["idle", "Background job: " + ENDED[r.ended]];
            if (r.ended === "error") return ["warn", "Stopped: " + (r.error || "something went wrong")];
            const tail = r.settled ? many(r.settled, "question") + " settled" + (open ? ", " + open + " open" : "") : open ? "nothing settled yet, " + open + " open" : "";
            if (r.ended === "as_far") return ["done", "Finished: as far as this data goes" + (open ? ". " + many(open, "question") + " open" : "")];
            if (r.ended === "no_progress") return ["done", "Stopped: nothing new in the last moves" + (open ? ". " + many(open, "question") + " open" : "")];
            return ["done", "Finished" + (tail ? ": " + tail : "")];
        }

        actions() {
            const r = this.run;
            const out = [];
            if (["working", "paused"].includes(r.state) && r.steer) out.push(button("Undo", { kind: "quiet", onclick: () => this.say({ do: "undo" }) }));
            if (r.job && r.state === "working") out.push(button("Stop", { icon: "stop", onclick: () => this.say({ do: "finish" }) }));
            else if (r.state === "working" || (r.state === "waiting")) out.push(button("Pause", { icon: "pause", onclick: () => this.say({ do: "pause" }) }));
            if (r.state === "waiting" && r.ended === "tasks" && !r.tasks) out.push(button("Go on", { kind: "primary", onclick: () => this.say({ do: "resume" }) }));
            else if (r.state === "waiting" && r.ended === "tasks") out.unshift(button("See " + many(r.tasks || 0, "task"), { kind: "primary", onclick: () => window.ScimapTasks && window.ScimapTasks.open(this.ws) }));
            else if (r.state === "waiting") out.unshift(button("See what it asks", { kind: "primary", onclick: () => this.a.toAsk() }));
            if (r.state === "paused" && !r.alive) out.push(button("Finish", { kind: "quiet", onclick: () => this.say({ do: "finish" }) }), button("Go on", { kind: "primary", onclick: () => this.say({ do: "resume" }) }));
            if (r.state === "spent") out.push(button("Finish", { kind: "quiet", onclick: () => this.say({ do: "finish" }) }), button("Add " + ADD, { kind: "primary", onclick: () => this.say({ do: "add", credits: ADD }) }));
            if (r.state === "finished") {
                out.push(button("What changed", { kind: "primary", onclick: () => this.ws.questions && this.ws.questions.show("research") }),
                    iconButton("x", "Close", () => { remember(r.id); this.paint(); }, "sm-r-x"));
            }
            return out;
        }

        paint() {
            const r = this.run;
            const shown = Boolean(r) && (this.active() || !seen(r.id));
            this.bar.hidden = !shown;
            this.a.box.classList.toggle("has-run", shown);
            this.a.paintHint();
            if (!shown) return;
            const [tone, words] = this.words();
            const share = Math.min(1, (r.used || 0) / Math.max(1, r.budget));
            // A first move can cost more than the whole budget: say so, not "35 of 10".
            const spent = (r.used || 0) > r.budget ? n(r.used) + " credits, " + n(r.budget) + " budgeted"
                : n(r.used) + " of " + n(r.budget) + " credits";
            this.bar.setAttribute("data-state", r.state);
            this.bar.replaceChildren(h("span.sm-r-dot.is-" + tone, { "aria-hidden": "true" }),
                h("span.sm-r-words", { "data-tooltip": r.objective }, words),
                h("span.sm-r-budget", { "aria-label": spent + " used", "data-tooltip": "What this work used of the most it may use" },
                    h("span.sm-r-meter", { "aria-hidden": "true" }, h("span", { style: { width: Math.round(share * 100) + "%" } })),
                    h("span", null, spent)),
                ...this.actions());
        }

        // -- the sheet ---------------------------------------------------------------------

        async open(objective) {
            let offer;
            try {
                offer = (await API.assistant.offer(this.id)).offer;
            } catch (err) { this.ws.refusal(err); return; }
            const aim = h("textarea.sm-input.sm-r-aim", { rows: "2", maxlength: "500", "aria-label": "Objective", "data-autofocus": "1",
                placeholder: "Why do some patients respond to treatment and others not?" });
            aim.value = objective || offer.objective || "";
            const boxes = offer.questions.map((q) => {
                const box = h("input", { type: "checkbox", disabled: !q.can });
                box.checked = q.can && q.on;
                return { q, box };
            });
            const extra = h("input.sm-input", { type: "text", maxlength: "300", "aria-label": "A question to work on",
                placeholder: boxes.length ? "Another question" : "Do B cells sit next to CD4 T cells more in responders?" });
            const credits = offer.credits;
            let budget = offer.budgets.includes(25) ? 25 : offer.budgets[0];
            const other = h("input.sm-input.is-number.sm-r-other", { type: "number", min: "1", max: "2000", hidden: true, "aria-label": "Credits" });
            const seg = h("div.sm-r-seg", { role: "radiogroup", "aria-label": "Budget" });
            const paintSeg = () => seg.replaceChildren(...offer.budgets.map((b) => h("button", { type: "button", role: "radio", "aria-checked": String(budget === b && other.hidden),
                disabled: credits !== null && credits < b, onclick: () => { budget = b; other.hidden = true; paintSeg(); } }, String(b))),
            h("button", { type: "button", role: "radio", "aria-checked": String(!other.hidden), onclick: () => { other.hidden = false; other.focus(); paintSeg(); } }, "Other"));
            paintSeg();
            const held = this.setAside(offer.set_aside);
            this.ws.dialog((close) => {
                const start = async () => {
                    const chosen = boxes.filter((b) => b.box.checked).map((b) => b.q.id);
                    const asked = extra.value.trim() ? [extra.value.trim()] : [];
                    if (!chosen.length && !asked.length) {
                        // An objective with no question ticked is the question.
                        if (!aim.value.trim()) { aim.focus(); return; }
                        asked.push(aim.value.trim());
                    }
                    // Questions alone are enough: the first says what the run is for.
                    const goal = aim.value.trim() || (boxes.find((b) => b.box.checked) || { q: { text: asked[0] } }).q.text;
                    const spend = other.hidden ? budget : parseInt(other.value, 10);
                    if (!spend) { other.focus(); return; }
                    try {
                        // Patients set aside, or brought back: the person's decision, kept before the run looks at anything.
                        if (held && held.changed()) await API.assistant.sayRun(this.id, held.body());
                        this.run = (await API.assistant.sayRun(this.id, { do: "start", objective: goal, questions: chosen, new: asked, budget: spend })).run;
                    } catch (err) { this.ws.refusal(err); return; }
                    close();
                    if (window.ScimapJobs) window.ScimapJobs.dismiss(this.a);
                    this.started = this.run.id;
                    if (this.ws.questions && this.ws.questions.mode !== "steps") this.ws.questions.show("steps");
                    this.a.fold(false);
                    this.paint();
                    this.read();
                };
                return [h("div.sm-dialog-head", null, h("div", null, h("h1", null, "Research this")), iconButton("x", "Close", close)),
                    h("div.sm-dialog-body.sm-r-sheet", null,
                        h("label", null, h("span.sm-r-label", null, "Objective"), aim),
                        h("div", null, h("span.sm-r-label", null, "Questions"),
                            h("div.sm-r-questions", null, boxes.map(({ q, box }) => h("label.sm-r-q" + (q.can ? "" : ".is-off"), null, box,
                                h("span", null, q.text, q.why ? h("small", null, q.why) : null))), extra)),
                        held ? held.node : null,
                        h("div", null, h("span.sm-r-label", null, "It asks you first"),
                            h("p.sm-r-note", null, "Before changing your files, downloading more than 2 GB, or stating a difference between patient groups.")),
                        h("div.sm-r-spend", null, h("div", null, h("span.sm-r-label", null, "Budget"),
                            h("small", null, credits === null ? "Credits" : "Credits. You have " + n(credits) + ".")), h("span.sm-spacer"), seg, other)),
                    h("div.sm-dialog-foot", null, button("Cancel", { onclick: close }), button("Start", { kind: "primary", onclick: start }))];
            }, { width: 600 });
        }
    }

    /** Patients set aside for confirmation (server/holdout.py `offer`): the sheet's section, its choice, and what to
     *  send when Start is pressed. Null when the offer could not be read. */
    Run.prototype.setAside = function (said) {
        if (!said) return null;
        const head = h("span.sm-r-label", { "data-tooltip": "A find nobody wrote down first stays a trend until a test written down first "
            + "confirms it in patients that did not suggest it. Set-aside patients stay out of every look until then." },
        "Patients set aside for confirmation");
        if (!said.can) {
            return { changed: () => false, body: () => null, node: h("div.sm-r-held", null, head, h("p.sm-r-note", null, said.why || "Not offered for this cohort.")) };
        }
        const kept = said.held_per_group || {};
        const groups = Object.keys(kept);
        const out = groups.reduce((sum, g) => sum + (Number(kept[g]) || 0), 0);
        const all = said.on ? null : groups.reduce((sum, g) => sum + (Number((said.per_group || {})[g]) || 0), 0);
        const by = groups.map((g) => kept[g] + " from " + g).join(" and ");
        let on = Boolean(said.on);
        const option = (value, title, tip) => {
            const input = h("input", { type: "radio", name: "sm-r-held", onchange: () => { on = value; paint(); } });
            input.checked = on === value;
            return { input, node: h("label.sm-r-opt", { "data-tooltip": tip }, input, h("span", null, title)) };
        };
        const set = option(true, all ? "Set aside " + out + " of " + all + " patients" : "Set aside " + out + " patients",
            by + ", chosen by a fixed seed. Saved as your decision.");
        const every = option(false, "Look at every patient", "Finds nobody wrote down first stay trends.");
        const paint = () => [set, every].forEach((o) => o.node.classList.toggle("is-on", o.input.checked));
        paint();
        return { changed: () => on !== Boolean(said.on),
            body: () => ({ do: "set_aside", on, group_by: said.group_by }),
            node: h("div.sm-r-held", null, head,
                h("div.sm-r-opts", { role: "radiogroup", "aria-label": "Patients set aside for confirmation" }, set.node, every.node)) };
    };

    function seen(id) {
        try { return window.localStorage.getItem(SEEN) === id; } catch (err) { return false; }
    }

    function remember(id) {
        try { window.localStorage.setItem(SEEN, id); } catch (err) { /* this visit only */ }
    }

    return { Run };
})();
