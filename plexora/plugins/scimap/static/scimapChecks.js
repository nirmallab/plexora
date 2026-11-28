// Prepare's checks, drawn: what is wrong with the prepared data, which steps
// it stops, and the fix in place. And Edit data settings, the one dialog
// that changes what Prepare decided (positions, image matching, unmeasured
// values) without preparing again.
//
// The report is the server's (server/validate.py, `view.checks`): errors and
// warnings stand open, notes fold away. Before the data is prepared there is
// no report yet, so the setup hands over the problems it can see itself
// (`fromProblems`), drawn the same way. Every fix that changes a setting goes
// through `apply`: the steps it would mark "Data changed" are listed first
// (`/settings/preview`), nothing is deleted and nothing reruns.
//
// Public:
//   ScimapChecks.panel(ws, report, options)   the issue list
//   ScimapChecks.mapping(ws, rows, options)   Project / image file / table value / display / status
//   ScimapChecks.apply(ws, changes, options)  preview, confirm, apply
//   ScimapSettings.open(ws, {focus})          the Edit data settings dialog
window.ScimapChecks = (function () {
    "use strict";
    const { h, icon, button } = window.ScimapDom;
    const Kit = () => window.ScimapKit;

    // -- the shared helpers, with a fallback while a page lacks them --------------

    const fmt = {
        count: (v) => (window.ScimapFormat ? window.ScimapFormat.count(v) : window.ScimapDom.n(v)),
        exact: (v) => (window.ScimapFormat ? window.ScimapFormat.exact(v) : window.ScimapDom.n(v)),
        node: (v, noun, o) => {
            if (window.ScimapFormat && window.ScimapFormat.countNode) return window.ScimapFormat.countNode(v, noun, o);
            const plural = noun ? (Number(v) === 1 ? noun : ((o && o.plural) || noun + "s")) : "";
            return h("span.sm-count", null, window.ScimapDom.n(v) + (plural ? " " + plural : ""));
        },
        pct: (share) => (share === null || share === undefined ? "—" : (share * 100 >= 99.95 || share * 100 < 0.05 || share * 100 >= 10
            ? Math.round(share * 100) : (share * 100).toFixed(1)) + "%"),
    };

    /** A refusal drawn by the page's one error view; a plain card when it is missing. */
    function refusal(err, options) {
        if (window.ScimapError && window.ScimapError.node) return window.ScimapError.node(err, options);
        const e = err || {};
        return h("div.sm-err", { role: "status" }, h("span.sm-err-icon", null, icon("warning", "sm")),
            h("div.sm-err-text", null, e.title ? h("strong.sm-err-title", null, e.title) : null,
                h("p.sm-err-message", null, e.message || String(e))));
    }

    function workspace(ws) { return ws || window.__scimap; }
    // Edit data settings is defined below this module; reached when a fix is pressed.
    const settings = { open: (ws, o) => window.ScimapSettings.open(ws, o) };

    // The server calls; ScimapApi carries them, and this keeps working on a
    // page whose ScimapApi is older.
    async function call(method, path, body) {
        const API = window.ScimapApi;
        const response = await fetch(API.url(path), { method, headers: body === undefined ? {} : { "Content-Type": "application/json" },
            body: body === undefined ? undefined : JSON.stringify(body) });
        let payload = null;
        try { payload = await response.json(); } catch (_) { payload = null; }
        if (!response.ok || (payload && payload.success === false)) throw new API.Refusal(response.status, payload);
        return payload || {};
    }
    const nbPath = (ws, rest) => "/api/notebooks/" + encodeURIComponent(ws.notebookId || ws.view.notebook.id) + rest;
    const api = {
        settings: (ws) => (window.ScimapApi.settings ? window.ScimapApi.settings(ws.view.notebook.id) : call("GET", nbPath(ws, "/settings"))),
        preview: (ws, changes) => (window.ScimapApi.previewSettings ? window.ScimapApi.previewSettings(ws.view.notebook.id, changes)
            : call("POST", nbPath(ws, "/settings/preview"), { changes })),
        apply: (ws, changes) => (window.ScimapApi.applySettings ? window.ScimapApi.applySettings(ws.view.notebook.id, changes)
            : call("POST", nbPath(ws, "/settings"), { changes })),
        again: (ws) => call("POST", nbPath(ws, "/checks"), {}),
    };

    function toolName(ws, id) {
        const t = (ws && ws.tools && ws.tools[id]) || null;
        return t ? t.name : id;
    }

    function ago(seconds) {
        const s = Math.max(0, Date.now() / 1000 - seconds);
        if (s < 60) return "just now";
        if (s < 3600) return Math.round(s / 60) + " min ago";
        if (s < 86400) return Math.round(s / 3600) + " h ago";
        return Math.round(s / 86400) + " d ago";
    }

    // -- turning the setup's own problems into issues ---------------------------------

    /** The setup's problems (before Prepare, or settled by preparing again) as issues. */
    function fromProblems(problems) {
        return (problems || []).map((p, i) => ({
            id: "setup." + i, level: "error", title: p.text, detail: "", counts: {}, blocks: [],
            fix: p.licence ? { kind: "licence" } : p.step && p.step !== "review" ? { kind: "setup", step: p.step, group: p.group } : null,
        }));
    }

    /** The errors that stop Prepare: anything the setup sees, and a check whose fix is a setting. */
    function blocking(issues) {
        return (issues || []).filter((i) => i.level === "error" &&
            (!i.fix || ["setup", "licence", "images", "coords", "policy"].includes(i.fix.kind) || String(i.id).indexOf("setup.") === 0));
    }

    // -- the issue list ------------------------------------------------------------

    /**
     * The checks as a card.
     *   report    {issues, deep, deep_at, outdated, partial} (view.checks), or {issues} alone
     *   options   {title, ready: {title, text}, compact, onSetup(step, group), prepared, onChanged}
     */
    function panel(ws, report, options) {
        ws = workspace(ws);
        const o = options || {};
        const r = report || { issues: [] };
        const issues = r.issues || [];
        const errors = issues.filter((i) => i.level === "error");
        const warnings = issues.filter((i) => i.level === "warning");
        const notes = issues.filter((i) => i.level === "info");
        const root = h("section.sm-chk" + (o.compact ? ".is-compact" : "") + (errors.length ? ".is-error" : warnings.length ? ".is-warn" : ".is-ok"),
            { "aria-label": "Checks", "data-guide": "prepare.checks" });

        // The head: one sentence for the whole state, and Check again.
        const tone = errors.length ? "error" : warnings.length ? "warn" : "ok";
        const title = errors.length ? (errors.length === 1 ? "1 problem to fix" : errors.length + " problems to fix")
            : warnings.length ? (warnings.length === 1 ? "1 thing to check" : warnings.length + " things to check")
                : (o.ready && o.ready.title) || "No problems found";
        const sub = errors.length ? (o.blockedText || "Fix these and the steps they stop can run.") +
            (warnings.length ? " " + (warnings.length === 1 ? "1 more thing" : warnings.length + " more things") + " to check below." : "")
            : warnings.length ? "The analysis can run; these may change what it shows."
                : (o.ready && o.ready.text) || (r.deep ? "Every check passed." : "");
        const again = o.prepared && r.deep !== undefined ? h("button.sm-btn.sm-btn-sm.sm-btn-quiet.sm-chk-again", { type: "button",
            "data-tooltip": "Read the data again and check it", onclick: (e) => checkAgain(ws, e.currentTarget, o) },
        icon("refresh", "xs"), h("span", null, "Check again")) : null;
        root.append(h("header.sm-chk-head", null,
            h("span.sm-chk-head-icon.is-" + tone, { "aria-hidden": "true" }, icon(tone === "ok" ? "check" : "warning", "sm")),
            h("div.sm-chk-head-text", null, h("strong", null, title), sub ? h("span", null, sub) : null),
            again));

        if (r.outdated) {
            root.append(h("p.sm-chk-banner", null, icon("info", "xs"),
                h("span", null, "The data changed since it was checked. Check again to bring this up to date.")));
        }
        const list = h("div.sm-chk-list");
        errors.concat(warnings).forEach((issue) => list.append(row(ws, issue, o)));
        if (list.childNodes.length) root.append(list);
        if (notes.length) {
            const fold = Kit().fold({ label: notes.length === 1 ? "1 note" : notes.length + " notes",
                hint: "For information; nothing to fix", open: false,
                content: () => {
                    const box = h("div.sm-chk-list.is-notes");
                    notes.forEach((issue) => box.append(row(ws, issue, o)));
                    return box;
                } });
            root.append(h("div.sm-chk-notes", null, fold.node));
        }
        // When the deep checks were made, and what is still to come.
        const foot = [];
        if (o.prepared && r.deep && r.deep_at) foot.push("Checked " + ago(r.deep_at));
        if (o.prepared && r.deep === false) foot.push("Missing values and positions on the image are checked when the data is prepared again, or with Check again.");
        if (!o.prepared && o.before) foot.push("Missing values, duplicate ids and positions on the image are checked when the data is prepared.");
        if (r.partial) foot.push("A large file: the values were checked on part of it.");
        if (foot.length) root.append(h("p.sm-chk-foot", null, foot.join(" · ")));
        return root;
    }

    function row(ws, issue, o) {
        const level = issue.level;
        const counts = issue.counts || {};
        const facts = [];
        if (counts.cells) facts.push(h("span.sm-chk-fact", null, fmt.node(counts.cells, "cell")));
        if (counts.entries && !counts.cells) facts.push(h("span.sm-chk-fact", null, fmt.node(counts.entries, "value")));
        const blocks = (issue.blocks || []).filter(Boolean);
        if (blocks.length && level === "error") {
            facts.push(h("span.sm-chk-fact.is-blocks", { "data-tooltip": blocks.map((b) => toolName(ws, b)).join(", ") },
                icon("lock", "xs"), "Stops " + (blocks.length <= 2 ? blocks.map((b) => toolName(ws, b)).join(" and ") : blocks.length + " steps")));
        }
        return h("div.sm-chk-row.is-" + level, { "data-issue": issue.id },
            h("span.sm-chk-mark", { "aria-label": level === "error" ? "Problem" : level === "warning" ? "Check" : "Note" },
                icon(level === "info" ? "info" : "warning", "xs")),
            h("div.sm-chk-text", null,
                h("strong", null, issue.title),
                issue.detail ? h("p", null, issue.detail) : null,
                facts.length ? h("div.sm-chk-facts", null, facts) : null),
            h("div.sm-chk-fix", null, fixFor(ws, issue, o)));
    }

    // -- the fixes, by fix.kind ----------------------------------------------------------

    function fixFor(ws, issue, o) {
        const fix = issue.fix;
        if (!fix) return null;
        const small = (label, onclick, extra) => h("button.sm-btn.sm-btn-sm" + (extra || ""), { type: "button", onclick }, h("span", null, label));
        switch (fix.kind) {
        case "setup":
            return o.onSetup ? small("Fix", () => o.onSetup(fix.step, fix.group)) : null;
        case "licence":
            return small("Add license", () => ws.licenceDialog && ws.licenceDialog());
        case "images":
            if (fix.project) return pickImageFor(ws, fix.project, o);
            if (fix.value) return pickProjectFor(ws, fix.value, o);
            return issue.level === "info" ? link("Review matching", () => settings.open(ws, { focus: "images" }))
                : small("Match images…", () => settings.open(ws, { focus: "images" }));
        case "coords":
            return small("Choose positions…", () => settings.open(ws, { focus: "coords" }));
        case "pixel_size":
            return small("Set pixel size…", () => ws.openSetup && ws.openSetup("columns"));
        case "markers":
            return small("Choose markers…", () => ws.openSetup && ws.openSetup("preprocess"));
        case "policy": {
            const now = ((ws.view && ws.view.working) || {}).invalid_policy || "leave_out";
            if (now === "keep" || issue.level !== "info") {
                return small("Leave them out", () => apply(ws, { policy: "leave_out" }, { done: "Unmeasured cells are left out of new results.", onDone: o.onChanged }));
            }
            return link("Change…", () => settings.open(ws, { focus: "policy" }));
        }
        default:
            return null;
        }
    }

    function link(label, onclick) {
        return h("button.sm-btn-link.sm-chk-link", { type: "button", onclick }, label);
    }

    /** "Which image of the table is this project?": the project's own values. */
    function pickImageFor(ws, project, o) {
        const node = h("button.sm-btn.sm-btn-sm.sm-btn-primary", { type: "button", "aria-haspopup": "listbox",
            onclick: async () => {
                let images;
                try { images = (await api.settings(ws)).settings.images; } catch (err) { ws.toast(err.message); return; }
                const info = (images.projects || {})[project] || {};
                const entries = (images.entries || []).filter((e) => (info.values || []).includes(e.value));
                window.ScimapUi.pickList(node, { title: "The image " + project + " shows", noun: "values",
                    items: entries.map((e) => ({ value: e.value, label: e.value + (e.n_cells ? " · " + fmt.count(e.n_cells) + " cells" : "") })),
                    value: info.primary || null,
                    onChange: (value) => apply(ws, { images: { primary: { [project]: value } } },
                        { done: project + " shows " + value + ".", onDone: o.onChanged }) });
            } }, h("span", null, "Choose the image"), icon("chevD", "xs"));
        return node;
    }

    /** "This value is no project": which project its cells belong to. */
    function pickProjectFor(ws, value, o) {
        const projects = (ws.view.notebook.context || {}).projects || [];
        const node = h("button.sm-btn.sm-btn-sm", { type: "button", "aria-haspopup": "listbox",
            onclick: () => window.ScimapUi.pickList(node, { title: value + " belongs to", noun: "projects",
                items: projects.map((p) => ({ value: p, label: p })),
                onChange: (project) => apply(ws, { images: { values: { [value]: project } } },
                    { done: value + " is " + project + ".", onDone: o.onChanged }) }) },
        h("span", null, "Choose the project"), icon("chevD", "xs"));
        return node;
    }

    async function checkAgain(ws, btn, o) {
        btn.disabled = true;
        const label = btn.querySelector("span");
        const was = label.textContent;
        label.textContent = "Checking…";
        btn.classList.add("is-busy");
        try {
            const answer = await api.again(ws);
            ws.apply(answer.view);
            ws.toast("Checked the data again.");
            if (o.onChanged) o.onChanged();
        } catch (err) {
            if (window.ScimapError) window.ScimapError.dialog(ws, err); else ws.toast(err.message);
        } finally {
            if (btn.isConnected) { btn.disabled = false; label.textContent = was; btn.classList.remove("is-busy"); }
        }
    }

    // -- applying a change: the steps it marks first ------------------------------------

    /**
     * Apply `changes` (`{coords | images | policy}`). When steps would be
     * marked "Data changed", they are listed and the person confirms.
     *   options {done: toast text, onDone(view), quiet: no confirm when nothing is affected}
     */
    async function apply(ws, changes, options) {
        ws = workspace(ws);
        const o = options || {};
        let affected = [];
        try {
            affected = (await api.preview(ws, changes)).affected || [];
        } catch (err) {
            if (window.ScimapError) window.ScimapError.dialog(ws, err); else ws.toast(err.message);
            return null;
        }
        if (affected.length) {
            const ok = await confirmAffected(ws, affected);
            if (!ok) return null;
        }
        try {
            const answer = await api.apply(ws, changes);
            ws.apply(answer.view);
            ws.toast((o.done || "Data settings saved.") + (affected.length ? " " + affectedLine(affected) : ""));
            if (o.onDone) o.onDone(answer.view);
            return answer.view;
        } catch (err) {
            if (window.ScimapError) window.ScimapError.dialog(ws, err); else ws.toast(err.message);
            return null;
        }
    }

    function affectedLine(affected) {
        return affected.length === 1 ? "1 step says Data changed." : affected.length + " steps say Data changed.";
    }

    function affectedList(affected) {
        return h("ul.sm-chk-affected", null, affected.map((a) => h("li", null,
            h("span.sm-chk-affected-name", null, a.name || a.tool),
            a.facet ? h("span.sm-chk-affected-why", null, facetWords(a.facet)) : null)));
    }

    function facetWords(facet) {
        const f = String(facet || "");
        if (f === "coords") return "reads the positions";
        if (f === "images") return "reads the image names";
        if (f === "policy") return "reads the measured cells";
        if (f === "markers") return "reads the markers";
        if (f.indexOf("matrix") === 0) return "reads the values";
        return "reads " + f;
    }

    function confirmAffected(ws, affected) {
        return new Promise((resolve) => {
            let settled = false;
            const finish = (v, close) => { if (!settled) { settled = true; resolve(v); } if (close) close(); };
            ws.dialog((close) => [
                h("div.sm-dialog-head", null, h("div", null, h("h1", null, affected.length === 1 ? "1 step will say Data changed" : affected.length + " steps will say Data changed"),
                    h("p", null, "Their results stay as they are until you run them again. Nothing is deleted."))),
                h("div.sm-dialog-body", null, affectedList(affected)),
                h("div.sm-dialog-foot", null, button("Cancel", { onclick: () => finish(false, close) }),
                    button("Apply", { kind: "primary", onclick: () => finish(true, close) })),
            ], { width: 460, onClose: () => finish(false) });
        });
    }

    // -- the image mapping table ---------------------------------------------------------

    /**
     * Project / image file / table image value / display name / status.
     *   rows     [{project, file, value, display, status, n_cells, primary, several}]
     *   options  {editable: {projects, onValue(value, project), onPrimary(project, value)}, column}
     */
    function mapping(ws, rows, options) {
        const o = options || {};
        const table = h("div.sm-map", { role: "table", "aria-label": "Images and projects" });
        table.append(h("div.sm-map-row.is-head", { role: "row" },
            h("span", { role: "columnheader" }, "Project"),
            h("span", { role: "columnheader" }, "Image file"),
            h("span", { role: "columnheader" }, o.column ? h("span", null, "Table value ", h("code", null, o.column)) : "Table image value"),
            h("span", { role: "columnheader" }, "Shown as"),
            h("span", { role: "columnheader" }, "Status")));
        rows.forEach((r) => table.append(mapRow(r, o)));
        if (!rows.length) table.append(h("div.sm-map-empty", null, "No images yet."));
        return table;
    }

    const STATUS = {
        matched: ["ok", "Matched", "check"],
        linked: ["ok", "Chosen by you", "check"],
        assumed: ["muted", "Read as the project", null],
        unmatched: ["warn", "No project", "warning"],
        unresolved: ["warn", "Choose the image", "warning"],
        none: ["warn", "No cells", "warning"],
        planned: ["muted", "Written by Prepare", null],
        later: ["muted", "Read when prepared", null],
    };

    function mapRow(r, o) {
        const [tone, words, ic] = STATUS[r.status] || ["muted", r.status || "—", null];
        const edit = o.editable;
        let projectCell = r.project ? h("strong", { title: r.project }, r.project) : h("span.sm-muted", null, "—");
        if (edit && (edit.projects || []).length > 1 && r.value && (r.status === "unmatched" || r.status === "assumed" || r.status === "linked" || r.status === "matched")) {
            const pick = Kit().select({ value: r.project || "", items: (edit.projects || []).map((p) => ({ value: p, label: p })),
                empty: "Choose a project", title: r.value + " belongs to", noun: "projects", label: "Project of " + r.value,
                onChange: (v) => edit.onValue(r.value, v) });
            pick.node.classList.add("is-compact");
            projectCell = pick.node;
        }
        const valueCell = r.value
            ? h("span.sm-map-value", null,
                edit && r.several ? h("button.sm-map-primary" + (r.primary ? ".is-on" : ""), { type: "button", role: "radio",
                    "aria-checked": String(Boolean(r.primary)), "aria-label": "Show " + r.value + " on " + r.project + "'s image",
                    "data-tooltip": r.primary ? "Shown on " + r.project + "'s image" : "Show this one on " + r.project + "'s image",
                    onclick: () => edit.onPrimary(r.project, r.value) }) : null,
                h("code", { title: r.value }, r.value),
                r.several && r.primary && !edit ? h("span.sm-map-tag", null, "on the image") : null,
                r.n_cells ? h("span.sm-map-n", null, fmt.node(r.n_cells)) : null)
            : h("span.sm-muted", null, r.status === "later" ? "—" : "None");
        const file = r.file ? h("span.sm-map-file", { "data-tooltip": window.ScimapDom.tildePath(r.file) }, String(r.file).split(/[\\/]/).pop())
            : h("span.sm-muted", null, "No image");
        return h("div.sm-map-row" + (r.status === "unmatched" || r.status === "unresolved" || r.status === "none" ? ".is-warn" : ""), { role: "row" },
            h("span.sm-map-project", { role: "cell" }, projectCell),
            h("span", { role: "cell" }, file),
            h("span", { role: "cell" }, valueCell),
            h("span.sm-map-display", { role: "cell" }, r.display ? r.display : h("span.sm-muted", null, "—")),
            h("span", { role: "cell" }, Kit().pill(tone, words, ic)));
    }

    /** `{project: image file path}` from the setup's data rows (`/data`). */
    function imageFiles(rows) {
        const out = {};
        (rows || []).forEach((r) => {
            const image = r && r.image;
            const src = typeof image === "string" ? image : image && (image.src || image.path);
            if (src) out[r.project] = String(src);
        });
        return out;
    }

    /** Rows for the table from the server's image map (`settings.images`), with image files from the setup's data. */
    function rowsFromMap(images, files) {
        const out = [];
        const map = images || { entries: [], projects: {} };
        const projects = map.projects || {};
        const filed = files || {};
        (map.entries || []).forEach((e) => {
            const info = e.project ? projects[e.project] || {} : {};
            const several = (info.values || []).length > 1;
            let status = e.status;
            if (e.project && info.status === "unresolved") status = "unresolved";
            out.push({ project: e.project, value: e.value, display: e.display, status, n_cells: e.n_cells,
                file: e.project ? filed[e.project] : null, several, primary: several && info.primary === e.value });
        });
        Object.keys(projects).forEach((p) => {
            if (projects[p].status === "none") out.push({ project: p, value: null, display: null, status: "none", file: filed[p] });
        });
        return out;
    }

    return { panel, mapping, rowsFromMap, imageFiles, apply, fromProblems, blocking, refusal, fmt, api, affectedList, facetWords };
})();


// -- Edit data settings ------------------------------------------------------------------------
//
// One dialog of cards over what Prepare decided: which columns hold the cell
// positions (any numeric obs pair, or an obsm key), which project each
// image value of the table is, and what happens to cells with unmeasured
// values. The changes are collected and applied together; before that the
// steps they would mark are listed under the cards.
window.ScimapSettings = (function () {
    "use strict";
    const { h, icon, button } = window.ScimapDom;
    const C = () => window.ScimapChecks;
    const Kit = () => window.ScimapKit;

    function open(ws, options) {
        ws = ws || window.__scimap;
        if (!ws) return null;
        const o = options || {};
        const working = (ws.view && ws.view.working) || {};
        if (!working.exists) {
            ws.toast("Prepare the data first; its settings are made there.");
            return null;
        }
        const state = { settings: null, files: {}, changes: {}, preview: null, timer: null, seq: 0, closed: false };
        const body = h("div.sm-dialog-body.sm-set-body", null, h("div.sm-set-loading", null, h("span.sm-spin"), "Reading the data settings…"));
        const note = h("div.sm-set-note", { role: "status", "aria-live": "polite" });
        const applyBtn = button("Apply", { kind: "primary", disabled: true, onclick: () => commit() });
        let close = null;

        close = ws.dialog((done) => [
            h("div.sm-dialog-head.sm-set-head", null,
                h("div", null, h("h1", null, "Edit data settings"),
                    h("p", null, "How the prepared data is read. Changes re-point it in place: nothing is deleted and nothing reruns.")),
                h("button.sm-icon-btn", { type: "button", "aria-label": "Close", "data-tooltip": "Close  Esc", onclick: () => done() }, icon("x"))),
            body,
            h("div.sm-dialog-foot.sm-set-foot", null, note, button("Cancel", { onclick: () => done() }), applyBtn),
        ], { width: 780, onClose: () => { state.closed = true; clearTimeout(state.timer); } });

        Promise.all([C().api.settings(ws), window.ScimapApi.data(ws.view.notebook.id).catch(() => null)]).then(([a, d]) => {
            if (state.closed) return;
            state.settings = a.settings || {};
            state.files = C().imageFiles((d && d.data && d.data.rows) || []);
            paint();
            if (o.focus) {
                const card = body.querySelector('[data-card="' + o.focus + '"]');
                if (card) {
                    card.scrollIntoView({ block: "nearest" });
                    card.classList.add("is-focus");
                    setTimeout(() => card.classList.remove("is-focus"), 1600);
                }
            }
        }).catch((err) => {
            if (state.closed) return;
            body.innerHTML = "";
            body.append(C().refusal(err, { ws, where: "dialog" }));
        });

        function changed() { return Object.keys(state.changes).length > 0; }

        function set(key, value) {
            if (value === undefined || value === null) delete state.changes[key];
            else state.changes[key] = value;
            applyBtn.disabled = !changed();
            paint();
            schedulePreview();
        }

        function schedulePreview() {
            clearTimeout(state.timer);
            note.innerHTML = "";
            if (!changed()) { note.append(h("span.sm-muted", null, "No changes yet")); return; }
            note.append(h("span.sm-spin"), h("span", null, "Finding the steps this changes…"));
            const seq = ++state.seq;
            state.timer = setTimeout(async () => {
                try {
                    const a = await C().api.preview(ws, state.changes);
                    if (seq !== state.seq || state.closed) return;
                    state.preview = a.affected || [];
                    paintNote();
                } catch (err) {
                    if (seq !== state.seq || state.closed) return;
                    note.innerHTML = "";
                    note.append(h("span.sm-set-note-warn", null, icon("warning", "xs"), err.message));
                    applyBtn.disabled = true;
                }
            }, 300);
        }

        function paintNote() {
            note.innerHTML = "";
            const affected = state.preview || [];
            applyBtn.disabled = !changed();
            if (!affected.length) {
                note.append(icon("check", "xs"), h("span", null, "No step reads this yet; nothing will say Data changed."));
                return;
            }
            const names = affected.map((a) => a.name || a.tool);
            note.append(icon("info", "xs"), h("span", null, (affected.length === 1 ? "1 step will say " : affected.length + " steps will say ") + "Data changed: ",
                h("strong", null, names.slice(0, 3).join(", ") + (names.length > 3 ? " and " + (names.length - 3) + " more" : ""))));
            note.setAttribute("data-tooltip", affected.map((a) => (a.name || a.tool) + " " + C().facetWords(a.facet)).join("\n"));
        }

        async function commit() {
            if (!changed()) return;
            applyBtn.disabled = true;
            const label = applyBtn.querySelector("span");
            label.textContent = "Applying…";
            try {
                const answer = await C().api.apply(ws, state.changes);
                ws.apply(answer.view);
                const affected = state.preview || [];
                const queued = state.changes.coords && state.changes.coords.obsm;
                ws.toast(queued ? "Copying the positions from obsm; the notebook updates when it finishes."
                    : "Data settings saved." + (affected.length ? " " + (affected.length === 1 ? "1 step says" : affected.length + " steps say") + " Data changed." : ""));
                close();
            } catch (err) {
                label.textContent = "Apply";
                applyBtn.disabled = false;
                const top = body.querySelector(".sm-set-error");
                if (top) top.remove();
                body.prepend(h("div.sm-set-error", null, C().refusal(err, { ws, where: "dialog" })));
                body.scrollTop = 0;
            }
        }

        function paint() {
            const s = state.settings;
            if (!s) return;
            const scroll = body.scrollTop;
            body.innerHTML = "";
            body.append(coordsCard(s), imagesCard(s), policyCard());
            body.scrollTop = scroll;
        }

        // -- positions --------------------------------------------------------------------

        function coordsCard(s) {
            const coords = s.coords || {};
            const pairs = coords.pairs || [];
            const obsm = coords.obsm || [];
            const pending = state.changes.coords || null;
            const chosen = pending ? (pending.obsm ? "obsm:" + pending.obsm : pending.x_column + "|" + pending.y_column)
                : coords.x_column + "|" + coords.y_column;
            const unit = pending ? pending.unit : (coords.unit || "px");
            const list = h("div.sm-set-options", { role: "radiogroup", "aria-label": "Columns that hold the positions" });
            const choose = (key, change) => {
                const current = coords.x_column + "|" + coords.y_column;
                if (key === current && (change.unit || "px") === (coords.unit || "px")) set("coords", null);
                else set("coords", change);
            };
            pairs.forEach((p) => {
                const key = p.x_column + "|" + p.y_column;
                list.append(option({ on: key === chosen, current: p.current,
                    title: h("span.sm-set-pair", null, h("code", null, p.x_column), h("span.sm-muted", null, " · "), h("code", null, p.y_column)),
                    tag: p.unit ? h("span.sm-set-unit", null, p.unit === "um" ? "µm" : "px") : null,
                    facts: pairFacts(p),
                    onPick: () => choose(key, { x_column: p.x_column, y_column: p.y_column, unit: p.unit || unit }) }));
            });
            obsm.forEach((m) => {
                const key = "obsm:" + m.key;
                list.append(option({ on: key === chosen,
                    title: h("span.sm-set-pair", null, h("code", null, "obsm[\"" + m.key + "\"]")),
                    tag: m.unit ? h("span.sm-set-unit", null, m.unit === "um" ? "µm" : "px") : null,
                    facts: [h("span.sm-muted", null, "Copied into two new columns; nothing is overwritten")],
                    onPick: () => set("coords", { obsm: m.key, axes: [0, 1], unit: m.unit || unit }) }));
            });
            const unitSeg = window.ScimapUi.segmented({ label: "Unit of the positions", value: unit,
                choices: [{ value: "px", label: "Pixels" }, { value: "um", label: "Micrometres" }],
                onChange: (v) => {
                    const base = pending || { x_column: coords.x_column, y_column: coords.y_column };
                    choose(base.obsm ? "obsm:" + base.obsm : base.x_column + "|" + base.y_column, Object.assign({}, base, { unit: v }));
                } });
            const empty = !pairs.length && !obsm.length;
            const shownSel = pending ? Object.assign({}, pending)
                : { x_column: coords.x_column, y_column: coords.y_column, unit: coords.unit || "px" };
            return Kit().card({ title: "Cell positions", icon: "crosshair", className: "sm-set-card", attrs: { "data-card": "coords" },
                desc: "The columns that hold each cell's x and y. Spatial steps and the image overlay read them." },
            h("div.sm-kit-card-body", null,
                h("div.sm-set-coords", null,
                    empty ? h("p.sm-set-empty", null, "No pair of number columns looks like positions.") : list,
                    empty ? null : pointsPanel(s, shownSel)),
                h("div.sm-set-line", null, h("span.sm-set-line-k", null, "Unit"), unitSeg.node,
                    h("span.sm-set-hint", null, "Check where the cells land."))));
        }

        // -- where a pair puts the cells, drawn over the image ---------------------------

        /** The images a preview can be drawn on: each project's own image value. */
        function previewImages(s) {
            const projects = ((s.images || {}).projects) || {};
            const entries = ((s.images || {}).entries) || [];
            return Object.keys(projects).map((p) => {
                const value = projects[p].primary;
                if (!value) return null;
                const e = entries.find((x) => x.value === value) || {};
                return { value, project: p, label: e.display || p };
            }).filter(Boolean);
        }

        function pointsKey(sel, image) {
            return [sel.obsm ? "obsm:" + sel.obsm + ":" + (sel.axes || [0, 1]).join(",") : sel.x_column + "|" + sel.y_column,
                sel.unit || "px", image || ""].join("~");
        }

        function pointsPanel(s, sel) {
            const imgs = previewImages(s);
            const P = state.points || (state.points = { cache: {}, image: null, seq: 0 });
            if (!P.image || !imgs.some((i) => i.value === P.image)) P.image = imgs.length ? imgs[0].value : null;
            const stage = h("div.sm-set-pts-stage", { role: "img", "aria-label": "Sampled cells drawn over the image" });
            const caption = h("div.sm-set-pts-cap", { role: "status", "aria-live": "polite" });
            const head = h("div.sm-set-pts-head", null, h("span.sm-set-pts-title", null, "Where they land"));
            if (imgs.length > 1) {
                const pick = Kit().select({ value: P.image, items: imgs.map((i) => ({ value: i.value, label: i.label })),
                    title: "Image", noun: "images", label: "Image shown", icon: "image", onChange: (v) => { P.image = v; paint(); } });
                pick.node.classList.add("is-compact");
                head.append(pick.node);
            }
            const panel = h("div.sm-set-pts", null, head, stage, caption);
            if (!imgs.length) {
                stage.append(h("div.sm-set-pts-empty", null, icon("image", "sm"), h("span", null, "No matched image")));
                return panel;
            }
            const key = pointsKey(sel, P.image);
            const known = P.cache[key];
            if (known) fill(stage, caption, known, imgs);
            else {
                stage.append(h("div.sm-set-pts-wait", null, h("span.sm-spin"), h("span", null, "Reading positions…")));
                const seq = ++P.seq;
                const body = Object.assign({ image: P.image }, sel);
                window.ScimapApi.settingsPoints(ws.view.notebook.id, body).then((a) => {
                    P.cache[key] = { ok: a.points };
                }).catch((err) => {
                    P.cache[key] = { error: err };
                }).then(() => {
                    if (state.closed || seq !== P.seq || !stage.isConnected) return;
                    stage.innerHTML = "";
                    fill(stage, caption, P.cache[key], imgs);
                });
            }
            return panel;
        }

        function fill(stage, caption, entry, imgs) {
            caption.innerHTML = "";
            if (entry.error) {
                stage.append(h("div.sm-set-pts-empty.is-error", null, icon("warning", "sm"), h("span", null, entry.error.message || "The positions could not be read.")));
                return;
            }
            const p = entry.ok;
            drawPoints(stage, p);
            const parts = [];
            if (p.on_image !== null && p.on_image !== undefined) {
                parts.push(meter(p.on_image, "on the image"));
                if (p.on_image < 0.999) parts.push(h("span.sm-set-pts-key", null, h("i", { "aria-hidden": "true" }), "off the image"));
            }
            else if (!p.width) parts.push(h("span.sm-muted", null, "Image size unknown"));
            parts.push(h("span.sm-muted", null, C().fmt.count(p.n) + " cells shown"));
            caption.append(...parts);
            if (imgs.length > 1) stage.setAttribute("data-tooltip", p.display || p.project);
        }

        /** The image's thumbnail in its frame, the sampled cells over it; cells off the image in the warning colour. */
        function drawPoints(stage, p) {
            const css = getComputedStyle(stage);
            const ink = css.getPropertyValue("--sm-primary").trim() || "#3b82f6";
            const warn = css.getPropertyValue("--sm-warn-dot").trim() || "#d97706";
            const xs = p.x || [], ys = p.y || [];
            const W = p.width || null, H = p.height || null;
            // The extent: the image's frame and every drawn cell, so cells off the image still show.
            let x0 = W ? 0 : Infinity, x1 = W || -Infinity, y0 = H ? 0 : Infinity, y1 = H || -Infinity;
            for (let i = 0; i < xs.length; i++) {
                if (xs[i] === null || ys[i] === null) continue;
                if (xs[i] < x0) x0 = xs[i]; if (xs[i] > x1) x1 = xs[i];
                if (ys[i] < y0) y0 = ys[i]; if (ys[i] > y1) y1 = ys[i];
            }
            if (!isFinite(x0) || x1 <= x0 || y1 <= y0) {
                stage.append(h("div.sm-set-pts-empty", null, icon("info", "sm"), h("span", null, "No positions")));
                return;
            }
            const pad = 0.02 * Math.max(x1 - x0, y1 - y0);
            x0 -= pad; x1 += pad; y0 -= pad; y1 += pad;
            const maxW = 300, maxH = 240;
            const scale = Math.min(maxW / (x1 - x0), maxH / (y1 - y0));
            const cw = Math.max(40, Math.round((x1 - x0) * scale)), ch = Math.max(40, Math.round((y1 - y0) * scale));
            const dpr = window.devicePixelRatio || 1;
            const canvas = h("canvas.sm-set-pts-canvas", { width: Math.round(cw * dpr), height: Math.round(ch * dpr) });
            canvas.style.width = cw + "px";
            canvas.style.height = ch + "px";
            stage.append(canvas);
            const g = canvas.getContext("2d");
            if (!g) return;
            g.scale(dpr, dpr);
            const tx = (v) => (v - x0) * scale, ty = (v) => (v - y0) * scale;
            const dots = () => {
                const r = Math.max(0.8, Math.min(1.6, 900 / Math.sqrt(Math.max(1, xs.length)) / 20));
                g.globalAlpha = 0.75;
                for (let i = 0; i < xs.length; i++) {
                    if (xs[i] === null || ys[i] === null) continue;
                    const off = W && H && (xs[i] < 0 || xs[i] > W || ys[i] < 0 || ys[i] > H);
                    g.fillStyle = off ? warn : ink;
                    g.fillRect(tx(xs[i]) - r / 2, ty(ys[i]) - r / 2, r, r);
                }
                g.globalAlpha = 1;
            };
            const frame = () => {
                if (!W || !H) return;
                g.strokeStyle = css.getPropertyValue("--border-strong").trim() || "rgba(127,127,127,0.7)";
                g.lineWidth = 1;
                g.strokeRect(tx(0) + 0.5, ty(0) + 0.5, W * scale - 1, H * scale - 1);
            };
            if (W && H && p.project) {
                const img = new Image();
                img.onload = () => {
                    if (!canvas.isConnected) return;
                    g.clearRect(0, 0, cw, ch);
                    g.drawImage(img, tx(0), ty(0), W * scale, H * scale);
                    frame();
                    dots();
                };
                img.onerror = () => { /* drawn without the picture */ };
                img.src = "/project_thumbnail/" + encodeURIComponent(p.project);
            }
            frame();
            dots();
        }

        function pairFacts(p) {
            const out = [];
            const r = p.range;
            if (r) out.push(h("span.sm-set-range", null, "x " + short(r.x[0]) + "–" + short(r.x[1]) + " · y " + short(r.y[0]) + "–" + short(r.y[1])));
            const shares = p.on_image ? Object.values(p.on_image) : [];
            if (shares.length) {
                const least = Math.min.apply(null, shares);
                out.push(meter(least, shares.length > 1 ? "on the image (lowest of " + shares.length + ")" : "on the image"));
            } else if (p.unit === "um") {
                out.push(h("span.sm-muted", null, "In µm: placed on the image with the pixel size"));
            }
            if (p.finite !== undefined && p.finite < 0.999) out.push(h("span.sm-set-warn", null, icon("warning", "xs"), C().fmt.pct(1 - p.finite) + " missing"));
            return out;
        }

        function short(v) {
            const a = Math.abs(v);
            if (a >= 1000) return C().fmt.count(Math.round(v));
            if (a >= 10) return String(Math.round(v));
            return String(Number(v.toFixed(2)));
        }

        function meter(share, words) {
            const tone = share >= 0.9 ? "ok" : share >= 0.5 ? "warn" : "bad";
            return h("span.sm-set-meter.is-" + tone, null,
                h("span.sm-set-meter-bar", { "aria-hidden": "true" }, h("span", { style: { width: Math.round(share * 100) + "%" } })),
                h("span", null, C().fmt.pct(share) + " " + words));
        }

        function option(p) {
            const mark = h("span.sm-set-radio" + (p.on ? ".is-on" : ""), { "aria-hidden": "true" });
            const node = h("button.sm-set-option" + (p.on ? ".is-on" : ""), { type: "button", role: "radio", "aria-checked": String(Boolean(p.on)),
                onclick: () => p.onPick() },
            mark,
            h("span.sm-set-option-text", null,
                h("span.sm-set-option-title", null, p.title, p.tag || null, p.current ? h("span.sm-set-now", null, "In use") : null),
                p.facts && p.facts.length ? h("span.sm-set-option-facts", null, p.facts) : null));
            return node;
        }

        // -- images -----------------------------------------------------------------------

        function imagesCard(s) {
            const images = JSON.parse(JSON.stringify(s.images || { entries: [], projects: {} }));
            const pending = state.changes.images || { values: {}, primary: {} };
            // What the table shows: the server's map with the pending choices laid over it.
            Object.entries(pending.values || {}).forEach(([value, project]) => {
                const e = (images.entries || []).find((x) => x.value === value);
                if (e) { e.project = project; e.status = "linked"; }
            });
            const projects = s.projects || Object.keys(images.projects || {});
            const per = {};
            projects.forEach((p) => { per[p] = { values: [], primary: null, status: "none" }; });
            (images.entries || []).forEach((e) => { if (e.project && per[e.project]) per[e.project].values.push(e.value); });
            Object.keys(per).forEach((p) => {
                const was = (images.projects || {})[p] || {};
                const chosen = (pending.primary || {})[p];
                const vals = per[p].values;
                per[p].primary = chosen && vals.includes(chosen) ? chosen : vals.includes(was.primary) ? was.primary : vals.length === 1 ? vals[0] : null;
                per[p].status = !vals.length ? "none" : vals.length === 1 ? "one" : per[p].primary ? "several" : "unresolved";
            });
            images.projects = per;
            const rows = C().rowsFromMap(images, state.files);
            const edit = {
                projects,
                onValue: (value, project) => {
                    const next = { values: Object.assign({}, pending.values), primary: Object.assign({}, pending.primary) };
                    const original = ((s.images || {}).entries || []).find((e) => e.value === value);
                    if (original && original.project === project) delete next.values[value]; else next.values[value] = project;
                    set("images", Object.keys(next.values).length || Object.keys(next.primary).length ? next : null);
                },
                onPrimary: (project, value) => {
                    const next = { values: Object.assign({}, pending.values), primary: Object.assign({}, pending.primary) };
                    const was = (((s.images || {}).projects || {})[project] || {}).primary;
                    if (was === value) delete next.primary[project]; else next.primary[project] = value;
                    set("images", Object.keys(next.values).length || Object.keys(next.primary).length ? next : null);
                },
            };
            const several = Object.values(per).some((p) => p.values.length > 1);
            return Kit().card({ title: "Images", icon: "image", className: "sm-set-card", attrs: { "data-card": "images" },
                desc: "Which project each image of the table is. The table's values are never renamed; the notebook shows the project's name." },
            h("div.sm-kit-card-body", null, C().mapping(ws, rows, { editable: edit, column: images.column }),
                several ? h("p.sm-set-hint.is-below", null, icon("info", "xs"),
                    "A project with several images in the table: the round mark picks the one its image shows. The others are still analysed.") : null));
        }

        // -- unmeasured values ------------------------------------------------------------

        function policyCard() {
            const w = ws.view.working || {};
            const checks = ws.view.checks || {};
            const now = w.invalid_policy || "leave_out";
            const chosen = state.changes.policy || now;
            const left = (w.left_out || {}).cells || 0;
            const found = (checks.issues || []).filter((i) => /^matrix\.(sentinel|nonfinite)/.test(i.id));
            const flagged = found.reduce((m, i) => Math.max(m, (i.counts || {}).cells || 0), 0) || left;
            const seg = window.ScimapUi.segmented({ label: "Cells with unmeasured values", value: chosen,
                choices: [{ value: "leave_out", label: "Leave them out" }, { value: "keep", label: "Keep them" }],
                onChange: (v) => set("policy", v === now ? null : v) });
            let status;
            if (flagged) {
                status = h("div.sm-set-flag", null, h("span.sm-set-flag-n", null, C().fmt.node(flagged, "cell")),
                    h("span", null, chosen === "leave_out"
                        ? (left ? " left out of new results as Measured cells. All cells stays as it is." : " will be left out as Measured cells when this is applied.")
                        : " stay in; expression steps read their unmeasured values as missing."));
            } else if (checks.deep) {
                status = h("div.sm-set-flag.is-ok", null, icon("check", "xs"), h("span", null, "No cell has an unmeasured value."));
            } else {
                status = h("div.sm-set-flag.is-muted", null, icon("info", "xs"), h("span", null, "Not checked yet: unmeasured values are found when the data is prepared."));
            }
            return Kit().card({ title: "Unmeasured values", icon: "filter", className: "sm-set-card", attrs: { "data-card": "policy" },
                desc: "Cells where a marker was not measured, or holds a missing or infinite value. Nothing is deleted either way." },
            h("div.sm-kit-card-body", null,
                h("div.sm-set-line", null, seg.node),
                h("ul.sm-set-explain", null,
                    h("li" + (chosen === "leave_out" ? ".is-on" : ""), null, h("strong", null, "Leave them out"),
                        h("span", null, " (recommended). New steps start on Measured cells; every result says how many cells were left out.")),
                    h("li" + (chosen === "keep" ? ".is-on" : ""), null, h("strong", null, "Keep them"),
                        h("span", null, ". Every cell is analysed; steps that cannot handle missing values may refuse."))),
                status));
        }

        return { close };
    }

    return { open };
})();
