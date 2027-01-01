// The study's home: the objective, what is established, what is open, what was
// noticed on the way, what waits for the person, and the notebooks.
//
// It is one of the page's views (scimapQuestions.js, mode "study"), so the
// message box and the conversation stay where they are. Everything on it is
// read from the study's record (server/research.py `home`); a list with
// nothing in it says so in one line.
window.ScimapStudy = (function () {
    "use strict";
    const { h, icon, button, iconButton } = window.ScimapDom;
    const API = window.ScimapApi;
    const ROWS = 3;

    const badge = (b) => window.ScimapQuestions.badge(b.page || b.word, b.page_tone || b.tone);
    const many = (n, one, more) => n + " " + (n === 1 ? one : more || one + "s");
    // "today" and "yesterday" inside a line, other days as named.
    const when = (at) => { const d = window.ScimapQuestions.day(at); return d === "Today" || d === "Yesterday" ? d.toLowerCase() : d; };
    const link = (label, onclick) => h("button.sm-q-link.is-inline", { type: "button", onclick }, label);

    class Home {
        constructor(views) {
            this.views = views;
            this.ws = views.ws;
            this.at = "home";     // home | opportunities | the pages other files add (PAGES)
            this.said = null;
            this.busy = null;
        }

        get id() { return this.ws.notebookId; }

        async load() {
            const [said] = await Promise.all([API.home(this.id), ...LOADS.map((fn) => fn(this))]);
            this.said = said.home;
        }

        /** Read again and draw, when something was done from here. */
        async again() {
            try { await this.load(); } catch (err) { this.ws.refusal(err); }
            this.views.paint();
        }

        go(at) {
            this.at = at;
            this.views.paint();
            if (this.ws.main) this.ws.main.scrollTop = 0;
        }

        page() {
            if (!this.said && this.views.failed) {
                return h("div.sm-as-line.is-bad", { role: "alert" }, h("span", null, "The study could not be read: " + this.views.failed),
                    h("button.sm-btn.sm-btn-sm", { type: "button", onclick: () => this.views.load() }, "Try again"));
            }
            if (!this.said) return h("p.sm-q-none", null, "Reading the study…");
            const page = PAGES[this.at];
            if (page) return [h("div.sm-q-bar", null, h("button.sm-q-back", { type: "button", onclick: () => this.go("home") }, icon("chevL", "xs"), h("span", null, this.said.study.title))), page(this)];
            return this.front();
        }

        // -- the front page ----------------------------------------------------------------

        front() {
            const s = this.said;
            const c = s.counts;
            return [
                h("div.sm-q-title", null, h("div", null, h("h1.sm-s-name", null, s.study.title,
                    s.study.id ? iconButton("rename", "Rename the study", () => this.rename()) : null),
                h("p", null, [many(c.notebooks, "notebook"), c.people ? many(c.people, c.unit.replace(/s$/, ""), c.unit) : null,
                    c.public ? many(c.public, "public cohort") : null].filter(Boolean).join(" · "))),
                h("span.sm-spacer"), ...EXTRAS.map((fn) => fn(this)),
                s.available ? button("Usage and lessons", { icon: "bars", onclick: () => this.openUsage() }) : null),
                this.objective(s.objective),
                s.about ? this.about(s.about) : null,
                s.about && s.about.gap ? this.gap(s.about.gap) : null,
                h("div.sm-s-grid", null,
                    this.list("Established", null, s.established, (r) => this.claim(r), "Nothing yet. A finding stands here once a test across samples holds."),
                    this.list("Open questions", link("New question", () => { this.views.ask(); }), s.open, (r) => this.claim(r), "No open question."),
                    this.list("Opportunities", s.opportunities.length ? link("All " + s.opportunities.length, () => this.go("opportunities")) : null,
                        s.opportunities, (r) => h("button.sm-s-row", { type: "button", onclick: () => this.go("opportunities") },
                            h("span.sm-s-text", null, r.text), r.short ? h("span.sm-s-note", null, r.short) : null), "Nothing noticed yet.", 2),
                    ...CARDS.map((fn) => fn(this))),
                h("div.sm-s-notebooks", null, h("div.sm-w-head", null, h("h2", null, "Notebooks"), link("New notebook", () => this.branch())),
                    h("div.sm-q-card.sm-s-card", null, s.notebooks.map((n) => this.notebook(n)))),
            ];
        }

        /** One of the four lists: its first rows, the rest behind its link or "Show all". */
        list(title, extra, rows, row, none, cap) {
            const most = cap || ROWS;
            const wide = this.wide === title;
            return h("section.sm-q-card.sm-s-card", { "data-list": title }, h("div.sm-w-head", null, h("h2", null, title), extra),
                rows.length ? rows.slice(0, wide ? rows.length : most).map(row) : h("p.sm-w-none", null, none),
                rows.length > most && !cap ? h("button.sm-q-link", { type: "button", onclick: () => { this.wide = wide ? null : title; this.views.paint(); } },
                    wide ? "Show fewer" : "Show all " + rows.length, icon(wide ? "chevD" : "chevR", "xs")) : null);
        }

        objective(o) {
            return h("section.sm-q-card.sm-s-objective", null, h("div", null, h("span.sm-s-note", null, "Objective"),
                o ? h("p.sm-s-aim", null, o.text) : h("p.sm-s-aim.is-none", null, "What is this study for?"),
                o && o.success ? h("p.sm-s-note", null, "Answered when: " + o.success) : null),
            h("span.sm-spacer"), o && this.ws.assistant && this.ws.assistant.run && !this.ws.assistant.running_() && this.ws.assistant.canSend()
                ? link("Research this", () => this.ws.assistant.run.open(o.text)) : null,
            o ? link("Edit", () => this.setObjective(o)) : button("Set the objective", { onclick: () => this.setObjective(null) }));
        }

        claim(r) {
            const other = r.notebook !== this.id;
            const go = () => {
                if (other) this.ws.goNotebook(r.notebook);
                else this.views.show("questions", r.hypothesis || undefined);
            };
            return h("button.sm-s-row", { type: "button", onclick: go }, r.kind ? h("span.sm-s-kind", null, r.kind) : null, h("span.sm-s-text", null, r.text,
                r.detail || r.mark || other ? h("small", null, [r.detail, r.mark ? r.mark.text : null, other ? "In " + this.said.titles[r.notebook] : null].filter(Boolean).join(" ")) : null),
            // Two chips stand one under the other: side by side they leave the words a column too narrow to read.
            r.mark ? h("span.sm-s-badges", null, badge(r.badge), badge(r.mark)) : badge(r.badge));
        }

        // -- what this study is ------------------------------------------------------------

        /** "What this study is": each line with where it came from, corrected in place. The assistant reads it. */
        about(a) {
            return h("section.sm-q-card.sm-s-card.sm-s-about", { "data-list": "What this study is" },
                h("div.sm-w-head", null, h("h2", { "data-tooltip": "The assistant reads this before it answers" }, "What this study is")),
                a.lines.map((ln) => this.line(ln)));
        }

        line(ln) {
            const name = h("span.sm-s-field", null, ln.name);
            const key = ln.key || ln.field;
            if (this.editing === key) return h("div.sm-s-line.is-editing", { "data-field": key }, name, this.editor(ln));
            const from = ln.said ? "You said" + (ln.at ? ", " + when(ln.at) : "") : ln.from;
            return h("div.sm-s-line", { "data-field": key }, name,
                h("span.sm-s-text", { "data-tooltip": from || null }, h("span" + (ln.known ? "" : ".is-none"), null, ln.text)),
                link("Correct", () => { this.editing = key; this.views.paint(); }));
        }

        editor(ln) {
            const e = ln.edit;
            const input = e.kind === "choice"
                ? h("select.sm-input.sm-s-edit", { "aria-label": ln.name }, e.options.map(([v, w]) => h("option", { value: v, selected: v === e.value || null }, w)))
                : h("input.sm-input.sm-s-edit", { type: "text", value: e.value, placeholder: e.hint || "", "aria-label": ln.name, "data-keep": "profile-" + (ln.key || ln.field), maxlength: "500" });
            const save = () => {
                const said = input.value.trim();
                const names = said.split(",").map((x) => x.trim()).filter(Boolean);
                if (e.kind === "choice") return this.correct(ln, { value: said });
                // An empty list of batches is an answer: there are none.
                if (e.kind === "part" && e.part === "batches") return this.correct(ln, { value: { batches: names } });
                if (e.kind === "part") return said ? this.correct(ln, { value: { [e.part]: e.part === "markers" ? names : said } }) : this.cancel();
                return names.length ? this.correct(ln, { value: names }) : ln.said ? this.correct(ln, { clear: true }) : this.cancel();
            };
            input.addEventListener("keydown", (ev) => {
                if (ev.key === "Enter") { ev.preventDefault(); save(); }
                if (ev.key === "Escape") this.cancel();
            });
            setTimeout(() => { if (input.isConnected) input.focus(); }, 0);
            return [input, button("Save", { kind: "primary", onclick: save }), button("Cancel", { onclick: () => this.cancel() })];
        }

        cancel() { this.editing = null; this.views.paint(); }

        async correct(ln, body) {
            try {
                await API.sayProfile(this.id, Object.assign({ field: ln.field }, body));
                this.editing = null;
                await this.again();
            } catch (err) { this.ws.refusal(err); }
        }

        /** The first thing not known here, and, when a free source can say, what it says. */
        gap(g) {
            const found = this.found && this.found.index === g.index && this.found.text === g.text ? this.found : null;
            return h("section.sm-q-card.sm-s-card.sm-s-gap", null,
                h("div.sm-s-gap-head", null, h("div.sm-s-text", { "data-tooltip": [g.detail, g.lookup ? "A search is free." : null].filter(Boolean).join(" ") || null }, g.text),
                    g.lookup && !found ? button(this.looking ? "Looking…" : "Look it up", { disabled: Boolean(this.looking), onclick: () => this.lookUp(g) }) : null),
                found ? h("div.sm-s-found", null, found.rows.length ? found.rows.map((r) => h(r.url ? "a.sm-s-source" : "div.sm-s-source",
                    r.url ? { href: r.url, target: "_blank", rel: "noopener noreferrer" } : null, h("strong", null, r.title), r.detail ? h("span", null, r.detail) : null)) : null,
                found.note ? h("p.sm-s-note", null, found.note) : null) : null);
        }

        async lookUp(g) {
            this.looking = true;
            this.views.paint();
            try {
                const said = await API.lookUp(this.id, g.index);
                this.found = { index: g.index, text: g.text, rows: said.found || [], note: said.note };
            } catch (err) { this.ws.refusal(err); }
            this.looking = false;
            this.views.paint();
        }

        notebook(n) {
            const when = n.at ? window.ScimapQuestions.day(n.at) : "";
            return h("button.sm-s-row.is-notebook", { type: "button", "aria-current": n.id === this.id ? "true" : null,
                onclick: () => (n.id === this.id ? this.views.show("steps") : this.ws.goNotebook(n.id)) },
            icon(n.from ? "branch" : "book", "sm"), h("span.sm-s-text", null, n.title, n.from ? h("small", null, "Started from an opportunity") : null),
            h("span.sm-s-note", null, many(n.steps, "step") + " · " + (n.running ? "running" : when.toLowerCase() === "today" || when === "Yesterday" ? when.toLowerCase() : when)));
        }

        // -- said from here ----------------------------------------------------------------

        /** A small sheet with one or two lines to write. `fields`: [key, label, value, hint, optional]. */
        sheet(title, sub, fields, save) {
            const inputs = fields.map(([key, label, value, hint, optional], i) => {
                const node = h("textarea.sm-input.sm-as-words", { rows: i ? "1" : "2", maxlength: "500", "aria-label": label, placeholder: hint || "", "data-autofocus": i ? null : "1" });
                node.value = value || "";
                return { key, label, node, optional };
            });
            this.ws.dialog((close) => {
                const done = async () => {
                    const missing = inputs.find((i) => !i.optional && !i.node.value.trim());
                    if (missing) { missing.node.focus(); return; }
                    try {
                        await save(Object.fromEntries(inputs.map((i) => [i.key, i.node.value.trim()])));
                        close();
                    } catch (err) { this.ws.refusal(err); }
                };
                return [h("div.sm-dialog-head", null, h("div", null, h("h1", null, title), sub ? h("p", null, sub) : null), iconButton("x", "Close", close)),
                    h("div.sm-dialog-body.sm-s-sheet", null, inputs.map((i) => h("label", null, h("span", null, i.label), i.node))),
                    h("div.sm-dialog-foot", null, button("Cancel", { onclick: close }), button("Save", { kind: "primary", onclick: done }))];
            }, { width: 520 });
        }

        setObjective(o) {
            this.sheet("Objective", "What the study is for. Questions, runs and opportunities are held to it.", [
                ["text", "Objective", o && o.text, "Why do some patients respond to treatment and others not?"],
                ["success", "Answered when", o && o.success, "", true],
                ...(o ? [["why", "Why it changed", "", "", true]] : [])],
            async (given) => { await API.sayStudy(this.id, Object.assign({ do: "objective" }, given)); await this.again(); });
        }

        rename() {
            this.sheet("Rename the study", null, [["text", "Name", this.said.study.title]],
                async (given) => { await API.sayStudy(this.id, Object.assign({ do: "name" }, given)); await this.again(); });
        }

        branch() {
            this.sheet("New notebook", "On the same data, in this study.", [["title", "Name", "", "Macrophages at the tumor edge"]],
                async (given) => { this.ws.goNotebook((await API.branch(this.id, given.title)).notebook); });
        }

        // -- opportunities -----------------------------------------------------------------

        opportunity(o) {
            const act = (does, then) => async () => {
                if (this.busy) return;
                this.busy = o.id;
                this.views.paint();
                try {
                    const said = await API.opportunity(o.notebook, o.id, does);
                    if (then) then(said.made); else await this.again();
                } catch (err) { this.ws.refusal(err); }
                this.busy = null;
                this.views.paint();
            };
            const asks = this.ws.assistant && this.ws.assistant.usable() && this.ws.assistant.canSend();
            const here = o.notebook === this.id;
            const wait = this.busy === o.id;
            return h("section.sm-q-card.sm-o-card", { "data-opportunity": o.id },
                h("h2", null, o.text),
                h("p.sm-o-why", null, o.why ? o.why + " " : "", o.step ? h("button.sm-q-from", { type: "button", onclick: () => (here ? this.views.openStep(o.step.cell_id) : this.ws.goNotebook(o.notebook)) },
                    (o.first === "tested" ? "Tested" : "Observed") + " · " + (here ? "step " + o.step.number : this.said.titles[o.notebook])) : null),
                h("dl.sm-o-ratings", null, o.ratings.map(([name, value, why]) => h("div", { "data-tooltip": why || null }, h("dt", null, name), h("dd", null, value)))),
                o.known.length ? h("p.sm-s-note", null, "Papers: ", o.known.map((k, i) => [i ? ", " : "", h("a", { href: k.url, target: "_blank", rel: "noopener noreferrer", "data-tooltip": k.title },
                    [k.venue, k.year].filter(Boolean).join(" ") || "paper")])) : null,
                h("div.sm-as-actions", null,
                    button("Follow it", { kind: "primary", icon: "branch", disabled: wait, onclick: act("follow", (made) => this.ws.goNotebook(made.notebook)) }),
                    here && o.test && !o.checked && asks ? button("Quick check, 3 credits at most", { disabled: wait, onclick: act("check", (made) => {
                        this.views.show("steps");
                        this.ws.assistant.followOn(made.conversation);
                    }) }) : null,
                    button("Drop", { kind: "quiet", disabled: wait, onclick: act("drop") })));
        }
    }

    // What other files add: whole pages under the home, cards in its grid, buttons at its title.
    const PAGES = {
        opportunities: (home) => [
            h("div.sm-q-title", null, h("h1", { "data-tooltip": "Noticed along the way, not yet followed" }, "Opportunities")),
            home.said.opportunities.length ? home.said.opportunities.map((o) => home.opportunity(o))
                : h("p.sm-q-none", null, "Nothing noticed yet. Another analysis may lead to one.")],
    };
    // What the study's model calls cost by role this week, and the lessons it keeps (server/learning.py).
    PAGES.usage = (home) => {
        const u = home.spent;
        const rows = home.lessonRows;
        const lessonsNote = null;
        return [
            h("div.sm-q-title", null, h("h1", null, "Usage and lessons")),
            h("section.sm-q-card.sm-s-card.sm-u-usage", null,
                h("div.sm-w-head", null, h("h2", null, "Usage this week, by role"), u ? h("span.sm-s-note", null,
                    n1(u.credits) + " credits · " + many(u.calls, "call") + " · " + many(u.failed, "tool") + " failed" + (u.stopped ? " · " + u.stopped + " stopped" : "")) : null),
                !u ? h("p.sm-w-none", null, home.spentFailed || "Reading…")
                    : [h("div.sm-u-row.is-head", null, h("span.sm-u-role", null, "Role"), h("span.sm-u-num", null, "Calls"),
                        h("span.sm-u-num", null, "Credits"), h("span.sm-u-num", null, "Failed")),
                    u.rows.map((r) => h("div.sm-u-row", { "data-role": r.role }, h("span.sm-u-role.sm-s-text", { "data-tooltip": r.does || null }, r.word),
                        h("span.sm-u-num", null, String(r.calls)), h("span.sm-u-num", null, r.credits == null ? "–" : n1(r.credits)), h("span.sm-u-num", null, String(r.failed))))]),
            h("section.sm-q-card.sm-s-card.sm-u-lessons", null,
                h("div.sm-w-head", null, h("h2", { "data-tooltip": "Advice on how to work, never evidence" }, "Lessons"), lessonsNote),
                !rows ? h("p.sm-w-none", null, home.lessonsFailed || "Reading…")
                    : rows.length ? rows.map((l) => h("div.sm-u-lesson", { "data-lesson": l.id },
                        h("div.sm-s-text", { "data-tooltip": [l.from, l.at ? when(l.at) : null, l.scope].filter(Boolean).join(" · ") }, l.text,
                            l.look_again ? h("span.sm-u-look", { "data-tooltip": l.look_again }, icon("refresh", "xs"), h("span", null, "Needs another look")) : null),
                        h("div.sm-u-acts", null, l.can_widen ? link("Use in other studies", () => home.sayLesson({ do: "promote", id: l.id })) : null,
                            link("Forget", () => home.sayLesson({ do: "forget", id: l.id })))))
                        : h("p.sm-w-none", null, "No lessons kept.")),
        ];
    };
    const n1 = (v) => {
        const x = Math.round((Number(v) || 0) * 10) / 10;
        return x.toLocaleString("en-US", { maximumFractionDigits: 1 });
    };
    Home.prototype.openUsage = async function () {
        this.spent = null; this.lessonRows = null; this.spentFailed = null; this.lessonsFailed = null;
        this.go("usage");
        const [spent, lessons] = await Promise.all([
            API.spend(this.id).then((r) => r.page, (err) => { this.spentFailed = "Usage could not be read: " + err.message; return null; }),
            API.lessons(this.id).then((r) => r.rows, (err) => { this.lessonsFailed = "Lessons could not be read: " + err.message; return null; })]);
        if (this.ws.destroyed) return;
        this.spent = spent;
        this.lessonRows = lessons;
        if (this.at === "usage") this.views.paint();
    };
    Home.prototype.sayLesson = async function (body) {
        try {
            this.lessonRows = (await API.sayLesson(this.id, body)).rows;
        } catch (err) { this.ws.refusal(err); }
        if (this.at === "usage") this.views.paint();
    };

    const CARDS = [];
    const EXTRAS = [];
    // What other files read with the home, each `(home) => Promise`, so it opens drawn in one go.
    const LOADS = [];

    return { Home, PAGES, CARDS, EXTRAS, LOADS, link, many };
})();
