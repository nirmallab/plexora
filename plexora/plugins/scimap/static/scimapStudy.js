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

    const badge = (b) => window.ScimapQuestions.badge(b.word, b.tone);
    const many = (n, one, more) => n + " " + (n === 1 ? one : more || one + "s");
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
                h("span.sm-spacer"), ...EXTRAS.map((fn) => fn(this))),
                this.objective(s.objective),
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
            return h("button.sm-s-row", { type: "button", onclick: go }, h("span.sm-s-text", null, r.text,
                r.detail || other ? h("small", null, [r.detail, other ? "In " + this.said.titles[r.notebook] : null].filter(Boolean).join(" ")) : null), badge(r.badge));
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
            h("div.sm-q-title", null, h("div", null, h("h1", null, "Opportunities"), h("p", null, "Noticed along the way, not yet followed"))),
            home.said.opportunities.length ? home.said.opportunities.map((o) => home.opportunity(o))
                : h("p.sm-q-none", null, "Nothing noticed yet. Another analysis may lead to one.")],
    };
    const CARDS = [];
    const EXTRAS = [];
    // What other files read with the home, each `(home) => Promise`, so it opens drawn in one go.
    const LOADS = [];

    return { Home, PAGES, CARDS, EXTRAS, LOADS, link, many };
})();
