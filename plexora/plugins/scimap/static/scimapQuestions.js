// What the notebook asks, and what the data says about it: the Research and
// Map views beside the steps, and one hypothesis's own page.
//
// Research leads with the questions; what the finished steps found and what
// to try next open under them. The questions of a conversation are written
// down by themselves (server/asked.py). Every word a hypothesis carries comes
// from the server (server/words.py): the page never works one out.
// A question holds hypotheses; a hypothesis holds one test, declared before it
// is run. The steps are the notebook's, and what is said about a hypothesis
// is worked out from them as they are now (server/questions.py): run a step
// again and its hypotheses are judged again. A person writes and tests here
// with no assistant; the assistant reads and writes the same questions.
window.ScimapQuestions = (function () {
    "use strict";
    const { h, icon, button, iconButton } = window.ScimapDom;

    // Three places, no more: the work, what it adds up to, and how it hangs together.
    const VIEWS = [["steps", "Steps"], ["research", "Research"], ["map", "Map"]];
    // The parts of the Research view, by the names the rest of the page asks for them.
    const PARTS = ["questions", "findings", "ideas"];
    // What each part shows before "Show all".
    const CAPS = { asked: 6, found: 6, ideas: 3 };
    // No verdict on the data as it is now.
    const UNDECIDED = ["failed", "untested", "running", "outdated"];
    // How far a finding carries: the word on its card, and the tone of that word.
    const STRENGTHS = { tested: ["Tested", "good"], trend: ["Trend", "warn"], described: ["Seen, not tested", "plain"] };
    /** A finding's word and color. Tested with nothing passing is a result, but not one to mark as found. */
    const strengthOf = (f) => (f.clear === false ? ["Tested, nothing clear", "plain"] : STRENGTHS[f.strength]);
    const ago = (at) => {
        const s = Math.max(0, Date.now() / 1000 - at);
        return s < 90 ? "just now" : s < 3600 ? Math.round(s / 60) + " min ago" : s < 86400 ? Math.round(s / 3600) + " h ago" : new Date(at * 1000).toLocaleDateString();
    };

    const badge = (word, tone) => h("span.sm-q-badge.is-" + (tone || "plain"), null, word);
    // How a statement came to be, and the step it is from: "Tested · step 3".
    const KINDS = { observed: "Observed", tested: "Tested", repeated: "Repeated", reading: "Reading", assumed: "Assumed", known: "Known" };
    const day = (at) => {
        const d = new Date(at * 1000);
        const days = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
        return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days < 7 ? d.toLocaleDateString("en-US", { weekday: "long" })
            : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
    };

    class Questions {
        constructor(ws) {
            this.ws = ws;
            this.mode = "steps";
            this.ledger = null;
            this.claim = null;      // the hypothesis whose page is open
            this.draft = null;      // the question being written
            this.changes = null;    // what a run changed: {cell, rows}
            this.changesNode = null;
            this.wide = {};         // the parts of the summary shown in full
            this.places = {};       // how far down each view was left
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

        /** The view's name: what the message box and its strip say is shown. */
        get name() { return this.mode === "study" ? "Study home" : VIEWS.find(([id]) => id === this.mode)[1]; }

        /** Steps, Research or Map, chosen at the message box: it is on screen however far down the page is. */
        views(anchor) {
            const item = ([id, label]) => ({ label, icon: id === this.mode ? "check" : null, current: id === this.mode,
                onSelect: () => { if (id !== this.mode || this.claim) this.show(id); } });
            this.ws.menu(anchor, [...VIEWS.map(item), { sep: true }, item(["study", "Study home"])]);
        }

        show(mode, claim) {
            // Questions, findings and ideas are one page: asked for by name, that page opens at its part.
            const part = PARTS.includes(mode) ? mode : null;
            if (part) mode = "research";
            if (part === "questions" && !claim && this.all().length > Math.max(CAPS.asked, (this.ledger && this.ledger.settled) || 0)) this.wide.asked = true;
            if (part && part !== "questions") this.wide["open_" + part] = true;
            const main = this.ws.main;
            const was = this.mode + (this.claim ? " " + this.claim : "");
            if (main) this.places[was] = main.scrollTop;
            // Gone back to: where it was left. A hypothesis's page, and a part asked for by name, start at their top.
            const back = !claim && was !== mode && (!part || this.claim) ? this.places[mode] || 0 : 0;
            this.mode = mode;
            this.claim = claim || null;
            this.stand();
            if (mode !== "steps") this.load();
            this.paint();
            const at = part && !claim && this.page ? this.page.querySelector('[data-part="' + part + '"]') : null;
            if (at && part !== "questions") at.scrollIntoView({ block: "start" });
            else if (main) main.scrollTop = back;
            if (this.ws.assistant) this.ws.assistant.paintChip();
            if (this.ws.follow) this.ws.follow.sync();
        }

        /** The page around the view: the study's home has the whole width, with no tools or plots beside it. */
        stand() {
            this.ws.column.dataset.show = this.mode;
            if (this.ws.bodyNode) this.ws.bodyNode.classList.toggle("is-study", this.mode === "study");
        }

        /** The steps were drawn again: read the questions again when a run ended, and stand in the column. */
        sync() {
            const column = this.ws.column;
            this.stand();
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
            const all = this.mode === "research";
            const claim = this.claim;
            let said, why = null, changed = null, next = null;
            try {
                // The study's home and a hypothesis's own page are read beside the questions, never instead of them.
                const Study = window.ScimapStudy;
                [said, why, changed, , next] = await Promise.all([
                    window.ScimapApi.questions(this.id, { forms: all, map: this.mode === "map", findings: all, ideas: all }).then((r) => r.ledger),
                    all && claim ? window.ScimapApi.why(this.id, claim).then((r) => r.why, () => null) : null,
                    this.mode !== "steps" ? window.ScimapApi.changed(this.id).then((r) => r.changed, () => null) : null,
                    this.mode === "study" && Study ? this.home().load() : null,
                    // What to do next (server/agenda.py): read with the questions, so the two never disagree.
                    all && !claim ? window.ScimapApi.agenda(this.id).then((r) => r.agenda, () => null) : null]);
            } catch (err) {
                this.failed = err.message;
                if (this.mode !== "steps") this.paint();
                return;
            }
            if (this.ws.destroyed || mine !== this.asking) return;
            this.failed = null;
            if (why) this.why = why;
            if (changed) this.moved = changed;
            if (next) this.agenda = next;
            this.take(said);
        }

        /** The study's home (scimapStudy.js), made when it is first asked for. */
        home() {
            if (!this.study) this.study = new window.ScimapStudy.Home(this);
            return this.study;
        }

        /** A fresh ledger, and what it changed about the hypotheses a run just reached. */
        take(said) {
            const before = this.ledger;
            if (before && !said.forms) said.forms = before.forms;
            if (before && !said.findings) said.findings = before.findings;
            if (before && !said.ideas) said.ideas = before.ideas;
            this.ledger = said;
            // While papers are read and ideas written, look again; what it found shows by itself.
            clearTimeout(this.thinking);
            if (said.ideas && said.ideas.running && this.mode !== "steps") this.thinking = setTimeout(() => this.load(), 1500);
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
                    out.push({ text: x.text, word: x.word + (x.mark ? " \u00b7 " + x.mark.word : ""), cells: (x.steps || []).slice(-1).map((s) => s.cell_id), go: () => this.show("questions", x.id) });
                }
            }));
            return out.slice(0, 3);
        }

        /** What moved, for the plot sidebar beside Research and the Map. */
        changedRows() {
            return (this.moved || []).slice(0, 6).map((c) => ({ text: c.text, detail: c.detail,
                go: c.hypothesis && this.find(c.hypothesis) ? () => this.show("questions", c.hypothesis) : c.idea ? () => this.show("ideas") : null }));
        }

        // -- the page -------------------------------------------------------------------------

        paint() {
            if (!this.ws.column) return;
            if (this.mode === "steps") {
                if (this.page) { this.page.remove(); this.page = null; }
                return;
            }
            const page = h("div.sm-q-page", null, this.failed && !this.ledger ? h("p.sm-q-none", { role: "alert" }, this.failed)
                : !this.ledger || (this.mode === "research" && !(this.ledger.findings && this.ledger.ideas)) ? h("p.sm-q-none", null, "Reading the notebook…")
                    : this.mode === "study" ? this.home().page() : this.mode === "map" ? this.map() : this.claim && this.find(this.claim) ? this.claimPage(this.find(this.claim)) : this.research());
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

        /** The questions this notebook works on, each with what the data says; what the steps found and what to try
         *  next are one line each under them, opened in place. */
        research() {
            const said = this.ledger.findings;
            const all = said.highlights;
            const asked = this.all();
            const head = h("div.sm-q-title", null, h("h1", null, "Research"),
                h("span.sm-spacer"), this.draft ? null : button("New question", { icon: "plus", onclick: () => this.ask() }));
            if (!all.length && !asked.length && !this.draft) {
                return [head, this.nextCard(), h("div.sm-empty.sm-q-empty", null, h("div", null, h("h2", null, "No question yet"),
                    h("p", null, "Ask one below, or write one and choose its test before it runs.")))];
            }
            // In the server's order: what the data settled leads and is always shown, an answer that no longer holds is last.
            const byId = new Map(asked.map((q) => [q.id, q]));
            const order = (this.ledger.order || []).map((id) => byId.get(id)).filter(Boolean);
            const first = Math.max(CAPS.asked, this.ledger.settled || 0);
            const shown = this.wide.asked ? order : order.slice(0, first);
            // With no question yet, what the steps found is what there is to read.
            const open = (part) => (this.wide["open_" + part] === undefined ? !asked.length && part === "findings" : this.wide["open_" + part]);
            const fold = (part, label, count, body) => h("section.sm-q-fold", { "data-part": part },
                h("button.sm-q-fold-line", { type: "button", "aria-expanded": String(Boolean(open(part))), onclick: () => { this.wide["open_" + part] = !open(part); this.paint(); } },
                    icon(open(part) ? "chevD" : "chevR", "xs"), h("span", null, label), h("span.sm-q-note", null, String(count))),
                open(part) ? body() : null);
            const ideas = this.ledger.ideas.ideas.filter((i) => !i.tested && !i.step).length;
            // How many comparisons passed, said once: in the first card with a tested hypothesis.
            const tried = this.ledger.tried;
            const counted = tried && tried.tried > 1 && (tried.comparisons === undefined || tried.comparisons > 1)
                ? (shown.find((q) => q.hypotheses.some((x) => x.steps && x.steps.length)) || {}).id : null;
            return [head,
                this.ledger.why ? h("p.sm-q-none", null, this.ledger.why) : null,
                this.nextCard(),
                h("section.sm-q-list", { "data-part": "questions" }, this.draft ? this.composer() : null,
                    shown.map((q) => this.question(q, q.id === counted ? tried : null)),
                    asked.length > first ? h("button.sm-q-link", { type: "button", onclick: () => { this.wide.asked = !this.wide.asked; this.paint(); } },
                        this.wide.asked ? "Show fewer" : "Show all " + asked.length + " questions", icon(this.wide.asked ? "chevD" : "chevR", "xs")) : null),
                all.length ? fold("findings", "Found in the steps", all.length, () => this.found_(said)) : null,
                all.length ? fold("ideas", "Opportunities", ideas, () => this.next()) : null,
            ];
        }

        found_(said) {
            const all = said.highlights;
            const wide = this.wide.found;
            return [said.short ? h("section.sm-f-short", null,
                h("div.sm-f-short-head", null, h("h3", { "data-tooltip": said.short.by === "assistant" ? "Written by AI from the findings below" : null }, "In short")),
                h("p.sm-f-lead", null, said.short.text),
                said.short.note ? h("p.sm-f-caveat", null, said.short.note) : null) : null,
            wide && all.length > CAPS.found ? said.themes.map(([id, label]) => {
                const rows = all.filter((f) => f.theme === id);
                return rows.length ? [h("h4.sm-f-sub", null, label), h("div.sm-f-grid", null, rows.map((f) => this.finding(f)))] : null;
            }) : h("div.sm-f-grid", null, (wide ? all : all.slice(0, CAPS.found)).map((f) => this.finding(f))),
            all.length > CAPS.found ? h("button.sm-q-link", { type: "button", onclick: () => { this.wide.found = !wide; this.paint(); } },
                wide ? "Show fewer" : "Show all " + all.length + " findings", icon(wide ? "chevD" : "chevR", "xs")) : null];
        }

        /** The kind of statement a step gives, with the way to it: "Tested · step 3". */
        from(s, kind) {
            const strength = ((this.ledger.findings || {}).highlights || []).find((f) => f.cell_id === s.cell_id);
            const word = KINDS[kind || (strength && strength.strength === "tested" ? "tested" : "observed")];
            return h("button.sm-q-from", { type: "button", "data-tooltip": (s.name || s.title || "") + (s.outdated ? " · out of date" : "") || null,
                onclick: () => this.openStep(s.cell_id) }, word + " · step " + s.number);
        }

        finding(f) {
            const [word, tone] = strengthOf(f);
            return h("div.sm-f-card" + (f.way ? ".is-" + f.way : ""), null,
                h("button.sm-f-go", { type: "button", "data-tooltip": "Open step " + f.number + ", " + f.step, onclick: () => this.openStep(f.cell_id) },
                    f.stat ? h("span.sm-f-stat", null, h("strong", null, f.stat.value), h("span", null, f.stat.label)) : null,
                    h("span.sm-f-body", null, h("strong", null, f.title), f.detail ? h("span.sm-f-detail", null, f.detail) : null,
                        h("span.sm-f-foot", null, badge(word, tone), f.over ? h("span", null, f.over) : null, h("span", null, "Step " + f.number),
                            f.outdated ? badge("Out of date", "warn") : null))),
                f.hypotheses.map((x) => h("button.sm-q-found-claim", { type: "button", onclick: () => this.show("questions", x.id) },
                    h("span", null, x.text), badge(x.word, x.tone), x.mark ? badge(x.mark.word, x.mark.tone) : null)));
        }

        // -- what to try next ------------------------------------------------------------------

        /** The ideas the findings lead to: a short list, each with its one way forward. */
        next() {
            const s = this.ledger.ideas;
            const open = s.ideas.filter((i) => !i.tested && !i.step);
            const taken = s.ideas.filter((i) => i.tested || i.step);
            const shown = this.wide.ideas ? open : open.slice(0, CAPS.ideas);
            // The first idea is open, to show what one holds; any other opens when its line is pressed.
            if (this.openIdea === undefined && open.length) this.openIdea = open[0].id;
            return h("div.sm-f-theme", null,
                h("div.sm-f-short-head", null, h("span.sm-spacer"), this.ideasActions(s)),
                this.ideasNote(s),
                open.length ? null : h("p.sm-q-none", null, s.can_pay ? "No idea yet. Look for ideas, or run another analysis." : "No idea yet. Another analysis may lead to one."),
                shown.map((i) => this.idea(i)),
                open.length > CAPS.ideas ? h("button.sm-q-link", { type: "button", onclick: () => { this.wide.ideas = !this.wide.ideas; this.paint(); } },
                    this.wide.ideas ? "Show fewer" : "Show all " + open.length + " ideas", icon(this.wide.ideas ? "chevD" : "chevR", "xs")) : null,
                taken.length ? h("div.sm-i-taken", null, h("span.sm-q-note", null, "Taken up"), taken.map((i) => h("button.sm-i-chip.is-taken", { type: "button", "data-tooltip": i.text,
                    onclick: () => (i.tested ? this.show("questions", i.tested.hypothesis) : this.openStep(i.step.cell_id)) },
                h("span", null, i.text), i.tested ? badge(i.tested.word, i.tested.tone) : h("span.sm-q-note", null, "Step " + i.step.number)))) : null,
                s.more.length ? h("div.sm-i-more", null, h("span.sm-q-note", null, "Or run"), s.more.map((m) => h("button.sm-i-chip", { type: "button", "data-tooltip": m.why || m.name,
                    onclick: () => this.runTool(m.tool, m.params, m.after) }, icon("plus", "xs"), h("span", null, m.ask)))) : null,
                s.papers.length ? [h("button.sm-q-link", { type: "button", "aria-expanded": String(Boolean(this.wide.papers)), onclick: () => { this.wide.papers = !this.wide.papers; this.paint(); } },
                    s.papers.length + " paper" + (s.papers.length === 1 ? "" : "s") + (s.made && s.made.notes ? " read" : " found"), icon(this.wide.papers ? "chevD" : "chevR", "xs")),
                this.wide.papers ? h("div.sm-q-card.sm-i-papers", null,
                    h("p.sm-i-sent", null, (s.made && s.made.notes ? "Read by AI. A paper is background, never proof." : "Found by cell type names; not read.")
                        + (s.queries.length ? " Searched for: " + s.queries.join("; ") + ". Only these words left this computer." : "")),
                    s.papers.map((p) => h("a.sm-i-paper", { href: p.url, target: "_blank", rel: "noopener noreferrer" },
                        h("span.sm-i-paper-text", null, h("strong", null, p.title), p.says ? h("span", null, p.says) : null),
                        h("span.sm-q-row-n", null, [p.venue, p.year].filter(Boolean).join(" · ") + (p.cited_by ? " · cited " + p.cited_by.toLocaleString() : ""))))) : null] : null);
        }

        ideasActions(s) {
            if (s.running) return h("div.sm-i-actions", { role: "status" }, h("span.sm-as-pulse", { "aria-hidden": "true" }), h("span", null, s.running.word + "…"));
            const paid = s.made && s.made.paid;
            const label = s.can_pay ? (paid && !s.stale ? "Think again" : "Look for ideas") : "Find papers";
            return h("div.sm-i-actions", null,
                s.can_pay || (s.search && !s.made) || s.stale ? button(label, { kind: paid && !s.stale ? undefined : "primary", icon: s.can_pay ? "assistant" : "search", onclick: () => this.think() }) : null,
                iconButton("dots", "Ideas menu", (e) => this.ws.menu(e.currentTarget, [
                    { label: "Look for ideas after each answer", icon: s.auto ? "check" : null, onSelect: () => this.sayIdea({ do: "auto", on: !s.auto }) },
                    s.hidden ? { label: "Bring back " + s.hidden + " hidden", icon: "undo", onSelect: () => this.sayIdea({ do: "restore" }) } : null,
                ].filter(Boolean))));
        }

        ideasNote(s) {
            const m = s.made;
            const lines = [];
            if (s.out_of_credits) lines.push("No credits left: ideas are written with credits.");
            else if (s.problem) lines.push(s.problem);
            if (s.stale) lines.push("The findings changed since ideas were last written.");
            else if (m && m.paid) lines.push("Read " + m.read + " paper" + (m.read === 1 ? "" : "s") + ", kept " + m.notes + " · " + (m.credits ? m.credits + " credit" + (m.credits === 1 ? "" : "s") + " · " : "") + ago(m.at));
            else if (!s.can_pay) lines.push("With BioCognia Intelligence, papers are read and ideas written.");
            if (!s.search && s.search_why) lines.push(s.search_why);
            return lines.length ? h("p.sm-i-note", null, lines.join(" ")) : null;
        }

        /** One idea: a line with its way forward; pressed, why it is worth testing and what is known. */
        idea(i) {
            const asks = this.ws.assistant && this.ws.assistant.usable() && this.ws.assistant.canSend();
            const open = this.openIdea === i.id;
            return h("section.sm-i-card" + (open ? ".is-open" : ""), { "data-idea": i.id },
                h("div.sm-i-top", null,
                    h("button.sm-i-line", { type: "button", "aria-expanded": String(open), onclick: () => { this.openIdea = open ? null : i.id; this.paint(); } },
                        icon(open ? "chevD" : "chevR", "xs"),
                        h("span.sm-i-text", null, h("strong", null, i.text), h("span.sm-i-kind", null, i.kind_word + (i.by === "assistant" ? " · AI" : "")))),
                    i.test ? button(i.test.declared ? "Test this" : "Run " + i.test.name, { kind: "primary", class: "sm-btn-sm", onclick: () => this.testIdea(i) })
                        : asks ? button("Ask AI", { class: "sm-btn-sm", icon: "assistant", onclick: () => this.askIdea(i) }) : null,
                    iconButton("x", "Hide this idea", () => this.sayIdea({ do: "dismiss", idea: i.id }))),
                open ? h("dl.sm-i-facts", null,
                    i.why ? [h("dt", null, "Why"), h("dd", null, i.why, i.basis.map((b) => [" ", h("button.sm-as-cite", { type: "button", "data-tooltip": b.title,
                        onclick: () => this.openStep(b.cell_id) }, "step " + b.number)]))] : null,
                    i.known.length ? [h("dt", null, "Known"), h("dd", null, i.known.map((k) => h("span.sm-i-known", null, k.says + " ",
                        h("a", { href: k.url, target: "_blank", rel: "noopener noreferrer", "data-tooltip": k.title }, [k.venue, k.year].filter(Boolean).join(" ") || "paper"))))] : null,
                    i.test ? [h("dt", null, "Test"), h("dd", null, h("strong", null, i.test.name), i.shows ? ". " + i.shows : "",
                        asks ? [" ", h("button.sm-q-link.is-inline", { type: "button", onclick: () => this.askIdea(i) }, "or ask AI")] : null)] : null,
                    i.needs ? [h("dt", null, "Needs"), h("dd", null, i.needs)] : null) : null);
        }

        async sayIdea(body) {
            try {
                const said = await window.ScimapApi.sayIdea(this.id, body);
                this.take(said.ledger);
                return said.made;
            } catch (err) {
                this.ws.refusal(err);
                return null;
            }
        }

        think() { return this.sayIdea({ do: "think" }); }

        /** A step for an analysis an idea or the graph names: added after the step it comes from. */
        async runTool(tool, params, after, idea) {
            this.show("steps");
            const cell = await this.ws.addTool(tool, params || {}, after || null);
            if (idea && typeof cell === "string") this.sayIdea({ do: "started", idea, cell });
        }

        /** An idea with a declared test is written down and run here; any other gets its analysis as a step. */
        async testIdea(i) {
            if (!i.test.declared) return this.runTool(i.test.tool, i.test.params, i.test.after, i.id);
            const made = await this.sayIdea({ do: "test", idea: i.id });
            if (!made || !made.hypothesis) return;
            this.show("questions", made.hypothesis);
            for (let n = 0; n < 12; n += 1) {
                await new Promise((done) => setTimeout(done, 350));
                if (this.ws.destroyed) return;
                try { this.ws.apply((await window.ScimapApi.view(this.id)).view); } catch (err) { continue; }
                await this.load();
                const now = this.find(made.hypothesis);
                if (this.ws.busy() || (now && !["untested", "outdated"].includes(now.h.status))) return;
            }
        }

        askIdea(i) {
            this.show("steps");
            this.ws.assistant.send("Test this idea: " + i.text);
        }

        /** The assistant's answer to a question, and the steps it stands on. */
        answer(q) {
            const a = q.answer;
            if (!a) return null;
            const said = a.text.split("\n\n");
            const cites = a.steps.map((s) => [" ", this.from(s)]);
            // The answer's first lines carry it; the reasons and the cautions open on request.
            const open = this.opened && this.opened.has(q.id);
            const rest = said.slice(1);
            // Under a tested hypothesis the card's word is the test's: an answer that no longer holds says so itself.
            return [h("p.sm-q-answer.is-lead" + (a.past ? ".is-past" : ""), { "data-tooltip": a.past || null },
                a.past && q.hypotheses.length ? [badge("Out of date", "warn"), " "] : null, said[0], rest.length ? null : cites),
                open ? rest.map((p, i) => h("p.sm-q-answer", null, p, i === rest.length - 1 ? cites : null)) : null,
                rest.length ? h("button.sm-q-link", { type: "button", "aria-expanded": String(Boolean(open)), onclick: () => {
                    this.opened = this.opened || new Set();
                    if (open) this.opened.delete(q.id); else this.opened.add(q.id);
                    this.paint();
                } }, open ? "Show less" : "Reasons and limits", icon(open ? "chevD" : "chevR", "xs")) : null];
        }

        /** One question: its word, its answer, how many comparisons passed (`tried`, in one card only), its
         *  hypotheses, and its next move when "Next" above does not already show it. */
        question(q, tried) {
            const inNext = q.next && this.nextShown().some((m) => m.id === q.next.id);
            return h("section.sm-q-card", { "data-question": q.id },
                h("div.sm-q-card-head", null, h("h3", null, q.text), q.badge ? badge(q.badge.word, q.badge.tone) : null,
                    q.badge && q.mark ? badge(q.mark.word, q.mark.tone) : null,
                    iconButton("dots", "Question menu", (e) => this.questionMenu(e.currentTarget, q))),
                this.answer(q),
                tried ? h("p.sm-n-tried", { "data-part": "tried", "data-tooltip": "Every comparison run in this study counts, replaced ones too." }, tried.text) : null,
                q.hypotheses.map((x) => this.row(x)),
                q.next && !inNext ? h("div.sm-q-next", null, h("span", null, "Next"),
                    h("span.sm-q-next-text", { "data-tooltip": this.tip(q.next) }, q.next.title), h("span.sm-spacer"),
                    this.moveButton(q.next)) : null);
        }

        /** One hypothesis under its question: its words, what the data says, its word. One chosen after its result was
         *  on the page says so: it is a find to confirm, not a test that held. */
        row(x) {
            const seen = x.status === "seen_first" || Boolean(x.test && x.test.seen_in);
            // The result is the one line under it; a prediction is on hover, and the tag says it was seen first.
            // What was noticed in what a word that holds rests on is said with its result, under a second chip.
            const detail = x.status === "untested" ? null : [String(x.said || "").replace(/ It was seen before the test was declared[^.]*\./, ""), x.mark ? x.mark.text : null].filter(Boolean).join(" ") || null;
            return h("button.sm-q-row", { type: "button", onclick: () => this.show("questions", x.id),
                "data-tooltip": x.status === "untested" && x.expects ? "Predicts " + x.expects : null },
                h("span.sm-q-row-text", null, h("span", null, x.text, x.role === "rival" ? h("span.sm-q-role", null, "Rival") : null),
                    detail ? h("small", null, detail) : null),
                seen ? h("span.sm-n-seen", { "data-tooltip": "Chosen after its result was on the page" }, "Seen first") : null,
                badge(x.word, x.tone), x.mark ? badge(x.mark.word, x.mark.tone) : null);
        }

        // -- what to do next (server/agenda.py) -------------------------------------------------

        /** The moves "Next" shows now: three, or all of them. */
        nextShown() {
            const a = this.agenda;
            if (!a) return [];
            const open = (a.moves || []).filter((m) => !m.waiting);
            return this.wide.next ? open : open.slice(0, 3);
        }

        /** "Next": up to three moves, each with its tier and why; pinned ones first, dismissed ones hidden. */
        nextCard() {
            const a = this.agenda;
            if (!a) return null;
            const open = (a.moves || []).filter((m) => !m.waiting);
            const hidden = (a.hidden || []).length;
            if (!open.length && !hidden) return null;
            return h("section.sm-q-card.sm-n-card", { "aria-label": "Next", "data-part": "next" },
                h("div.sm-q-card-head", null, h("h3", null, "Next"),
                    open.length > 3 ? h("button.sm-q-link", { type: "button", onclick: () => { this.wide.next = !this.wide.next; this.paint(); } },
                        this.wide.next ? "Fewer" : "All " + open.length) : null),
                this.nextShown().map((m) => this.moveRow(m)),
                hidden ? h("div.sm-n-hidden", null, h("span", null, hidden + " hidden."),
                    h("button.sm-q-link", { type: "button", onclick: () => this.restoreMoves() }, "Bring back")) : null);
        }

        moveRow(m) {
            const pin = iconButton("pin", m.pinned ? "Unpin" : "Pin to the top", () => this.markMove(m.pinned ? "unpin" : "pin", m.id), "sm-n-pin");
            pin.classList.toggle("is-on", Boolean(m.pinned));
            pin.setAttribute("aria-pressed", String(Boolean(m.pinned)));
            return h("div.sm-n-row", { "data-move": m.id },
                h("span.sm-n-tier", null, m.tier_name),
                h("span.sm-n-text", { "data-tooltip": this.tip(m) }, m.title),
                h("span.sm-n-acts", null, pin, iconButton("x", "Not now", () => this.markMove("dismiss", m.id)), this.moveButton(m)));
        }

        /** Why a move, and what it costs, said on hover: the row itself stays one line. */
        tip(m) {
            return [m.why, this.cost(m)].filter(Boolean).join(" · ") || null;
        }

        cost(m) {
            return m.by === "code" ? "No credits" : m.by === "model" && this.canStart() ? "Credits" : "";
        }

        canStart() {
            const a = this.ws.assistant;
            return Boolean(a && a.usable() && a.canSend());
        }

        /** The button a move gets: Run when a step makes it (no model, no credits); Start when the assistant does.
         *  With no assistant, what a person can do themselves instead: write a hypothesis, choose a test. */
        moveButton(m, label) {
            const q = m.question ? this.all().find((x) => x.id === m.question) : null;
            const small = (text, onclick, disabled) => button(text, { class: "sm-btn-sm", onclick, disabled });
            if (this.moving === m.id) return small(m.by === "code" ? "Running…" : "Starting…", null, true);
            if (m.by === "code") return small(label || "Run", () => this.runMove(m));
            if (m.by === "person") {
                const idea = ((this.ledger.ideas || {}).ideas || []).find((i) => i.text === m.title);
                return small("Open", () => { this.wide.open_ideas = true; if (idea) this.openIdea = idea.id; this.paint(); });
            }
            if (this.canStart()) return small(label || "Start", () => this.startMove(m));
            if (m.kind === "frame" && q) return small("Add a hypothesis", () => this.write(q.id, "main"));
            if (m.kind === "rival" && q) return small("Add a rival", () => this.write(q.id, "rival"));
            if (m.kind === "predict" && m.hypothesis) return small("Choose a test", () => this.show("questions", m.hypothesis));
            return null;
        }

        async markMove(doing, id) {
            try {
                this.agenda = (await window.ScimapApi.markMove(this.id, doing, id)).agenda;
            } catch (err) { this.ws.refusal(err); return; }
            this.load();
        }

        async restoreMoves() {
            for (const id of (this.agenda && this.agenda.hidden) || []) {
                try { this.agenda = (await window.ScimapApi.markMove(this.id, "restore", id)).agenda; } catch (err) { this.ws.refusal(err); return; }
            }
            this.load();
        }

        /** A code move: its step runs here, with no model; the page looks until it shows. */
        async runMove(m) {
            this.moving = m.id;
            this.paint();
            try {
                this.agenda = (await window.ScimapApi.actMove(this.id, m.id)).agenda;
            } catch (err) { this.ws.refusal(err); }
            this.moving = null;
            this.watch();
        }

        /** A model move: the assistant is told what the button asks (its title), then the fact of the record it
         *  rests on, in the conversation; a run on now takes it as a steer. */
        startMove(m) {
            const a = this.ws.assistant;
            const title = String(m.title || "").trim();
            const fact = String(m.message || "").trim();
            const said = title && fact && fact !== title ? `${title}${/[.?!]$/.test(title) ? "" : "."} ${fact}` : title || fact;
            this.show("steps");
            if (a.running_()) a.run.steer(said);
            else a.send(said, { origin: "next" });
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
            if (this.mode !== "research") this.show("questions");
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
                    // The sample the notebook's comparisons use (`unit`; null: each image is one), else the first offered.
                    form.replicate = form.replicate || (f.unit !== undefined ? f.unit : f.patients[0]) || null;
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
            if (shape.between && !["different", "same"].includes(form.way)) {    // either way, or no difference, names no group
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

        /** Why a hypothesis reads as it does: for it, against it, what else could explain it, decisions, history. */
        claimPage(found) {
            const { q, h: x } = found;
            const w = this.why && this.why.hypothesis.id === x.id ? this.why : null;
            const declare = !x.test || x.status === "failed" || x.status === "gone";
            const form = this.claimForm && this.claimForm.id === x.id ? this.claimForm : (this.claimForm = { id: x.id, form: {} });
            const set = x.shown === "rejected";
            const act = (label, glyph, on, does, tip) => {
                const b = button(label, { icon: glyph, onclick: () => this.decide(x.id, does) });
                b.setAttribute("aria-pressed", String(on));
                b.setAttribute("data-tooltip", tip);
                b.classList.toggle("is-on", on);
                return b;
            };
            const line = (r) => h("div.sm-w-row", null, h("span.sm-w-text", null, r.text),
                r.cell_id ? this.from(r, r.kind) : h("span.sm-q-from.is-far", null, KINDS[r.kind] + (r.title ? " · " + r.title : "")));
            const part = (title, rows, none, extra) => h("section.sm-q-card.sm-w-part", null,
                h("div.sm-w-head", null, h("h2", null, title), extra || null), rows && rows.length ? rows : h("p.sm-w-none", null, none));
            const side = (rows) => (w ? rows.map(line) : []);
            return [
                h("div.sm-q-bar", null, h("button.sm-q-back", { type: "button", onclick: () => this.show("questions") }, icon("chevL", "xs"), h("span", null, "Research"))),
                h("div.sm-q-title.is-claim", null, h("div", null, h("h1", null, x.text), h("p", null, q.text)), h("span.sm-spacer"),
                    h("div.sm-w-acts", null,
                        act(x.pinned ? "Pinned" : "Pin", "pin", x.pinned, x.pinned ? "unpin" : "pin", "Keep it first on the study's home"),
                        act(x.frozen ? "Frozen" : "Freeze", "lock", x.frozen, x.frozen ? "unfreeze" : "freeze", "Keep it as it reads now, whatever runs next"),
                        act(set ? "Rejected" : "Reject", "x", set, set ? "restore" : "reject", "Set it aside: nothing more is run for it"),
                        iconButton("dots", "Hypothesis menu", (e) => this.ws.menu(e.currentTarget, [
                            { label: "Edit", icon: "rename", onSelect: () => this.edit({ hypothesis: x.id }, x.text, "Hypothesis") },
                            { label: "Remove", icon: "trash", danger: true, onSelect: () => { this.claim = null; this.say({ kind: "remove", hypothesis: x.id }); } }])))),
                h("section.sm-q-card", null,
                    h("div.sm-w-reason", null, badge(x.word, x.tone),
                        h("span", null, [x.reason || x.said, x.mark ? x.mark.text : null].filter(Boolean).join(" ")), x.mark ? badge(x.mark.word, x.mark.tone) : null,
                        x.test && ["untested", "outdated"].includes(x.status) && !set ? [h("span.sm-spacer"), button(x.status === "outdated" ? "Test again" : "Test this",
                            { kind: "primary", class: "sm-btn-sm", onclick: () => this.test(x.id) })] : null),
                    declare && !set ? h("div.sm-q-declare", null, x.status !== "untested" ? h("p.sm-q-said", null, x.said) : null, this.testForm(form.form, () => this.paint()), form.form.shape ? h("div.sm-as-actions", null,
                        button("Declare and test", { kind: "primary", onclick: () => this.declare(x.id, form.form, true) }),
                        button("Declare only", { onclick: () => this.declare(x.id, form.form, false) })) : null) : null),
                part("For it", [x.effect && x.status !== "against" ? this.evidence(x) : null, ...side(w ? w.for : [])].filter(Boolean), w ? "Nothing yet" : "Reading the record…"),
                part("Against it", [x.effect && x.status === "against" ? this.evidence(x) : null, ...side(w ? w.against : [])].filter(Boolean), w ? "Nothing yet" : "Reading the record…"),
                w && w.neither.length ? part("Settles neither", side(w.neither)) : null,
                part("What else could explain it", w ? w.rivals.map((r) => h(r.hypothesis ? "button.sm-w-row" : "div.sm-w-row",
                    r.hypothesis ? { type: "button", onclick: () => this.show("questions", r.id) } : null,
                    h("span.sm-w-text", null, r.text, r.detail ? h("small", null, r.detail) : null), badge(r.word, r.tone),
                    r.open ? button("Dealt with", { class: "sm-btn-sm", onclick: () => this.settle(x.id, r) }) : null)) : [], w ? "Nothing named yet" : "Reading the record…",
                h("button.sm-q-link.is-inline", { type: "button", onclick: (e) => this.ws.menu(e.currentTarget, [
                    { label: "Another explanation", icon: "plus", onSelect: () => this.write(q.id, "rival") },
                    { label: "A doubt about the result", icon: "warning", onSelect: () => this.edit({ kind: "critique", hypothesis: x.id }, "", "Doubt",
                        "What is wrong with it, or could explain it away? It stays weak until this is dealt with.") }]) }, "Add")),
                w && (w.objections || []).length ? part("Objections", w.objections.map((o) => this.objection(x, o))) : null,
                w && w.decisions.length ? part("Decisions", w.decisions.map((d) => h("div.sm-w-row", null,
                    h("span.sm-w-text" + (d.reversed ? ".is-gone" : ""), { "data-tooltip": d.why || null }, d.text),
                    d.look_again ? h("span.sm-n-look", { "data-tooltip": d.look_again }, icon("refresh", "xs"), h("span", null, "Needs another look")) : null,
                    h("span.sm-q-from.is-far", null, d.by + (d.at ? " · " + day(d.at) : ""))))) : null,
                x.limits.length ? part("What limits it", x.limits.map((l) => h("div.sm-w-row", null, h("span.sm-w-text", null, l)))) : null,
                w && w.history.length > 1 ? h("section.sm-q-fold", null, h("button.sm-q-fold-line", { type: "button", "aria-expanded": String(Boolean(this.wide.history)),
                    onclick: () => { this.wide.history = !this.wide.history; this.paint(); } }, icon(this.wide.history ? "chevD" : "chevR", "xs"),
                h("span", null, "History: " + w.history.map((r) => r.word.toLowerCase()).join(", "))),
                this.wide.history ? h("div.sm-q-card.sm-w-part", null, w.history.map((r) => h("div.sm-w-row", null, badge(r.word, r.tone),
                    h("span.sm-w-text", null, r.said || ""), h("span.sm-q-from.is-far", null, r.at ? day(r.at) : "")))) : null) : null,
            ];
        }

        /** One objection on a hypothesis's page: what would rule it out, who raised it and when, what became of it,
         *  and its move: Run when a step can test it (no credits), else Find a check (the assistant, credits). */
        objection(x, o) {
            const m = o.move ? { ...o.move, title: o.text, question: null } : null;
            const tip = ["Rules it out: " + (o.rule || "not named yet"), o.by + (o.at ? ", " + day(o.at) : ""), m ? this.cost(m) : null]
                .filter(Boolean).join(" · ");
            return h("div.sm-w-row.sm-n-obj", { "data-objection": o.id },
                h("span.sm-w-text", { "data-tooltip": tip }, o.text),
                o.word ? badge(o.word, o.state === "open" ? "warn" : "plain") : null,
                o.mine ? h("button.sm-q-link.is-inline", { type: "button", onclick: () => this.settle(x.id, o) }, "Dealt with") : null,
                m ? this.moveButton(m, m.by === "model" ? "Find a check" : "Run") : null);
        }

        async decide(id, does) {
            try {
                this.why = (await window.ScimapApi.decide(this.id, id, does)).why;
                await this.load();
            } catch (err) { this.ws.refusal(err); }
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

        /** The map as a network that reads one way: each column is one step further in the thinking, a node is a
         *  question, a hypothesis, something found or an idea, and a line says what led to what. */
        map() {
            const m = this.ledger.map;
            if (!m) return h("p.sm-q-none", null, "Reading the notebook…");
            if (!m.nodes.length) {
                return h("div.sm-empty.sm-q-empty", null, h("div", null, h("h2", null, "Nothing to map yet"),
                    h("p", null, "The map joins your questions to what the steps found and to what to try next.")));
            }
            const layers = [];
            m.nodes.forEach((x) => { const d = m.layers[x.id] || 0; (layers[d] = layers[d] || []).push(x); });
            const columns = layers.filter(Boolean);
            // Each column in the order of what leads into it, so lines cross as little as they can.
            const place = new Map();
            columns.forEach((col, d) => {
                if (d) {
                    const at = new Map(col.map((x, i) => {
                        const from = m.edges.filter((e) => e.to === x.id && place.has(e.from)).map((e) => place.get(e.from));
                        return [x.id, from.length ? from.reduce((a, b) => a + b, 0) / from.length : i + 0.5];
                    }));
                    col.sort((a, b) => at.get(a.id) - at.get(b.id));
                }
                col.forEach((x, i) => place.set(x.id, i));
            });
            let found = 0;
            const title = (col) => {
                const kind = col[0].column;
                if (kind === "finding") { found += 1; return found === 1 ? "Found" : "Then found"; }
                return kind === "question" ? "Asked" : kind === "hypothesis" ? "Hypotheses" : col.some((x) => x.status !== "taken") ? "To try next" : "Ideas taken up";
            };
            this.lines = document.createElementNS("http://www.w3.org/2000/svg", "svg");
            this.lines.setAttribute("class", "sm-q-lines");
            this.lines.setAttribute("aria-hidden", "true");
            const node = (x) => {
                const [word, tone] = x.column === "hypothesis" ? [x.word, x.tone] : x.column === "question" ? (x.badge ? [x.badge.word, x.badge.tone] : ["Answered", "plain"])
                    : x.column === "finding" ? (x.strength ? [strengthOf(x)[0] + " · step " + x.number, strengthOf(x)[1]] : ["Step " + x.number, "plain"])
                        : [x.status === "idea" || x.status === "taken" ? x.word : x.status === "open" ? "Not dealt with" : "Not tested", x.status];
                return h("button.sm-m-node.is-" + x.column + ".is-" + tone, { type: "button", "data-node": x.id, "data-tooltip": x.said || null, onclick: () => this.openNode(x),
                    onmouseenter: () => this.light(x.id), onmouseleave: () => this.light(null), onfocus: () => this.light(x.id), onblur: () => this.light(null) },
                h("span.sm-m-dot", { "aria-hidden": "true" }), h("span.sm-m-text", null, h("strong", null, x.text),
                    h("span", null, word + (x.more ? " · +" + x.more + " more" : ""))));
            };
            // A node keeps a width its words fit in: a narrow page scrolls the map sideways instead of squeezing it.
            return [h("div.sm-q-scroll", null, h("div.sm-q-map", { style: "--cols:" + columns.length }, this.lines,
                columns.map((col) => h("div.sm-q-col", null, h("span.sm-q-col-name", null, title(col)), col.map(node))))),
            h("div.sm-q-key", null, h("span.is-dot.is-good", null, "Tested, or supported"), h("span.is-dot.is-warn", null, "Trend, or worth checking"), h("span.is-dot.is-bad", null, "Against"),
                h("span.is-dot.is-plain", null, "Seen, or nothing clear"), h("span.is-dot.is-idea", null, "Idea"), h("span.is-open", null, "Not tested yet"))];
        }

        openNode(x) {
            if (x.column === "question") this.show("questions");
            else if (x.column === "hypothesis") this.show("questions", x.id);
            else if (x.column === "finding") this.openStep(x.id);
            else if (x.status === "idea" || x.status === "taken") { this.openIdea = x.id; this.wide.ideas = true; this.show("ideas"); }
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
                const defs = document.createElementNS("http://www.w3.org/2000/svg", "defs");
                defs.innerHTML = '<marker id="sm-m-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0.8 7 4 0 7.2z" fill="context-stroke" stroke="none"/></marker>';
                this.lines.replaceChildren(defs, ...this.ledger.map.edges.map((e) => {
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
                    path.setAttribute("marker-end", "url(#sm-m-arrow)");
                    path.dataset.from = e.from;
                    path.dataset.to = e.to;
                    return path;
                }).filter(Boolean));
            };
            requestAnimationFrame(draw);
            if (this.watcher) this.watcher.disconnect();
            if (typeof ResizeObserver === "function") { this.watcher = new ResizeObserver(draw); this.watcher.observe(map); }
        }

        /** A node under the pointer lights its whole line of thought: what led to it and what it leads to. */
        light(id) {
            const map = this.page && this.page.querySelector(".sm-q-map");
            if (!map) return;
            const on = new Set();
            if (id) {
                const edges = this.ledger.map.edges;
                const walk = (from, to) => {
                    const todo = [id];
                    while (todo.length) {
                        const at = todo.pop();
                        edges.forEach((e) => { if (e[from] === at && !on.has(e.from + ">" + e.to)) { on.add(e.from + ">" + e.to); todo.push(e[to]); } });
                    }
                };
                walk("from", "to");
                walk("to", "from");
            }
            map.classList.toggle("is-lit", Boolean(id));
            const nodes = new Set(id ? [id] : []);
            this.lines.querySelectorAll("path").forEach((p) => {
                const lit = on.has(p.dataset.from + ">" + p.dataset.to);
                p.classList.toggle("is-on", lit);
                if (lit) { nodes.add(p.dataset.from); nodes.add(p.dataset.to); }
            });
            map.querySelectorAll("[data-node]").forEach((n) => n.classList.toggle("is-on", nodes.has(n.dataset.node)));
        }
    }

    return { Questions, badge, day };
})();
