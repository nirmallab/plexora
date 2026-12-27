// What the notebook asks, and what the data says about it: the Findings,
// Questions and Map views beside the steps.
//
// Findings is what the finished steps found, whoever ran them. The questions
// of a conversation are written down by themselves (server/asked.py).
// A question holds hypotheses; a hypothesis holds one test, declared before it
// is run. The steps are the notebook's, and what is said about a hypothesis
// is worked out from them as they are now (server/questions.py): run a step
// again and its hypotheses are judged again. A person writes and tests here
// with no assistant; the assistant reads and writes the same questions.
window.ScimapQuestions = (function () {
    "use strict";
    const { h, icon, button, iconButton } = window.ScimapDom;

    const VIEWS = [["steps", "Steps"], ["findings", "Findings"], ["questions", "Questions"], ["map", "Map"]];
    // No verdict on the data as it is now.
    const UNDECIDED = ["untested", "running", "outdated"];
    const FILTERS = [["all", "All"], ["answered", "Answered"], ["open", "Open"], ["outdated", "Out of date"]];
    const STATES = { answered: ["Answered", "good"], open: ["Open", "plain"], outdated: ["Out of date", "warn"] };
    const stateOf = (q) => (q.status !== "open" ? STATES[q.status] || STATES.open : q.trend ? ["Trend", "plain"] : q.few ? ["Too few samples", "warn"] : STATES.open);

    // How far a finding carries, strongest first.
    const STRENGTHS = [["tested", "Tested across samples"], ["trend", "Trends", "Too few samples to test"],
        ["described", "Described", "What these samples look like"]];

    const badge = (word, tone) => h("span.sm-q-badge.is-" + (tone || "plain"), null, word);

    class Questions {
        constructor(ws) {
            this.ws = ws;
            this.mode = "steps";
            this.filter = "all";
            this.ledger = null;
            this.claim = null;      // the hypothesis whose page is open
            this.draft = null;      // the question being written
            this.changes = null;    // what a run changed: {cell, rows}
            this.changesNode = null;
            this.load();
        }

        get id() { return this.ws.notebookId; }
        all() { return (this.ledger && this.ledger.questions) || []; }
        find(id) {
            for (const q of this.all()) {
                const found = q.hypotheses.find((x) => x.id === id);
                if (found) return { q, h: found };
            }
            return null;
        }

        /** Steps | Findings | Questions | Map, in the notebook's title row. */
        tabs() {
            this.switch = window.ScimapUi.segmented({ label: "Show", fit: true, className: "sm-q-tabs", value: this.mode,
                choices: VIEWS.map(([value, label]) => ({ value, label })), onChange: (v) => this.show(v) });
            return this.switch.node;
        }

        show(mode, claim) {
            this.mode = mode;
            this.claim = claim || null;
            if (this.switch) this.switch.set(mode);
            this.ws.column.dataset.show = mode;
            if (mode !== "steps") this.load();
            this.paint();
            if (this.ws.main) this.ws.main.scrollTop = 0;
            if (this.ws.assistant) this.ws.assistant.paintChip();
            if (this.ws.follow) this.ws.follow.sync();
        }

        /** The steps were drawn again: read the questions again when a run ended, and stand in the column. */
        sync() {
            const column = this.ws.column;
            column.dataset.show = this.mode;
            const cells = this.ws.view.notebook.cells;
            const key = JSON.stringify(cells.map((c) => [c.id, c.state, c.run && c.run.run_id]));
            if (this.seen !== undefined && key !== this.seen && (this.mode !== "steps" || this.all().length)) this.changed();
            this.seen = key;
            if (this.page && !column.contains(this.page)) column.append(this.page);
        }

        changed() {
            clearTimeout(this.soon);
            this.soon = setTimeout(() => this.load(), 250);
        }

        async load() {
            const mine = this.asking = (this.asking || 0) + 1;
            let said;
            try {
                said = (await window.ScimapApi.questions(this.id, { forms: this.mode === "questions", map: this.mode === "map", findings: this.mode === "findings" })).ledger;
            } catch (err) {
                this.failed = err.message;
                if (this.mode !== "steps") this.paint();
                return;
            }
            if (this.ws.destroyed || mine !== this.asking) return;
            this.failed = null;
            this.take(said);
        }

        /** A fresh ledger, and what it changed about the hypotheses a run just reached. */
        take(said) {
            const before = this.ledger;
            if (before && !said.forms) said.forms = before.forms;
            if (before && !said.findings) said.findings = before.findings;
            this.ledger = said;
            if (before) {
                const was = new Map();
                before.questions.forEach((q) => q.hypotheses.forEach((x) => was.set(x.id, x)));
                const rows = [];
                said.questions.forEach((q) => q.hypotheses.forEach((x) => {
                    const old = was.get(x.id);
                    if (!old || old.status === x.status || UNDECIDED.includes(x.status)) return;
                    // Only a verdict that had been given can change: a first test is news where it was started. One
                    // that went out of date on the way is told from what it said before.
                    const from = UNDECIDED.includes(old.status)
                        ? (this.prior && this.prior.get(x.id)) || (old.status === "outdated" ? old : null) : old;
                    if (!from || from.status === x.status) return;
                    rows.push({ id: x.id, text: x.text, from, to: x });
                }));
                if (!this.prior) this.prior = new Map();
                said.questions.forEach((q) => q.hypotheses.forEach((x) => { if (!UNDECIDED.includes(x.status)) this.prior.set(x.id, x); }));
                if (rows.length) {
                    const step = rows[0].to.steps[rows[0].to.steps.length - 1];
                    this.changes = { cell: step ? step.cell_id : null, rows };
                    this.changesNode = null;
                    if (this.mode === "steps" && this.ws.column) this.ws.paintColumn();
                }
            } else {
                this.prior = new Map();
                said.questions.forEach((q) => q.hypotheses.forEach((x) => { if (!UNDECIDED.includes(x.status)) this.prior.set(x.id, x); }));
            }
            if (this.mode !== "steps") this.paint();
            this.ws.paintOverview();
        }

        /** Under the step whose run it was: the hypotheses that read differently now. */
        changesAfter(cellId, anchor) {
            const c = this.changes;
            if (!c || c.cell !== cellId) return anchor;
            if (!this.changesNode) {
                this.changesNode = h("section.sm-q-changes", { "aria-label": "What this changed" },
                    h("div.sm-q-card-head", null, icon("question"), h("h3", null, "What this changed"), h("span.sm-spacer"),
                        iconButton("x", "Close", () => { this.changes = null; this.changesNode.remove(); this.changesNode = null; })),
                    c.rows.map((r) => h("button.sm-q-change", { type: "button", onclick: () => this.show("questions", r.id) },
                        h("span.sm-q-change-text", null, r.text), badge(r.from.word, r.from.tone), icon("chevR", "xs"), badge(r.to.word, r.to.tone))));
            }
            if (anchor.nextSibling !== this.changesNode) anchor.after(this.changesNode);
            return this.changesNode;
        }

        /** What is settled, for the plot sidebar's Found so far. */
        found() {
            const out = [];
            this.all().forEach((q) => q.hypotheses.forEach((x) => {
                if (["supported", "against"].includes(x.status) && x.role === "main") {
                    out.push({ text: x.text, word: x.word, go: () => this.show("questions", x.id) });
                }
            }));
            return out.slice(0, 3);
        }

        // -- the page -------------------------------------------------------------------------

        paint() {
            if (!this.ws.column) return;
            if (this.mode === "steps") {
                if (this.page) { this.page.remove(); this.page = null; }
                return;
            }
            const page = h("div.sm-q-page", null, this.failed && !this.ledger ? h("p.sm-q-none", { role: "alert" }, this.failed)
                : !this.ledger || (this.mode === "findings" && !this.ledger.findings) ? h("p.sm-q-none", null, "Reading the notebook…")
                    : this.mode === "findings" ? this.findings()
                    : this.mode === "map" ? this.map() : this.claim && this.find(this.claim) ? this.claimPage(this.find(this.claim)) : this.list());
            // A field being typed in keeps its text and caret through a refresh.
            const at = document.activeElement;
            const kept = this.page && this.page.contains(at) && at.dataset.keep ? { keep: at.dataset.keep, from: at.selectionStart, to: at.selectionEnd } : null;
            if (this.page && this.page.isConnected) this.page.replaceWith(page);
            else this.ws.column.append(page);
            this.page = page;
            if (kept) {
                const again = page.querySelector('[data-keep="' + kept.keep + '"]');
                if (again) { again.focus(); if (again.setSelectionRange && kept.from !== null) again.setSelectionRange(kept.from, kept.to); }
            }
            if (this.mode === "map") this.wire();
        }

        // -- what was found -------------------------------------------------------------------

        findings() {
            const all = this.ledger.findings;
            if (!all.length) {
                return h("div.sm-empty.sm-q-empty", null, h("div", null, h("h2", null, "Nothing found yet"),
                    h("p", null, "What each finished step found shows here.")));
            }
            return STRENGTHS.map(([id, label, note]) => {
                const rows = all.filter((f) => f.strength === id);
                return rows.length ? h("section.sm-q-card", { "data-strength": id },
                    h("div.sm-q-card-head", null, h("h3", null, label), note ? h("span.sm-q-note", null, note) : null),
                    rows.map((f) => this.finding(f))) : null;
            });
        }

        finding(f) {
            return h("div.sm-q-found", null,
                h("button.sm-q-found-go", { type: "button", "data-tooltip": "Open the step", onclick: () => this.openStep(f.cell_id) },
                    h("span.sm-q-found-num", null, String(f.number).padStart(2, "0")),
                    h("span.sm-q-found-text", null, h("strong", null, f.strong), f.rest),
                    f.outdated ? badge("Out of date", "warn") : null,
                    f.over ? h("span.sm-q-row-n", null, f.over) : null),
                f.hypotheses.map((x) => h("button.sm-q-found-claim", { type: "button", onclick: () => this.show("questions", x.id) },
                    h("span", null, x.text), badge(x.word, x.tone))),
                f.hypotheses.length ? null : f.questions.map((q) => h("button.sm-q-found-claim", { type: "button", onclick: () => this.show("questions") },
                    h("span", null, q.text))));
        }

        /** The assistant's answer to a question, and the steps it stands on. */
        answer(q) {
            const a = q.answer;
            if (!a) return null;
            const said = a.text.split("\n\n");
            const last = said.pop();
            return [said.map((p) => h("p.sm-q-answer", null, p)), h("p.sm-q-answer", null, last, a.steps.map((s) => [" ", h("button.sm-as-cite", { type: "button",
                "data-tooltip": s.name + (s.outdated ? " · out of date" : ""), onclick: () => this.openStep(s.cell_id) }, "step " + s.number)]))];
        }

        list() {
            const counts = (this.ledger && this.ledger.counts) || {};
            const all = this.all();
            if (!all.length && !this.draft) {
                return h("div.sm-empty.sm-q-empty", null, h("div", null, h("h2", null, "What should this notebook answer?"),
                    h("p", null, "Write the question, what you expect and what else could explain it. Then choose the test, before it is run.")),
                h("div.sm-as-actions", null, button("New question", { kind: "primary", icon: "plus", onclick: () => this.ask() })));
            }
            const shown = this.filter === "all" ? all : all.filter((q) => q.status === this.filter);
            return [
                h("div.sm-q-bar", null, all.length > 1 ? FILTERS.filter(([id]) => id === "all" || counts[id] || id === this.filter).map(([id, label]) =>
                    h("button.sm-q-pill", { type: "button", "aria-pressed": String(this.filter === id), onclick: () => { this.filter = id; this.paint(); } },
                        label + " " + (counts[id] || 0))) : null,
                h("span.sm-spacer"), this.draft ? null : button("New question", { icon: "plus", onclick: () => this.ask() })),
                this.ledger.why ? h("p.sm-q-none", null, this.ledger.why) : null,
                this.draft ? this.composer() : null,
                shown.map((q) => this.question(q)),
            ];
        }

        question(q) {
            const [word, tone] = stateOf(q);
            return h("section.sm-q-card", { "data-question": q.id },
                h("div.sm-q-card-head", null, h("h3", null, q.text), h("span.sm-q-state.is-" + tone, null, word),
                    iconButton("dots", "Question menu", (e) => this.questionMenu(e.currentTarget, q))),
                this.answer(q),
                q.hypotheses.map((x) => h("button.sm-q-row", { type: "button", onclick: () => this.show("questions", x.id) }, icon("chevR", "xs"),
                    h("span.sm-q-row-text", null, x.text, x.role === "rival" ? h("span.sm-q-role", null, "Rival") : null),
                    x.effect && x.effect.n ? h("span.sm-q-row-n", null, x.effect.n + " " + x.effect.unit + (x.effect.n === 1 ? "" : "s")) : null,
                    x.held ? badge("Challenged", "warn") : badge(x.word, x.tone))),
                q.next ? h("div.sm-q-next", null, h("span", null, "Next"), h("span.sm-q-next-text", null, this.nextWords(q)), h("span.sm-spacer"),
                    button(q.next.label, { class: "sm-btn-sm", onclick: () => this.doNext(q) })) : null);
        }

        nextWords(q) {
            const x = q.next.hypothesis ? q.hypotheses.find((y) => y.id === q.next.hypothesis) : null;
            if (q.next.do === "test") return x && x.expects ? x.expects + "." : "Run the declared test.";
            if (q.next.do === "declare") return x ? "“" + x.text + "” has no test yet." : "Choose a test.";
            return q.hypotheses.length ? "What else could explain it?" : "What do you expect to see?";
        }

        doNext(q) {
            if (q.next.do === "test") this.test(q.next.hypothesis);
            else if (q.next.do === "declare") this.show("questions", q.next.hypothesis);
            else this.write(q.id, q.hypotheses.length ? "rival" : "main");
        }

        questionMenu(anchor, q) {
            this.ws.menu(anchor, [
                { label: "Add a hypothesis", icon: "plus", onSelect: () => this.write(q.id, q.hypotheses.length ? "rival" : "main") },
                { label: "Edit the question", icon: "rename", onSelect: () => this.edit({ question: q.id }, q.text, "Question") },
                q.state === "closed" ? { label: "Reopen", icon: "undo", onSelect: () => this.say({ kind: "reopen", question: q.id }) }
                    : { label: "Mark as answered", icon: "check", onSelect: () => this.say({ kind: "close", question: q.id }) },
                q.answer && q.answer.conversation && this.ws.assistant ? { label: "Show in the conversation", icon: "assistant",
                    onSelect: () => { this.show("steps"); this.ws.assistant.goToTurn(q.answer); } } : null,
                { sep: true },
                { label: "Remove", icon: "trash", danger: true, onSelect: () => this.say({ kind: "remove", question: q.id }) },
            ].filter(Boolean));
        }

        async say(body) {
            try {
                const said = await window.ScimapApi.sayQuestion(this.id, body);
                this.take(said.ledger);
                return said.made;
            } catch (err) {
                this.ws.refusal(err);
                return null;
            }
        }

        async test(hypothesis) {
            try {
                await window.ScimapApi.testQuestion(this.id, hypothesis);
            } catch (err) { this.ws.refusal(err); return; }
            // Its steps join the queue on the server: the page looks until they show.
            for (let i = 0; i < 12; i += 1) {
                await new Promise((done) => setTimeout(done, 350));
                if (this.ws.destroyed) return;
                const before = this.ws.view.notebook.cells.length;
                try { this.ws.apply((await window.ScimapApi.view(this.id)).view); } catch (err) { continue; }
                await this.load();
                const now = this.find(hypothesis);
                if (this.ws.busy() || this.ws.view.notebook.cells.length !== before || (now && !["untested", "outdated"].includes(now.h.status))) return;
            }
        }

        /** One line written in a small dialog: a hypothesis, an objection, a question's new words. */
        edit(target, text, label, extra) {
            const input = h("textarea.sm-input.sm-as-words", { rows: "2", maxlength: "500", "aria-label": label, "data-autofocus": "1" });
            input.value = text || "";
            this.ws.dialog((close) => {
                const save = async () => {
                    if (!input.value.trim()) return;
                    close();
                    await this.say(Object.assign({ kind: "edit", text: input.value.trim() }, target));
                };
                input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); save(); } });
                return [h("div.sm-dialog-head", null, h("div", null, h("h1", null, label), extra ? h("p", null, extra) : null), iconButton("x", "Close", close)),
                    h("div.sm-dialog-body", null, input),
                    h("div.sm-dialog-foot", null, button("Cancel", { onclick: close }), button("Save", { kind: "primary", onclick: save }))];
            }, { width: 480 });
        }

        write(question, role) {
            this.edit({ kind: "hypothesis", question, role }, "", role === "rival" ? "Rival explanation" : "Hypothesis",
                role === "rival" ? "What else would give the same result?" : "What do you expect to see?");
        }

        // -- a new question ------------------------------------------------------------------------

        ask() {
            this.draft = this.draft || { text: "", rows: [{ role: "main", text: "", form: {} }] };
            this.claim = null;
            if (this.mode !== "questions") this.show("questions");
            else this.paint();
            const first = this.page && this.page.querySelector('[data-keep="question"]');
            if (first) first.focus();
        }

        composer() {
            const d = this.draft;
            const field = (keep, label, value, set, rows) => {
                const node = h("textarea.sm-input.sm-q-write", { rows: String(rows || 1), maxlength: "500", "data-keep": keep, "aria-label": label, placeholder: label });
                node.value = value;
                node.addEventListener("input", () => { set(node.value); ready(); });
                return node;
            };
            const done = async (run) => {
                const said = [{ kind: "question", text: d.text.trim() }];
                d.rows.filter((r) => r.text.trim()).forEach((r) => said.push({ kind: "hypothesis", role: r.role, text: r.text.trim(),
                    form: r.form.shape ? this.filled(r.form) : null, run: Boolean(run && r.form.shape) }));
                const made = await this.say({ say: said });
                if (!made) return;
                this.draft = null;
                this.paint();
                if (run) this.watch();
            };
            const add = button("Add only", { onclick: () => done(false) });
            const go = button("Add and test", { kind: "primary", onclick: () => done(true) });
            const ready = () => {
                add.disabled = !d.text.trim();
                go.disabled = add.disabled || !d.rows.some((r) => r.text.trim() && r.form.shape);
            };
            const node = h("section.sm-q-card.is-draft", null,
                h("div.sm-q-card-head", null, icon("question"), h("h3", null, "New question"), h("span.sm-spacer"),
                    iconButton("x", "Close", () => { this.draft = null; this.paint(); })),
                field("question", "What do you want to know?", d.text, (v) => { d.text = v; }),
                d.rows.map((r, i) => h("div.sm-q-draft-row", null, h("span.sm-q-draft-num", null, String(i + 1)),
                    h("div.sm-q-draft-body", null, field("h" + i, r.role === "main" ? "What do you expect to see?" : "What else would give the same result?",
                        r.text, (v) => { r.text = v; }), this.testForm(r.form, () => this.paint())),
                    h("span.sm-q-role", null, r.role === "main" ? "Main" : "Rival"),
                    i ? iconButton("x", "Take it away", () => { d.rows.splice(i, 1); this.paint(); }) : null)),
                h("div.sm-as-actions", null, go, add, button("Add a rival", { kind: "quiet", onclick: () => {
                    d.rows.push({ role: "rival", text: "", form: {} });
                    this.paint();
                } })));
            ready();
            return node;
        }

        /** After "Add and test": the steps show as they join the queue. */
        async watch() {
            for (let i = 0; i < 8; i += 1) {
                await new Promise((done) => setTimeout(done, 400));
                if (this.ws.destroyed) return;
                try { this.ws.apply((await window.ScimapApi.view(this.id)).view); } catch (err) { /* asked again */ }
                if (this.ws.busy()) { this.load(); return; }
            }
            this.load();
        }

        /** What would show it: a sentence with its blanks as the notebook's dropdowns. */
        testForm(form, repaint) {
            const f = (this.ledger && this.ledger.forms) || { shapes: [], types: [], groups: [], patients: [], markers: [] };
            if (!f.shapes.length) return h("p.sm-q-hint", null, "Name the cell types first: the tests here are about cell types.");
            const U = window.ScimapUi;
            const pick = (name, label, items, after) => {
                const list = items.map((x) => (Array.isArray(x) ? { value: x[0], label: x[1] } : { value: x, label: x }));
                const now = list.find((x) => x.value === form[name]);
                const node = U.field({ label, onOpen: (anchor) => U.pickList(anchor, { title: label, noun: "choices", items: list, value: form[name] || null,
                    onChange: (v) => { U.close(); form[name] = v; if (after) after(v); repaint(); } }) });
                node.set(now ? now.label : label);
                node.node.classList.add("sm-q-pick");
                if (!now) node.node.classList.add("is-empty");
                return node.node;
            };
            const shape = f.shapes.find((s) => s.id === form.shape);
            const row = [pick("shape", "Choose what would show it", f.shapes.map((s) => [s.id, s.name]), (v) => {
                const s = f.shapes.find((x) => x.id === v);
                form.way = s.ways[0][0];
                form.column = form.column || (f.types[0] || {}).name;
                if (s.between && f.groups.length) {
                    form.by = form.by || f.groups[0].name;
                    form.replicate = form.replicate || f.patients[0] || null;
                }
                if (s.marker !== Boolean(form.marker)) { form.a = null; form.b = null; form.marker = Boolean(s.marker); }
            })];
            if (!shape) return h("div.sm-q-test", null, row);
            const types = (f.types.find((t) => t.name === form.column) || f.types[0] || { values: [] }).values;
            const line = h("div.sm-q-sentence", null);
            if (shape.marker) line.append(pick("a", "Marker", f.markers));
            else line.append(pick("a", "Cell type", types));
            if (shape.pair) line.append("next to", pick("b", "Cell type", types));
            line.append(pick("way", "Expect", shape.ways));
            if (shape.between) {
                const group = f.groups.find((g) => g.name === form.by) || f.groups[0];
                line.append(pick("group", "Group", group ? group.values : []));
            }
            const more = h("div.sm-q-sentence.is-quiet", null);
            if (!shape.marker && f.types.length > 1) more.append("Cells named by", pick("column", "Cell types", f.types.map((t) => t.name), () => { form.a = null; form.b = null; }));
            if (shape.between) {
                if (f.groups.length > 1) more.append("Groups", pick("by", "Groups", f.groups.map((g) => g.name), () => { form.group = null; }));
                if (f.patients.length) more.append("One sample is one", pick("replicate", "Sample", f.patients));
            }
            return h("div.sm-q-test", null, row, line, more.childNodes.length ? more : null);
        }

        filled(form) {
            const f = this.ledger.forms || {};
            const out = Object.assign({}, form);
            delete out.marker;
            if (!out.column && f.types && f.types.length) out.column = f.types[0].name;
            return out;
        }

        // -- one hypothesis ------------------------------------------------------------------------

        claimPage(found) {
            const { q, h: x } = found;
            const others = q.hypotheses.filter((y) => y.id !== x.id);
            const step = x.steps[x.steps.length - 1];
            const declare = !x.test || x.status === "failed" || x.status === "gone";
            const form = this.claimForm && this.claimForm.id === x.id ? this.claimForm : (this.claimForm = { id: x.id, form: {} });
            return [
                h("div.sm-q-bar", null, h("button.sm-q-back", { type: "button", onclick: () => this.show("questions") }, icon("chevL", "xs"), h("span", null, q.text))),
                h("section.sm-q-card", null,
                    h("div.sm-q-card-head", null, x.held ? badge("Challenged", "warn") : badge(x.word, x.tone), h("h3", null, x.text), h("span.sm-spacer"),
                        x.status === "supported" || x.status === "against" ? button("Challenge", { class: "sm-btn-sm", onclick: () => this.edit(
                            { kind: "critique", hypothesis: x.id }, "", "Challenge", "What is wrong with it, or could explain it away? It is held until this is dealt with.") }) : null,
                        step ? button("Open step", { class: "sm-btn-sm", onclick: () => this.openStep(step.cell_id) }) : null,
                        iconButton("dots", "Hypothesis menu", (e) => this.ws.menu(e.currentTarget, [
                            { label: "Edit", icon: "rename", onSelect: () => this.edit({ hypothesis: x.id }, x.text, "Hypothesis") },
                            { label: "Remove", icon: "trash", danger: true, onSelect: () => { this.claim = null; this.say({ kind: "remove", hypothesis: x.id }); } }]))),
                    x.effect ? this.evidence(x) : null,
                    h("p.sm-q-said", null, x.said),
                    x.test && ["untested", "outdated"].includes(x.status) ? h("div.sm-as-actions", null,
                        button(x.status === "outdated" ? "Test again" : "Test this", { kind: "primary", onclick: () => this.test(x.id) })) : null,
                    declare ? h("div.sm-q-declare", null, this.testForm(form.form, () => this.paint()), form.form.shape ? h("div.sm-as-actions", null,
                        button("Declare and test", { kind: "primary", onclick: () => this.declare(x.id, form.form, true) }),
                        button("Declare only", { onclick: () => this.declare(x.id, form.form, false) })) : null) : null),
                x.objections.map((o) => h("section.sm-q-card.is-slim", null, h("div.sm-q-card-head", null, badge(o.state === "open" ? "Open" : "Dealt with", o.state === "open" ? "warn" : "plain"),
                    h("p", null, o.text, o.note ? h("span.sm-q-note", null, " " + o.note) : null), h("span.sm-spacer"),
                    o.state === "open" ? button("Dealt with", { class: "sm-btn-sm", onclick: () => this.settle(x.id, o) }) : null))),
                others.map((y) => h("section.sm-q-card.is-slim", null, h("button.sm-q-other", { type: "button", onclick: () => this.show("questions", y.id) },
                    h("span", null, y.role === "rival" ? "Rival: " : "", y.text), badge(y.word, y.tone)), y.effect ? this.evidence(y) : null)),
                x.test ? h("div.sm-q-two", null,
                    h("section.sm-q-card.is-slim", null, h("h4", null, x.test.supposed ? "What the question supposes" : x.test.seen_in ? "Declared after the result" : "Declared before the run"), h("dl", null, this.declared(x, q))),
                    x.limits.length ? h("section.sm-q-card.is-slim", null, h("h4", null, "What limits it"), x.limits.map((l) => h("p", null, l))) : null) : null,
            ];
        }

        declared(x, q) {
            const t = x.test;
            const tool = this.ws.tools[t.tool];
            const rows = [["Expected", x.expects.replace(/, by .*$/, "")], ["Analysis", (tool ? tool.name : t.tool)
                + (t.between ? ", between " + t.between.by + " groups" : "")]];
            if (x.effect && x.effect.unit) rows.push(["One sample is", "One " + x.effect.unit]);
            else if (t.between && t.between.replicate) rows.push(["One sample is", "One " + t.between.replicate]);
            const tested = q.hypotheses.filter((y) => y.effect).length;
            if (tested > 1) rows.push(["Correction", "Across the " + tested + " hypotheses tested"]);
            if (t.declared_at) rows.push([t.supposed ? "Asked" : "Declared", new Date(t.declared_at * 1000).toLocaleString("en-US", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
                + (t.by && t.by.kind === "assistant" && !t.supposed ? ", by the assistant" : "")]);
            return rows.map(([k, v]) => [h("dt", null, k), h("dd", null, v)]);
        }

        async declare(id, form, run) {
            const made = await this.say({ kind: "test", hypothesis: id, form: this.filled(form), run });
            if (!made) return;
            this.claimForm = null;
            if (run) this.watch();
        }

        settle(hypothesis, o) {
            this.edit({ kind: "addressed", hypothesis, critique: o.id }, "", "How it was dealt with", o.text);
        }

        openStep(id) {
            this.show("steps");
            if (this.ws.assistant) this.ws.assistant.goTo(id);
            else this.ws.ctx().goStep(id);
        }

        /** The effect and its interval against no difference, on the scale it was measured in. */
        evidence(x) {
            const e = x.effect;
            const log = e.scale === "log2";
            const reach = Math.max(log ? 1 : 0.1, ...[e.effect, e.lo, e.hi].filter((v) => v !== null && v !== undefined).map((v) => Math.abs(v))) * 1.15;
            const top = log ? Math.ceil(reach) : reach;
            const at = (v) => Math.max(0, Math.min(100, 50 + v / top * 50)) + "%";
            const ticks = [];
            if (log) for (let i = -top; i <= top; i += top > 3 ? 2 : 1) ticks.push([i, i === 0 ? (e.of === "chance" ? "chance" : "same") : i > 0 ? 2 ** i + "×" : "1/" + 2 ** -i + "×"]);
            else ticks.push([-top, "less"], [0, "same"], [top, "more"]);
            const size = log ? (2 ** e.effect).toPrecision(3).replace(/\.?0+$/, "") + "×" : (e.effect > 0 ? "+" : "") + Number(e.effect.toPrecision(2)) + (e.scale === "points" ? " points" : "");
            const tone = x.status === "against" ? "is-against" : x.status === "supported" ? "is-for" : "";
            return h("div.sm-q-evidence." + (tone || "is-plain"), { role: "img", "aria-label": x.said },
                h("div.sm-q-axis", null, ticks.map(([v, text]) => h("span", { style: { left: at(v) } }, text))),
                h("div.sm-q-plot", null, h("span.sm-q-zero"), e.lo !== null && e.lo !== undefined && e.hi !== null && e.hi !== undefined
                    ? h("span.sm-q-interval", { style: { left: at(e.lo), width: "calc(" + at(e.hi) + " - " + at(e.lo) + ")" } }) : null,
                h("span.sm-q-dot", { style: { left: at(e.effect) } })),
                h("div.sm-q-size", null, h("strong", null, size + (e.of === "chance" ? " chance" : e.of ? " in " + e.of : "")),
                    e.lo !== null && e.lo !== undefined && e.hi !== null && e.hi !== undefined ? h("span", null, log
                        ? (2 ** e.lo).toFixed(2) + " to " + (2 ** e.hi).toFixed(2) : e.lo.toPrecision(2) + " to " + e.hi.toPrecision(2)) : null,
                    e.n ? h("span", null, e.n + " " + e.unit + (e.n === 1 ? "" : "s")) : null));
        }

        // -- the map ----------------------------------------------------------------------------------

        map() {
            const m = this.ledger.map;
            if (!m) return h("p.sm-q-none", null, "Reading the questions…");
            if (!m.nodes.length) return this.list();
            const columns = [["question", "Questions"], ["hypothesis", "Hypotheses"], ["step", "Steps"], ["open", "Open"]]
                .filter(([id]) => id !== "open" || m.nodes.some((x) => x.column === "open"));
            this.lines = document.createElementNS("http://www.w3.org/2000/svg", "svg");
            this.lines.setAttribute("class", "sm-q-lines");
            this.lines.setAttribute("aria-hidden", "true");
            const node = (x) => h("button.sm-q-node.is-" + x.column, { type: "button", "data-node": x.id, onclick: () => this.openNode(x),
                onmouseenter: () => this.light(x.id), onmouseleave: () => this.light(null), onfocus: () => this.light(x.id), onblur: () => this.light(null) },
            h("strong", null, x.text), x.column === "hypothesis" ? badge(x.word, x.tone)
                : x.column === "question" ? h("span", null, stateOf(x)[0])
                    : x.column === "open" ? h("span", null, x.status === "open" ? "Not dealt with" : "Not tested") : x.said ? h("span", null, x.said) : null);
            return [h("div.sm-q-map", { style: "--cols:" + columns.length }, this.lines,
                columns.map(([id, label]) => h("div.sm-q-col", null, h("span.sm-q-col-name", null, label), m.nodes.filter((x) => x.column === id).map(node)))),
            h("div.sm-q-key", null, h("span.is-supports", null, "Supports"), h("span.is-against", null, "Goes against"), h("span", null, "Belongs to, or made from"))];
        }

        openNode(x) {
            if (x.column === "question") this.show("questions");
            else if (x.column === "hypothesis") this.show("questions", x.id);
            else if (x.column === "step") this.openStep(x.id);
            else {
                const edge = this.ledger.map.edges.find((e) => e.to === x.id);
                if (edge) this.show("questions", edge.from);
            }
        }

        /** The lines, from where the nodes ended up; again when the column changes width. */
        wire() {
            const map = this.page && this.page.querySelector(".sm-q-map");
            if (!map) return;
            const draw = () => {
                if (!map.isConnected) return;
                const box = map.getBoundingClientRect();
                this.lines.setAttribute("viewBox", "0 0 " + box.width + " " + box.height);
                const rect = (id) => {
                    const n = map.querySelector('[data-node="' + id + '"]');
                    if (!n) return null;
                    const r = n.getBoundingClientRect();
                    return { l: r.left - box.left, r: r.right - box.left, y: r.top - box.top + r.height / 2, t: r.top - box.top };
                };
                this.lines.replaceChildren(...this.ledger.map.edges.map((e) => {
                    const a = rect(e.from);
                    const b = rect(e.to);
                    if (!a || !b) return null;
                    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
                    const same = Math.abs(a.l - b.l) < 4;
                    const back = b.l < a.l;
                    // Between two nodes of one column: round their left side, in the gap (the last column has none on its right).
                    const [x1, x2] = same ? [a.l, b.l] : back ? [a.l, b.r] : [a.r, b.l];
                    const bend = same ? -26 : (x2 - x1) / 2;
                    path.setAttribute("d", same ? "M" + x1 + " " + a.y + "C" + (x1 + bend) + " " + a.y + " " + (x2 + bend) + " " + b.y + " " + x2 + " " + b.y
                        : "M" + x1 + " " + a.y + "C" + (x1 + bend) + " " + a.y + " " + (x2 - bend) + " " + b.y + " " + x2 + " " + b.y);
                    path.setAttribute("class", "is-" + e.kind);
                    path.dataset.from = e.from;
                    path.dataset.to = e.to;
                    return path;
                }).filter(Boolean));
            };
            requestAnimationFrame(draw);
            if (this.watcher) this.watcher.disconnect();
            if (typeof ResizeObserver === "function") { this.watcher = new ResizeObserver(draw); this.watcher.observe(map); }
        }

        light(id) {
            const map = this.page && this.page.querySelector(".sm-q-map");
            if (!map) return;
            map.classList.toggle("is-lit", Boolean(id));
            this.lines.querySelectorAll("path").forEach((p) => p.classList.toggle("is-on", p.dataset.from === id || p.dataset.to === id));
        }
    }

    return { Questions };
})();
