/* A folder of images, masks, tables and a sample sheet, on the start page.
 *
 * The folder is read by Plexora's own scan (`/datasets/scan`, the one New
 * Dataset uses) and arranged there (`/arrange`): the rules pair what they can,
 * and BioCognia Intelligence is asked only what is left, when Arrange is
 * pressed. Three things are drawn here: what was found, the arrangement to
 * check and change, and the dataset being made. Every correction goes to the
 * scan and comes back as the whole arrangement, so the page decides nothing.
 *
 * Nothing is made until Create, and no file of the user's is changed. */
window.ScimapArrange = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const NAME = "BioCognia Intelligence";
    const POLL_MS = 500;
    //: Sheet columns shown beside the images; the rest are named under the table.
    const MOST_DETAILS = 5;
    const MOST_CHIPS = 24;

    const plural = (k, word) => n(k) + " " + word + (k === 1 ? "" : "s");
    const last = (path) => String(path || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop();
    const folderOf = (rel) => (String(rel || "").includes("/") ? String(rel).replace(/\/[^/]*$/, "") : "");
    const stem = (name) => String(name || "").replace(/(\.ome)?\.[^.]+$/i, "");
    const wait = (ms) => new Promise((done) => setTimeout(done, ms));
    const mark = () => window.ScimapIcons.intelligence();

    async function call(method, path, body) {
        // eslint-disable-next-line no-undef
        const response = await fetch(plexoraUrl(path), { method,
            headers: body === undefined ? {} : { "Content-Type": "application/json" },
            body: body === undefined ? undefined : JSON.stringify(body) });
        const said = await response.json().catch(() => ({}));
        if (!response.ok) throw Object.assign(new Error(said.error || "Plexora did not answer."), { status: response.status, body: said });
        return said;
    }

    /** "ROI_1 to ROI_5", or the one name. */
    const span = (names) => (names.length > 1 ? stem(names[0]) + " to " + stem(names[names.length - 1]) : names[0] || "");
    /** The one folder the files are in, or nothing. */
    const oneFolder = (rels) => { const all = [...new Set(rels.map(folderOf))]; return all.length === 1 ? all[0] : ""; };

    class Arrange {
        /** `host`: `{ws, name, onReady(kind), onBack(), onOpen(dataset)}`. */
        constructor(host) {
            this.host = host;
            this.ws = host.ws;
            this.found = h("div.sm-arr-found");
            this.review = h("div.sm-arr-review");
            this.gone = false;
            this.view = "found";
            this.money = null;
        }

        /** Read `path`. Resolves to whether there is a study to arrange in it:
         *  images, and cells or more than one sample. */
        async read(path) {
            const started = await call("POST", "/datasets/scan", { paths: [path] });
            this.token = started.token;
            this.name = last(path);
            this.scan = await this.until((s) => !s.pending || (s.progress.stage !== "walking" && !this.maybe(s)));
            if (this.gone) return false;
            if (!this.maybe(this.scan)) { this.stop(); return false; }
            this.paintFound();
            this.money = await call("GET", "/datasets/arrange").catch(() => ({ available: false }));
            await this.arrange({ ask: false });
            return !this.gone;
        }

        maybe(scan) {
            const c = scan.counts || {};
            return c.images > 0 && (c.tables > 0 || c.bundles > 0) && (c.projects > 1 || c.tables > 0);
        }

        async until(done, each) {
            for (;;) {
                const scan = await call("GET", "/datasets/scan/" + this.token);
                if (this.gone || done(scan)) return scan;
                if (each) each(scan);
                await wait(POLL_MS);
            }
        }

        stop() {
            this.gone = true;
            if (this.token) call("POST", "/datasets/scan/" + this.token + "/cancel").catch(() => {});
        }

        async arrange(body) {
            this.working = true;
            if (this.view === "found") this.paintFound(); else this.paintBox();
            try {
                await call("POST", "/datasets/scan/" + this.token + "/arrange", body);
                this.scan = await this.until((s) => s.arrange.status !== "pending", (s) => { this.scan = s; if (this.view === "found") this.paintFound(); });
                if (body.ask !== false) this.money = await call("GET", "/datasets/arrange").catch(() => this.money);
            } catch (err) {
                if (!this.gone) this.ws.toast(err.message);
            }
            this.working = false;
            if (this.gone) return;
            const ask = this.scan.arrange.needs.length && this.money.available && this.money.can_send;
            // What the rules answered in full, or cannot be asked, is there to check at once.
            if (this.view === "found" && ask && body.ask === false) this.paintFound();
            else this.show();
        }

        /** Send a correction; the whole arrangement comes back. */
        async correct(body) {
            try {
                this.scan = await call("POST", "/datasets/scan/" + this.token + "/plan", body);
            } catch (err) { this.ws.toast(err.message); }
            this.paintReview();
        }

        overrides(edit) {
            const o = JSON.parse(JSON.stringify(this.scan.overrides));
            edit(o);
            return this.correct({ overrides: o });
        }

        // -- what was found ------------------------------------------------------------

        paintFound() {
            const s = this.scan, a = s.arrange, c = s.counts;
            const busy = s.pending || this.working;
            const images = s.projects.map((p) => p.image);
            const tables = new Map();
            s.projects.forEach((p) => { if (p.table && p.table.path) tables.set(p.table.path, p.table); });
            const free = (kind) => s.unassigned.filter((u) => u.kind === kind);
            const loose = free("table"), masks = s.projects.map((p) => p.mask).filter((m) => m && m.path);
            const allMasks = [...masks, ...free("mask")].sort((x, y) => x.name.localeCompare(y.name, undefined, { numeric: true }));
            const withCells = s.projects.filter((p) => p.table).length;
            const state = (done, of, word) => (done === of ? this.said(word, true) : busy ? this.said("Checking", null)
                : this.said(done ? n(done) + " of " + n(of) + " matched" : "Not matched yet", false));
            const allTables = [...tables.values(), ...loose];
            const known = a.tables || [];
            const cells = known.reduce((k, t) => k + (t.cells || 0), 0);
            const tool = [...new Set(known.map((t) => t.tool).filter(Boolean))].join(", ");
            const rows = [this.row("image", plural(images.length, "image"), [oneFolder(images.map((i) => i.rel)), span(images.map((i) => i.name).sort((x, y) => x.localeCompare(y, undefined, { numeric: true })))],
                state(withCells, images.length, "Matched to cells"))];
            if (allTables.length) {
                rows.push(this.row("fileTable", plural(allTables.length, "cell table"),
                    [allTables.length === 1 ? allTables[0].name : oneFolder(allTables.map((t) => t.rel)), tool, cells ? plural(cells, "cell") : ""],
                    loose.length ? state(allTables.length - loose.length, allTables.length, "Read") : busy && !a.read ? this.said("Reading", null) : this.said("Read", true)));
            }
            if (allMasks.length) rows.push(this.row("voronoi", plural(allMasks.length, "mask"), [oneFolder(allMasks.map((m) => m.rel)), span(allMasks.map((m) => m.name))], state(masks.length, allMasks.length, "Matched")));
            (a.sheets || []).forEach((sheet) => rows.push(this.row("fileTable", "Sample sheet", [sheet.name],
                state(sheet.used && a.sheet ? a.sheet.matched : 0, images.length, "Matched"))));
            const held = this.found.querySelector("textarea");
            const note = held ? held.value : "", focus = held && document.activeElement === held;
            const parts = [h("div.sm-start-found-head", null, h("span.sm-start-section", null, "Found"),
                s.pending ? h("span.sm-start-quiet", null, n(c.files) + " files read") : null), h("div.sm-arr-list", null, ...rows)];
            const asking = this.working && this.asked;
            if (!s.pending && a.read && a.needs.length && this.money && this.money.can_send && (!this.working || asking)) {
                parts.push(this.messageBox({ label: "Anything to add", placeholder: "Anything to add? Optional.", value: note, word: "Arrange",
                    empty: true, busy: asking, onSend: (text) => { this.asked = true; this.arrange({ note: text || null }); } }));
            }
            if (!busy || asking) {
                parts.push(h("div.sm-arr-foot", null, h("span.sm-start-quiet", null, "Your files are not changed."), h("span.sm-spacer"),
                    h("button.sm-arr-link", { type: "button", onclick: () => this.show() }, "Arrange by hand")));
            }
            this.found.replaceChildren(...parts.filter(Boolean));
            const now = this.found.querySelector("textarea");
            if (now && focus) now.focus();
        }

        row(glyph, title, meta, state) {
            return h("div.sm-arr-row", null, icon(glyph, "sm"), h("strong", null, title), h("span.sm-arr-meta", null, meta.filter(Boolean).join(" · ")), state);
        }

        said(word, ok) {
            return h("span.sm-arr-state" + (ok ? ".is-ok" : ok === null ? ".is-busy" : ".is-open"), null, ok ? icon("check", "sm") : ok === null ? h("span.sm-spin") : null, word);
        }

        // -- the message box ------------------------------------------------------------

        messageBox(o) {
            const input = h("textarea", { rows: "1", "aria-label": o.label, placeholder: o.placeholder, disabled: Boolean(o.busy),
                oninput: () => { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 160) + "px"; ready(); },
                onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!go.disabled) send(); } } });
            input.value = o.value || "";
            const send = () => o.onSend(input.value.trim());
            const go = o.word ? button(o.busy ? "Arranging…" : o.word, { kind: "primary", class: "sm-arr-go", onclick: send })
                : h("button.sm-as-send", { type: "button", "aria-label": "Send", onclick: send }, o.busy ? h("span.sm-spin") : icon("send", "sm"));
            if (o.word && o.busy) go.prepend(h("span.sm-spin"));
            const ready = () => { go.disabled = Boolean(o.busy) || (!o.empty && !input.value.trim()); };
            ready();
            return h("div.sm-arr-box" + (o.busy ? ".is-busy" : ""), { onclick: (e) => { if (e.target === e.currentTarget) input.focus(); } }, input,
                h("div.sm-arr-box-row", null, h("span.sm-spacer"), h("span.sm-arr-brand", null, mark(), h("span", null, NAME)), this.ring(), go));
        }

        ring() {
            const c = this.money || {};
            const known = c.credits !== undefined && c.state !== "offline";
            const label = known ? n(c.credits) + " AI credits left" : "AI credits";
            const node = h("button.sm-as-ring" + (c.state === "low" ? ".is-low" : c.can_send ? "" : ".is-out"), { type: "button", "aria-haspopup": "dialog", "aria-label": label,
                "data-tooltip": label, onclick: (e) => this.creditCard(e.currentTarget),
                html: '<svg viewBox="0 0 18 18" aria-hidden="true"><circle class="sm-as-ring-track" cx="9" cy="9" r="7.6"/><circle class="sm-as-ring-fill" cx="9" cy="9" r="2.8" pathLength="100"/></svg>' });
            node.querySelector(".sm-as-ring-fill").style.strokeDasharray = (c.credits ? Math.max(4, (c.share || 0) * 100) : 0) + " 100";
            return node;
        }

        creditCard(anchor) {
            const c = this.money || {}, link = c.action || c.manage;
            window.ScimapUi.float(anchor, h("div.sm-as-credits", { role: "dialog", "aria-label": "AI credits" },
                h("div.sm-as-credits-head", null, h("strong", null, c.credits !== undefined ? n(c.credits) + " credits left" : "AI credits")),
                h("p", null, c.message || "Arranging a folder is one short call. Folders that match by themselves use no credits."),
                link ? h("div.sm-as-credits-foot", null, this.link(link)) : null), { side: "up" });
        }

        link(action) {
            return h("a.sm-btn.sm-btn-sm", { href: action.url, target: "_blank", rel: "noopener" }, action.label);
        }

        // -- check and change ------------------------------------------------------------

        show() {
            this.view = "review";
            this.asked = false;
            this.host.onReady();
            this.paintReview();
        }

        back() {
            this.view = "found";
            this.host.onBack();
            this.paintFound();
        }

        paintReview() {
            if (this.gone || this.view !== "review") return;
            const s = this.scan, a = s.arrange;
            const held = this.review.querySelector(".sm-arr-name");
            const typed = held && held.dataset.typed === "1" ? held.value : null;
            const name = typed !== null ? typed : a.name || this.name;
            this.title = h("input.sm-arr-name", { type: "text", value: name, "aria-label": "Dataset name", spellcheck: "false",
                "data-typed": typed !== null ? "1" : "0", oninput: (e) => { e.currentTarget.dataset.typed = "1"; this.say(null); this.paintGo(); } });
            this.taken = h("p.sm-arr-taken", { hidden: true, role: "alert" });
            this.go = button("Create dataset notebook", { kind: "primary", onclick: () => this.create() });
            const open = a.needs.length > 0;
            this.boxHost = h("div");
            this.card = h("section.sm-start-card.sm-arr-card", { "aria-label": "The dataset" },
                h("div.sm-arr-top", null, this.title, h("p", null, this.summary()), this.taken),
                this.notice(), this.table(), this.lines(), this.sheet(), ...this.columns(),
                h("div.sm-arr-foot", null, h("span.sm-start-quiet", null, open ? "Masks and the sheet are optional." : "Nothing is made until you press Create."),
                    h("span.sm-spacer"), button("Back", { onclick: () => this.back() }), this.go));
            this.review.replaceChildren(this.card, this.boxHost);
            this.paintBox();
            this.paintGo();
        }

        paintGo() {
            this.go.disabled = Boolean(this.working || this.making) || !this.title.value.trim() || !this.scan.projects.length;
        }

        say(text) {
            this.taken.hidden = !text;
            this.taken.textContent = text || "";
        }

        summary() {
            const s = this.scan, a = s.arrange;
            const masks = s.projects.filter((p) => p.mask).length;
            const cells = Object.values(a.projects).reduce((k, p) => k + (p.cells || 0), 0);
            const who = a.samples.columns.find((c) => /^(patient|case|subject|donor|participant)/i.test(c));
            const people = who ? new Set(Object.values(a.samples.rows).map((r) => r[who]).filter(Boolean)).size : 0;
            return [plural(s.projects.length, "image"), masks ? plural(masks, "mask") : "", cells ? plural(cells, "cell") : "",
                people ? plural(people, who.toLowerCase().replace(/[^a-z].*$/, "")) : ""].filter(Boolean).join(" · ");
        }

        /** Why it was not asked, with the way to go on. */
        notice() {
            const a = this.scan.arrange, m = this.money || {};
            const why = a.problem || (a.needs.length && m.available && !m.can_send ? m : null);
            if (!why || !why.message) return null;
            return h("div.sm-arr-notice", { role: "status" }, h("span", null, why.message), m.action && !m.can_send ? this.link(m.action) : null);
        }

        select(label, value, items, onChange, options) {
            const o = options || {};
            const shown = items.find((i) => i.value === value);
            const node = h("button.sm-arr-pick" + (o.open ? ".is-open-question" : "") + (o.quiet ? ".is-quiet" : "") + (shown || o.open ? "" : ".is-empty"), { type: "button", "aria-label": label, "aria-haspopup": "listbox",
                onclick: () => window.ScimapUi.pickList(node, { title: o.title || "", noun: o.noun || "values", items, value, onChange }) },
                h("span", null, shown ? shown.label : o.none || "Choose"), icon("chevD", "xs"));
            return node;
        }

        /** One slot of one image: its file, changed by picking another. */
        slot(p, slot) {
            const s = this.scan, held = p[slot], word = slot === "mask" ? "mask" : "cell table";
            if (p.kind === "bundle") return h("span.sm-start-quiet", null, held ? "In the run" : "");
            const free = s.unassigned.filter((u) => u.kind === slot);
            // A table of several images' cells is every one's: moved off one it would leave them all.
            if (slot === "table" && held && s.projects.filter((x) => x.table && x.table.path === held.path).length > 1) return h("span.sm-arr-cut", null, held.name);
            // A mask another image holds can be moved here.
            const elsewhere = slot === "mask" ? s.projects.filter((x) => x.id !== p.id && x.mask && x.mask.path) : [];
            const order = (a, b) => a.label.localeCompare(b.label, undefined, { numeric: true });
            const values = free.map((u) => ({ value: u.path, label: u.name })).sort(order);
            if (held && held.path) values.unshift({ value: held.path, label: held.name });
            if (!values.length && !elsewhere.length) return h("span.sm-start-quiet", null, "None");
            if (held && held.path) values.push({ value: "", label: "No " + word });
            if (values.length && elsewhere.length) values.forEach((v) => { v.group = "Available"; });
            values.push(...elsewhere.map((x) => ({ value: x.mask.path, label: x.mask.name, group: "Used by another image" })).sort(order));
            return this.select((slot === "mask" ? "Mask for " : "Cell table for ") + p.name, held ? held.path : null, values,
                (path) => this.overrides((o) => {
                    const drop = (x) => { o.assign = o.assign.filter((i) => i.path !== x || (slot === "table" && i.project !== p.id)); o.detach = o.detach.filter((i) => i !== x); };
                    if (held && held.path && held.path !== path) { drop(held.path); if (!path) o.detach.push(held.path); }
                    if (path) { drop(path); o.assign.push({ path, project: p.id, slot }); }
                }), { open: !held && free.length > 0, quiet: Boolean(held) || !free.length, none: free.length ? "Choose a " + word : "None", noun: slot === "mask" ? "masks" : "tables" });
        }

        table() {
            const s = this.scan, a = s.arrange;
            const details = a.samples.columns.slice(0, MOST_DETAILS);
            const anyMask = s.projects.some((p) => p.mask) || s.unassigned.some((u) => u.kind === "mask");
            const paths = new Set(s.projects.map((p) => p.table && p.table.path).filter(Boolean));
            const anyTable = paths.size > 1 || s.unassigned.some((u) => u.kind === "table");
            const byAi = (slot) => s.projects.some((p) => p[slot] && p[slot].by === "ai");
            const sheetAi = Boolean(a.sheet && a.sheet.by === "ai");
            const head = (word, ai, kind) => h("th" + (kind || ""), { scope: "col" }, h("span", null, word, ai ? mark() : null));
            const rows = s.projects.map((p) => {
                const cells = (a.projects[p.id] || {}).cells;
                return h("tr", null, h("th", { scope: "row", title: p.image.rel }, h("span.sm-arr-cut", null, p.name), p.existing ? h("span.sm-arr-tag", { "data-tooltip": "Already imported. A mask chosen here is added; its table stays as it is." }, "In Plexora") : null),
                    anyMask ? h("td", null, this.slot(p, "mask")) : null, anyTable ? h("td", null, this.slot(p, "table")) : null,
                    ...details.map((c) => h("td", null, h("span.sm-arr-cut", null, (a.samples.rows[p.id] || {})[c] || "—"))),
                    h("td.is-num", null, cells ? n(cells) : p.table ? "" : "None"),
                    h("td.sm-arr-out", null, h("button", { type: "button", "aria-label": "Leave " + p.name + " out", "data-tooltip": "Leave it out",
                        onclick: () => this.overrides((o) => { o.exclude.push(p.image.path); }) }, icon("x", "xs"))));
            });
            const out = s.excluded.filter((e) => !e.folder);
            return h("div.sm-arr-tablebox", null, h("div.sm-arr-scroll", null, h("table.sm-arr-table", null,
                h("thead", null, h("tr", null, head("Image"), anyMask ? head("Mask", byAi("mask")) : null, anyTable ? head("Cell table", byAi("table")) : null,
                    ...details.map((c) => head(c, sheetAi)), head("Cells", false, ".is-num"), h("th.sm-arr-out", { "aria-hidden": "true" }))),
                h("tbody", null, ...rows))),
                a.samples.columns.length > MOST_DETAILS ? h("p.sm-start-quiet", null, "Also kept: " + a.samples.columns.slice(MOST_DETAILS).join(", ") + ".") : null,
                out.length ? h("p.sm-start-quiet", null, "Left out: " + out.map((e) => stem(last(e.path))).join(", ") + ". ",
                    h("button.sm-arr-link", { type: "button", onclick: () => this.overrides((o) => { o.exclude = []; }) }, "Put back")) : null);
        }

        lines() {
            const a = this.scan.arrange;
            const notes = [...a.notes];
            if (a.reply) notes.push({ by: "ai", say: a.reply });
            if (!notes.length) return null;
            return h("ul.sm-arr-lines", { "aria-label": "How it was arranged" }, ...notes.map((note) => h("li" + (note.warning ? ".is-warn" : ""), null,
                h("span.sm-arr-by", null, note.by === "ai" ? mark() : icon(note.warning ? "warning" : note.about === "masks" && note.by === "rule" || /^Not in/.test(note.say) ? "info" : "check", "xs")), h("span", null, note.say))));
        }

        /** The sheet, while its rows are not all matched. */
        sheet() {
            const a = this.scan.arrange;
            if (!a.sheets.length || (a.sheet && !a.needs.includes("sheet"))) return null;
            const used = a.sheets.find((x) => x.used) || a.sheets[0];
            const items = used.columns.map((c) => ({ value: c, label: c }));
            if (a.sheet) items.push({ value: "", label: "Leave the sheet out" });
            return h("div.sm-arr-part", null, h("strong", null, "Sample sheet"), h("div.sm-arr-sheet", null,
                h("span", null, used.name, h("span.sm-start-quiet", null, " · " + used.detail.replace(/^.*· /, ""))), h("span.sm-spacer"),
                h("span.sm-arr-label", null, "Column that names the image"),
                this.select("Column that names the image", a.sheet ? a.sheet.key : null, items,
                    (key) => this.correct({ sheet: key ? { path: used.path, key } : { off: true } }), { open: !a.sheet, noun: "columns" })));
        }

        /** Each kind of table once: tables read alike are corrected together. */
        columns() {
            const groups = new Map();
            this.scan.arrange.tables.forEach((t) => {
                const key = JSON.stringify([t.tool, t.markers, t.roles, t.measure]);
                if (!groups.has(key)) groups.set(key, []);
                groups.get(key).push(t);
            });
            return [...groups.values()].map((group) => this.reading(group));
        }

        reading(group) {
            const t = group[0];
            const all = (change) => this.correct({ columns: Object.fromEntries(group.map((x) => [x.path, change])) });
            const line = (word, value, act) => h("div.sm-arr-line", null, h("span.sm-arr-label", null, word), h("div", null, ...[].concat(value)), act || null);
            const change = (label, fn) => h("button.sm-arr-link", { type: "button", "aria-label": "Change " + label, onclick: (e) => fn(e.currentTarget) }, "Change");
            const candidates = [...new Set([...t.read_as, ...t.markers, ...t.columns])];
            const lines = [line("Markers", t.markers.length ? [...t.markers.slice(0, MOST_CHIPS).map((m) => h("span.sm-arr-chip", null, m)),
                t.n_markers > MOST_CHIPS ? h("span.sm-start-quiet", null, "and " + n(t.n_markers - MOST_CHIPS) + " more") : null].filter(Boolean) : h("span.sm-start-quiet", null, "None found"),
                t.format !== "anndata" ? change("the markers", (anchor) => window.ScimapUi.pickList(anchor, { title: "Markers", noun: "columns", multiple: true, allowEmpty: false,
                    items: candidates, value: t.markers, onChange: (values) => all({ markers: values || candidates }) })) : null)];
            if (t.measure) {
                const word = ([part, stat]) => (part ? part.charAt(0).toUpperCase() + part.slice(1) + " " + stat : stat.charAt(0).toUpperCase() + stat.slice(1));
                lines.push(line("Measured as", this.select("Measured as", JSON.stringify(t.measure), t.measures.map((m) => ({ value: JSON.stringify(m), label: word(m) })),
                    (value) => all({ measure: JSON.parse(value) }), { noun: "measurements" })));
            }
            const role = (word, key) => (t.tool || t.format === "anndata" ? null : change(word, (anchor) => window.ScimapUi.pickList(anchor, { title: word, noun: "columns",
                items: t.columns, value: t.roles[key], onChange: (value) => all({ roles: { [key]: value } }) })));
            const place = [t.roles.x, t.roles.y].filter(Boolean);
            if (t.tool || t.format === "anndata") {
                if (place.length) lines.push(line("Position", place.join(", ")));
            } else {
                lines.push(line("Position", [this.select("X", t.roles.x || null, t.columns.map((c) => ({ value: c, label: c })), (v) => all({ roles: { x: v } }), { open: !t.roles.x, none: "X", noun: "columns" }),
                    this.select("Y", t.roles.y || null, t.columns.map((c) => ({ value: c, label: c })), (v) => all({ roles: { y: v } }), { open: !t.roles.y, none: "Y", noun: "columns" })]));
            }
            const id = t.cell_id;
            const anyMask = this.scan.projects.some((p) => p.mask);
            lines.push(line("Cell ID", id.from === "table" ? [id.column || "In the table", id.checked && id.on_mask === id.checked ? h("span.sm-start-quiet", null, " · the mask's labels") : null].filter(Boolean)
                : id.from === "mask" ? ["Mask label", h("span.sm-start-quiet", null, " · cells sit on their mask in " + n(id.on_mask) + " of " + n(id.checked))]
                    : ["Row number", anyMask || !this.scan.counts.masks ? null : h("span.sm-start-quiet", null, " · the mask label once a mask is chosen")].filter(Boolean), role("the cell ID", "cell_id")));
            const details = t.details.filter((c) => !t.markers.includes(c)).concat(t.read_as.filter((m) => !t.markers.includes(m) && !t.details.includes(m)));
            if (details.length) lines.push(line("Cell details", h("span.sm-arr-details", { title: details.join(", ") }, details.slice(0, 8).join(", ") + (details.length > 8 ? " and " + n(details.length - 8) + " more" : ""))));
            return h("div.sm-arr-part", null, h("div.sm-arr-parthead", null, h("strong", null, "Columns"),
                h("span.sm-start-quiet", null, (group.length > 1 ? plural(group.length, "table") : t.name) + (t.tool ? " · " + t.tool : ""))), h("div.sm-arr-lineslist", null, ...lines));
        }

        paintBox() {
            if (!this.boxHost) return;
            const m = this.money || {};
            if (!m.available || !m.can_send || this.making) { this.boxHost.replaceChildren(); return; }
            this.boxHost.replaceChildren(this.messageBox({ label: "Change something", placeholder: "Change anything, e.g. core 3 is patient P05", value: this.working ? this.sent : "",
                busy: this.working, onSend: (text) => { this.sent = text; this.arrange({ note: text }); this.paintGo(); } }));
        }

        // -- making it ----------------------------------------------------------------------

        async create() {
            if (this.making) return;
            this.making = true;
            this.paintGo();
            this.paintBox();
            this.card.classList.add("is-making");
            this.go.replaceChildren(h("span.sm-spin"), h("span", null, "Creating…"));
            let made = null;
            try {
                await call("POST", "/datasets/scan/" + this.token + "/create", { name: this.title.value.trim() });
                for (;;) {
                    made = await call("GET", "/datasets/scan/" + this.token + "/create");
                    if (made.status !== "pending") break;
                    const done = made.projects.filter((p) => p.status === "created" || p.status === "adopted").length;
                    this.go.lastChild.textContent = "Creating " + n(Math.min(done + 1, made.projects.length || 1)) + " of " + n(made.projects.length || 1) + "…";
                    await wait(POLL_MS);
                }
            } catch (err) {
                this.unmake();
                if (err.status === 409 && err.body.taken) { this.say(err.message + " Choose another name."); this.title.focus(); this.title.select(); } else this.ws.toast(err.message);
                return;
            }
            const failed = made.projects.filter((p) => p.status === "failed");
            if (!made.dataset || (failed.length && failed.length === made.projects.length)) {
                this.unmake();
                this.ws.toast(made.error || (failed[0] && failed[0].error) || "The dataset could not be made.");
                return;
            }
            if (!failed.length) { this.host.onOpen(made.dataset); return; }
            // Some went in and some did not: said before the notebook opens.
            this.card.classList.remove("is-making");
            this.card.replaceChildren(h("div.sm-arr-top", null, h("h2.sm-arr-name", null, made.dataset.name), h("p", null, plural(made.dataset.projects.length, "image") + " added")),
                h("ul.sm-arr-lines", null, ...failed.map((p) => h("li.is-warn", null, h("span.sm-arr-by", null, icon("warning", "xs")), h("span", null, p.name + ": " + p.error)))),
                h("div.sm-arr-foot", null, h("span.sm-spacer"), button("Open the notebook", { kind: "primary", onclick: () => this.host.onOpen(made.dataset) })));
        }

        unmake() {
            this.making = false;
            const name = this.title.value;
            this.paintReview();
            this.title.value = name;
            this.title.dataset.typed = "1";
            this.paintGo();
        }
    }

    return { Arrange };
})();
