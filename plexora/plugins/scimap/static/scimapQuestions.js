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
    const CAPS = { found: 6, ideas: 3 };
    // No verdict on the data as it is now.
    const UNDECIDED = ["failed", "untested", "running", "outdated"];
    const ago = (at) => {
        const s = Math.max(0, Date.now() / 1000 - at);
        return s < 90 ? "just now" : s < 3600 ? Math.round(s / 60) + " min ago" : s < 86400 ? Math.round(s / 3600) + " h ago" : new Date(at * 1000).toLocaleDateString();
    };

    const badge = (word, tone) => h("span.sm-q-badge.is-" + (tone || "plain"), null, word);
    /** A hypothesis's word as the page shows it (server/words.py: `page`). */
    const said = (x) => badge(x.page || x.word, x.page_tone || x.tone);
    // How a statement came to be, and the step it is from: "Tested · step 3".
    const KINDS = { observed: "Observed", tested: "Tested", repeated: "Repeated", reading: "Reading", assumed: "Assumed", known: "Known" };
    const day = (at) => {
        const d = new Date(at * 1000);
        const days = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 86400000);
        return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days < 7 ? d.toLocaleDateString("en-US", { weekday: "long" })
            : d.toLocaleDateString("en-US", { month: "short", day: "numeric" });
    };

    const SVG = "http://www.w3.org/2000/svg";
    const shape = (tag, attrs, text) => {
        const node = document.createElementNS(SVG, tag);
        Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, String(v)));
        if (text) node.textContent = text;
        return node;
    };
    const short = (text, most) => (text.length > most ? text.slice(0, most - 1).trimEnd() + "\u2026" : text);

    /** One dot for each sample, a column for each group; a line joins the two values of one sample when they
     *  belong together. `plot`: server/cards.py. */
    function dots(plot) {
        const groups = plot.groups.slice(0, 4);
        const all = groups.flatMap((g) => g.values).filter((v) => Number.isFinite(v));
        if (!all.length) return null;
        let lo = Math.min(...all);
        let hi = Math.max(...all);
        if (lo === hi) { lo -= 1; hi += 1; }
        const y = (v) => (150 - (v - lo) / (hi - lo) * 122).toFixed(1);
        const xs = groups.length === 2 ? [85, 225] : groups.map((g, i) => Math.round(30 + 250 * (i + 0.5) / groups.length));
        const unit = plot.unit || "sample";
        const svg = shape("svg", { role: "img", viewBox: "0 0 300 196",
            "aria-label": plot.label + ", one " + (plot.paired ? "line" : "dot") + " for each " + unit + ": " + groups.map((g) => g.name).join(" against ") });
        svg.append(shape("text", { x: 4, y: 14, "font-size": 13, fill: "#526075" }, short(plot.label, 44)), shape("path", { d: "M30 160H280", stroke: "#ccd2dd" }));
        if (plot.paired && groups.length === 2) {
            groups[0].values.forEach((v, i) => {
                const w = groups[1].values[i];
                if (Number.isFinite(v) && Number.isFinite(w)) svg.append(shape("path", { d: "M" + xs[0] + " " + y(v) + "L" + xs[1] + " " + y(w), stroke: "#0284c7", "stroke-opacity": ".45", "stroke-width": 1.5 }));
            });
        }
        groups.forEach((g, at) => {
            // Side by side where they are not joined by a line, so that equal values are all seen.
            const spread = plot.paired ? 0 : Math.min(9, 44 / Math.max(1, g.values.length));
            g.values.forEach((v, i) => {
                // To one side, then the other, further out each time: whatever order the values come in.
                const side = (i % 2 ? 1 : -1) * Math.ceil(i / 2) * spread;
                if (Number.isFinite(v)) svg.append(shape("circle", { cx: (xs[at] + side).toFixed(1), cy: y(v), r: 4, fill: "#0284c7" }));
            });
            const name = shape("text", { x: xs[at], y: 182, "text-anchor": "middle", "font-size": 14, fill: "#344054" }, short(g.name, groups.length > 2 ? 9 : 17));
            name.append(shape("title", null, g.name));
            svg.append(name);
        });
        return svg;
    }

    class Questions {
        constructor(ws) {
            this.ws = ws;
            this.mode = "steps";
            this.ledger = null;
            this.claim = null;      // the hypothesis whose page is open
            this.draft = null;      // the question being written
            this.changes = null;    // what a run changed: {cell, rows}
            this.changesNode = null;
            this.wide = {};         // the lists shown in full
            this.tab = "findings";  // Research: Findings or Ideas
            this.open = new Set();  // the cards whose evidence is open
            this.plots = new Map(); // the values behind a card, by card and the steps as they were
            this.lit = null;        // the idea asked for by name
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
            if (part && part !== "questions") this.tab = part;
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
            // An idea asked for by name (the map, "Next") is brought into view and lit.
            const at = this.lit && !claim && this.page ? this.page.querySelector('[data-idea="' + this.lit + '"]') : null;
            if (at) at.scrollIntoView({ block: "center" });
            else if (main) main.scrollTop = back;
            if (this.ws.assistant) { this.ws.assistant.paintChip(); this.ws.assistant.paintHint(); }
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
            if (before && !said.research) said.research = before.research;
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
                        h("span.sm-q-change-text", null, r.text), said(r.from), icon("chevR", "xs"), said(r.to))));
            }
            if (anchor.nextSibling !== this.changesNode) anchor.after(this.changesNode);
            return this.changesNode;
        }

        /** What is settled, for the plot sidebar's Found so far. */
        found() {
            const out = [];
            this.all().forEach((q) => q.hypotheses.forEach((x) => {
                if (["supported", "against"].includes(x.status) && x.role === "main") {
                    out.push({ text: x.text, word: x.page + (x.mark ? " \u00b7 " + x.mark.word : ""), cells: (x.steps || []).slice(-1).map((s) => s.cell_id), go: () => this.show("questions", x.id) });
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
            const page = h("div.sm-q-page" + (this.mode === "research" && !(this.claim && this.find(this.claim)) ? ".is-research" : ""), null, this.failed && !this.ledger ? h("p.sm-q-none", { role: "alert" }, this.failed)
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

        // -- Research: what the data has answered or shown, and what it has not ----------------------------------

        /** Two tabs. Findings: one card for each result. Ideas: the questions and ideas with no answer yet. Every
         *  card and every word on it is the server's (server/cards.py). */
        research() {
            const r = this.ledger.research;
            const tab = this.tab === "ideas" ? "ideas" : "findings";
            const pick = (id, label, n) => h("button.sm-r-tab" + (tab === id ? ".is-on" : ""), { type: "button", role: "tab", "data-tab": id,
                "aria-selected": String(tab === id), onclick: () => { if (this.tab !== id) { this.tab = id; this.lit = null; this.paint(); this.told(); } } },
            label, h("span", null, String(n)));
            return [h("div.sm-r-head", null,
                h("div.sm-r-tabs", { role: "tablist", "aria-label": "Research" }, pick("findings", "Findings", r.counts.findings), pick("ideas", "Ideas", r.counts.ideas)),
                tab === "ideas" ? h("div.sm-r-acts", null, this.ideasActions(this.ledger.ideas),
                    this.draft ? null : h("button.sm-r-ask", { type: "button", onclick: () => this.ask() }, icon("plus", "sm"), "Ask a question")) : null),
            this.ledger.why ? h("p.sm-r-say", null, this.ledger.why) : null,
            tab === "ideas" ? this.ideasTab(r) : this.findingsTab(r)];
        }

        /** The message box says which tab it is asked about. */
        told() {
            if (this.ws.assistant) this.ws.assistant.paintHint();
        }

        more(key, all, noun) {
            return all > CAPS[key.split(":")[0]] ? h("button.sm-q-link", { type: "button", onclick: () => { this.wide[key] = !this.wide[key]; this.paint(); } },
                this.wide[key] ? "Show fewer" : "Show all " + all + " " + noun, icon(this.wide[key] ? "chevD" : "chevR", "xs")) : null;
        }

        findingsTab(r) {
            const all = r.findings;
            const short = this.ledger.findings.short;
            if (!all.length) {
                return h("div.sm-r-none", null, h("h2", null, "No findings yet"),
                    h("p", null, "Run a step, or ask a question below. What the data shows is listed here."));
            }
            // How many comparisons passed, said once: inside the first tested card.
            const tried = this.ledger.tried;
            const counted = tried && tried.tried > 1 && (tried.comparisons === undefined || tried.comparisons > 1)
                ? (all.find((c) => c.kind === "claim" && c.tested) || {}).id : null;
            // A card asked for by name is shown, however far down the list it is.
            const at = this.wide.found ? -1 : all.findIndex((c) => this.open.has(c.id));
            const shown = this.wide.found || at >= CAPS.found ? all : all.slice(0, CAPS.found);
            return [short && short.by === "assistant" ? h("p.sm-r-lede", { "data-tooltip": short.note || null }, short.text) : null,
                shown.map((c) => this.findingCard(c, c.id === counted ? tried : null)),
                this.more("found", all.length, "findings")];
        }

        chip(word, tone, tip) {
            return h("span.sm-r-chip.is-" + (tone || "plain"), { "data-tooltip": tip || null }, word);
        }

        /** The small outlined button of a card. */
        act(label, onclick, disabled) {
            return h("button.sm-r-act", { type: "button", onclick, disabled: disabled || null }, label);
        }

        /** One result: its word and how many it was tested in, what the tissue does, what that means or where it
         *  stops, what to check first, what was known, and the evidence on request. */
        findingCard(c, tried) {
            const open = this.open.has(c.id);
            const a = c.action || {};
            const toggle = h("button.sm-r-toggle", { type: "button", "aria-expanded": String(open), onclick: () => {
                if (open) this.open.delete(c.id); else this.open.add(c.id);
                this.paint();
            } }, "Evidence", icon("chevD", "sm"));
            return h("article.sm-r-card", { "data-card": c.id },
                h("div.sm-r-top", null,
                    h("div.sm-r-facts", null, this.chip(c.page, c.page_tone, c.tip), c.marks.map((m) => this.chip(m.word, m.tone, m.tip)),
                        c.tested ? h("span", null, c.tested) : null),
                    a.do === "test" ? this.act(a.label, () => this.test(a.hypothesis)) : a.do === "ask" ? this.act(a.label, () => this.testFinding(c)) : null,
                    toggle),
                h("h2", null, c.title),
                c.sentence ? h("p.sm-r-text", null, c.sentence) : null,
                c.checks.map((k) => this.check(c, k)),
                this.earlier(c.earlier),
                open ? this.evidence_(c, tried) : null);
        }

        /** Something that casts doubt on a result: a fact of the design, a mark, an objection, or an idea that it is
         *  an artifact. The last can be tested or set aside here. */
        check(c, k) {
            const idea = k.idea ? ((this.ledger.ideas.checks || []).find((i) => i.id === k.idea)) : null;
            return h("div.sm-r-check", { "data-check": k.idea || k.objection || null },
                h("p", null, h("strong", null, "Check first:"), " " + k.text),
                idea && idea.test ? this.act("Test this", () => this.testIdea(idea)) : null,
                k.objection && c.hypothesis ? this.act("Open", () => this.show("questions", c.hypothesis)) : null,
                idea ? iconButton("x", "Hide this", () => this.sayIdea({ do: "dismiss", idea: idea.id }), "sm-r-x") : null);
        }

        /** How a card stands against the papers read for it. */
        earlier(e) {
            if (!e) return null;
            return h("div.sm-r-earlier", null, this.chip(e.word, e.tone, e.tip),
                e.text || e.paper ? h("span", null, e.text ? e.text + " " : null,
                    e.paper ? h("a", { href: e.paper.url, target: "_blank", rel: "noopener noreferrer", "data-tooltip": e.paper.title || null }, e.paper.text) : null) : null);
        }

        /** Behind a card: one dot for each sample, then what was found, how it was tested, how likely by chance, and
         *  the step it is from. */
        evidence_(c, tried) {
            const e = c.evidence;
            const q = e.question ? this.all().find((x) => x.id === e.question.id) : null;
            const row = (label, body, part) => h("div", { "data-part": part || null }, h("dt", null, label), h("dd", null, body));
            const steps = (list) => list.map((s, i) => [i ? ", " : null, h("button.sm-r-link", { type: "button", "data-tooltip": s.name || null,
                onclick: () => this.openStep(s.cell_id) }, "Step " + s.number)]);
            const said = e.answer ? e.answer.text.split("\n\n") : [];
            return h("div.sm-r-evidence", null,
                // A card whose values cannot be drawn keeps no empty column for them.
                e.plot && this.plots.get(c.id + " " + (this.seen || "")) !== false ? h("div.sm-r-plot", null, this.plotOf(c)) : null,
                h("dl.sm-r-rows", null,
                    e.rows.map((r) => row(r.label, r.steps ? steps(r.steps) : r.text)),
                    tried ? row("In all", tried.text, "tried") : null,
                    q ? row("Asked", [h("span", null, q.text), iconButton("dots", "Question menu", (ev) => this.questionMenu(ev.currentTarget, q), "sm-r-x")]) : null),
                e.claims.length > 1 || (e.claims.length && c.kind === "claim") ? h("div.sm-r-claims", null, e.claims.map((x) =>
                    h("button.sm-r-claim", { type: "button", "data-tooltip": "Open its page", onclick: () => this.show("questions", x.id) },
                        this.chip(x.page, x.page_tone, x.tip), h("span", null, x.text), x.role === "rival" ? h("em", null, "Rival") : null, icon("chevR", "xs")))) : null,
                said.length ? h("div.sm-r-answer" + (e.answer.past ? ".is-past" : ""), null, said.map((p) => h("p", null, p)),
                    e.answer.conversation && this.ws.assistant ? h("button.sm-r-link", { type: "button",
                        onclick: () => { this.show("steps"); this.ws.assistant.goToTurn(e.answer); } }, "Show in the conversation") : null) : null,
                e.limits.length ? h("ul.sm-r-limits", null, e.limits.map((l) => h("li", null, l))) : null);
        }

        /** The picture of a card's evidence, read when its evidence is first opened. */
        plotOf(c) {
            const key = c.id + " " + (this.seen || "");
            const have = this.plots.get(key);
            if (have === undefined) {
                this.plots.set(key, null);
                window.ScimapApi.researchPlot(this.id, c.id).then((r) => r.plot, () => null).then((plot) => {
                    this.plots.set(key, plot || false);
                    if (!this.ws.destroyed && this.mode === "research" && this.open.has(c.id)) this.paint();
                });
            }
            return have ? dots(have) : have === false ? null : h("span.sm-r-wait", { role: "status" }, "Reading the values…");
        }

        /** "Test this" on something a step showed and nobody tested: the assistant is asked to, or the step opens. */
        testFinding(c) {
            if (!this.canStart()) return this.openStep(c.cell_id);
            this.show("steps");
            return this.ws.assistant.send("Test this: " + c.title);
        }

        // -- ideas -------------------------------------------------------------------------------------------

        ideasTab(r) {
            const s = this.ledger.ideas;
            const note = this.ideasNote(s);
            const sections = r.ideas.sections;
            const none = !sections.length && !this.draft;
            return [note ? h("p.sm-r-say", { role: "status" }, note) : null,
                this.draft ? this.composer() : null,
                none ? h("div.sm-r-none", null, h("h2", null, "No ideas yet"),
                    h("p", null, s.can_pay ? "Ask a question, or look for ideas once a step has run." : "Ask a question. What the data has not answered is listed here.")) : null,
                sections.map((part) => {
                    const key = "ideas:" + part.id;
                    const shown = this.wide[key] || part.cards.some((c, i) => i >= CAPS.ideas && this.lit === c.id) ? part.cards : part.cards.slice(0, CAPS.ideas);
                    return h("section.sm-r-part", { "data-group": part.id }, h("h3", null, part.title),
                        shown.map((c) => (c.kind === "idea" ? this.ideaCard(c) : this.askedCard(c))),
                        this.more(key, part.cards.length, part.id === "asked" ? "questions" : "ideas"));
                }),
                this.nextCard(),
                s.more.length ? h("div.sm-i-more", null, h("span", null, "Or run"), s.more.map((m) => h("button.sm-i-chip", { type: "button", "data-tooltip": m.why || m.name,
                    onclick: () => this.runTool(m.tool, m.params, m.after) }, icon("plus", "xs"), h("span", null, m.ask)))) : null,
                s.papers.length ? [h("button.sm-q-link", { type: "button", "aria-expanded": String(Boolean(this.wide.papers)),
                    "data-tooltip": s.queries.length ? "Searched for: " + s.queries.join("; ") + ". Only these words left this computer." : null,
                    onclick: () => { this.wide.papers = !this.wide.papers; this.paint(); } },
                s.papers.length + " paper" + (s.papers.length === 1 ? "" : "s") + (s.made && s.made.paid ? " read" : " found"), icon(this.wide.papers ? "chevD" : "chevR", "xs")),
                this.wide.papers ? h("div.sm-r-card.sm-r-papers", null, s.papers.map((p) => h("a.sm-i-paper", { href: p.url, target: "_blank", rel: "noopener noreferrer" },
                    h("span.sm-i-paper-text", null, h("strong", null, p.title), p.says ? h("span", null, p.says) : null),
                    h("span.sm-r-where", null, [p.venue, p.year].filter(Boolean).join(" · "))))) : null] : null];
        }

        ideasActions(s) {
            if (s.running) return h("span.sm-r-busy", { role: "status" }, h("span.sm-as-pulse", { "aria-hidden": "true" }), s.running.word + "…");
            const paid = s.made && s.made.paid;
            const label = s.can_pay ? (paid && !s.stale ? "Think again" : "Look for ideas") : "Find papers";
            const m = s.made;
            const tip = m && m.paid ? "Read " + m.read + " paper" + (m.read === 1 ? "" : "s") + (m.credits ? " · " + m.credits + " credit" + (m.credits === 1 ? "" : "s") : "") + " · " + ago(m.at) : null;
            return [iconButton("dots", "Ideas menu", (e) => this.ws.menu(e.currentTarget, [
                { label: "Look for ideas after each answer", icon: s.auto ? "check" : null, onSelect: () => this.sayIdea({ do: "auto", on: !s.auto }) },
                s.hidden ? { label: "Bring back " + s.hidden + " hidden", icon: "undo", onSelect: () => this.sayIdea({ do: "restore" }) } : null,
            ].filter(Boolean)), "sm-r-x"),
            this.ledger.research.counts.findings && (s.can_pay || (s.search && !s.made) || s.stale) ? h("button.sm-r-ask.is-quiet", { type: "button", "data-tooltip": tip, "data-do": "think", onclick: () => this.think() },
                icon(s.can_pay ? "assistant" : "search", "sm"), label) : null];
        }

        /** What stands in the way of ideas, or that they are behind the findings: one plain line. */
        ideasNote(s) {
            const lines = [];
            if (s.out_of_credits) lines.push("No credits left. Ideas are written with credits.");
            else if (s.problem) lines.push(s.problem);
            if (s.stale) lines.push("The findings changed since these ideas were written.");
            else if (!s.can_pay && !s.out_of_credits && !(s.made && s.made.paid)) lines.push("With BioCognia Intelligence, papers are read and ideas written.");
            if (!s.search && s.search_why) lines.push(s.search_why);
            return lines.join(" ") || null;
        }

        /** One idea: how it stands against earlier work, the question, why this tissue raises it, what would be
         *  seen if so, and what is known. */
        ideaCard(c) {
            const i = this.ledger.ideas.ideas.find((x) => x.id === c.id) || c;
            const asks = this.canStart();
            return h("article.sm-r-card" + (this.lit === c.id ? ".is-lit" : ""), { "data-idea": c.id },
                h("div.sm-r-top", null,
                    h("div.sm-r-facts", null, c.earlier ? this.chip(c.earlier.word, c.earlier.tone, c.earlier.tip) : null,
                        c.needs ? this.chip("Needs " + c.needs.replace(/^needs\s+/i, "").replace(/\.$/, ""), "plain", "It cannot be tested with this data") : null),
                    c.test ? this.act("Test this", () => this.testIdea(i)) : asks && !c.needs ? this.act("Test this", () => this.askIdea(i)) : null,
                    iconButton("x", "Hide this idea", () => this.sayIdea({ do: "dismiss", idea: c.id }), "sm-r-x")),
                h("h2", null, c.title),
                c.sentence ? h("p.sm-r-text", null, c.sentence, c.basis.map((b) => [" ", h("button.sm-r-link", { type: "button", "data-tooltip": b.title,
                    onclick: () => this.openStep(b.cell_id) }, "Step " + b.number)])) : null,
                c.if_so ? h("p.sm-r-text", null, h("strong", null, "If so,"), " " + c.if_so.replace(/^if so,?\s*/i, "")) : null,
                c.earlier && (c.earlier.text || c.earlier.paper) ? h("p.sm-r-text", null, c.earlier.text ? c.earlier.text + " " : null,
                    c.earlier.paper ? h("a", { href: c.earlier.paper.url, target: "_blank", rel: "noopener noreferrer", "data-tooltip": c.earlier.paper.title || null }, c.earlier.paper.text) : null) : null);
        }

        /** A question of the person's, or a hypothesis under one, that the data has not answered. */
        askedCard(c) {
            const a = c.action;
            const q = this.all().find((x) => x.id === c.question.id) || c.question;
            const go = !a ? null : a.do === "test" ? () => this.test(a.hypothesis) : a.do === "declare" ? () => this.show("questions", a.hypothesis)
                : () => (q.next && this.canStart() ? this.startMove(q.next) : this.write(q.id, "main"));
            return h("article.sm-r-card", { "data-card": c.id, "data-question": q.id },
                h("div.sm-r-top", null,
                    h("div.sm-r-facts", null, this.chip(c.page, c.page_tone, c.tip), c.kind === "hypothesis" ? h("span", null, q.text) : null),
                    a ? this.act(a.label, go) : null,
                    iconButton("dots", "Question menu", (e) => this.questionMenu(e.currentTarget, q), "sm-r-x")),
                c.hypothesis ? h("h2", null, h("button.sm-r-title", { type: "button", "data-tooltip": "Open its page", onclick: () => this.show("questions", c.hypothesis) }, c.title)) : h("h2", null, c.title),
                c.sentence ? h("p.sm-r-text", null, c.sentence) : null,
                c.expects ? h("p.sm-r-text", null, h("strong", null, "If so,"), " " + c.expects) : null);
        }

        /** The kind of statement a step gives, with the way to it: "Tested · step 3". */
        from(s, kind) {
            const strength = ((this.ledger.findings || {}).highlights || []).find((f) => f.cell_id === s.cell_id);
            const word = KINDS[kind || (strength && strength.strength === "tested" ? "tested" : "observed")];
            return h("button.sm-q-from", { type: "button", "data-tooltip": (s.name || s.title || "") + (s.outdated ? " · out of date" : "") || null,
                onclick: () => this.openStep(s.cell_id) }, word + " · step " + s.number);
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
                return small("Open", () => { this.lit = idea ? idea.id : null; this.show("ideas"); });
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
                    h("div.sm-w-reason", null, said(x),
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
                    h("span.sm-w-text", null, r.text, r.detail ? h("small", null, r.detail) : null), said(r),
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
                h("span", null, "History: " + w.history.map((r) => r.page.toLowerCase()).join(", "))),
                this.wide.history ? h("div.sm-q-card.sm-w-part", null, w.history.map((r) => h("div.sm-w-row", null, said(r),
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
                const [word, tone] = x.column === "hypothesis" ? [x.word, x.tone] : x.column === "question" ? (x.badge ? [x.badge.page, x.badge.page_tone] : ["Answered", "plain"])
                    : x.column === "finding" ? (x.page ? [x.page.page + " · step " + x.number, x.page.page_tone] : ["Step " + x.number, "plain"])
                        : [x.status === "idea" || x.status === "taken" ? x.word : x.status === "open" ? "Not dealt with" : "Not tested", x.status];
                return h("button.sm-m-node.is-" + x.column + ".is-" + tone, { type: "button", "data-node": x.id, "data-tooltip": x.said || null, onclick: () => this.openNode(x),
                    onmouseenter: () => this.light(x.id), onmouseleave: () => this.light(null), onfocus: () => this.light(x.id), onblur: () => this.light(null) },
                h("span.sm-m-dot", { "aria-hidden": "true" }), h("span.sm-m-text", null, h("strong", null, x.text),
                    h("span", null, word + (x.more ? " · +" + x.more + " more" : ""))));
            };
            // A node keeps a width its words fit in: a narrow page scrolls the map sideways instead of squeezing it.
            return [h("div.sm-q-scroll", null, h("div.sm-q-map", { style: "--cols:" + columns.length }, this.lines,
                columns.map((col) => h("div.sm-q-col", null, h("span.sm-q-col-name", null, title(col)), col.map(node))))),
            h("div.sm-q-key", null, h("span.is-dot.is-good", null, "Solid"), h("span.is-dot.is-warn", null, "Hint, or worth checking"), h("span.is-dot.is-bad", null, "Opposite seen"),
                h("span.is-dot.is-plain", null, "No difference seen"), h("span.is-dot.is-idea", null, "Idea"), h("span.is-open", null, "Not tested yet"))];
        }

        openNode(x) {
            if (x.column === "question") this.show("questions");
            else if (x.column === "hypothesis") this.show("questions", x.id);
            else if (x.column === "finding") this.openStep(x.id);
            else if (x.status === "idea" || x.status === "taken") { this.lit = x.id; this.show("ideas"); }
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
