/* Every saved notebook: the Samples page's "Single-cell analysis" tab (owner, 2026-12-05).
 *
 * Drawn inside core's Samples page (views/samplesTabs.js calls
 * `PlexoraSamplesTabs.notebooks.mount(host)`), beside Projects, Figures and
 * Captures: a toolbar (search, the count, New notebook) and a row per notebook.
 * A row opens its notebook; its trash button asks what to delete with it
 * (`confirmDelete`, also the notebook's own Delete): the data files the
 * notebook made, and the other notebooks working on the same data, each a tick.
 *
 * Outside the notebook page there is no workspace, so the panel brings a small
 * one of its own (`panelHost`): the notebook's dialog and toast, its look (the
 * `.sm-workspace` scope, sized to the panel), and its way to a notebook.
 *
 * Public: ScimapLibrary.mount(host), ScimapLibrary.confirmDelete(ws, nb, onDone) */
window.ScimapLibrary = (function () {
    "use strict";

    const { h, icon, button, n, bytes } = window.ScimapDom;
    const API = window.ScimapApi;

    const ago = (t) => {
        if (!t) return "";
        const s = Math.max(0, Date.now() / 1000 - t);
        if (s < 90) return "just now";
        if (s < 3600) return Math.round(s / 60) + " min ago";
        if (s < 86400) return Math.round(s / 3600) + " h ago";
        if (s < 86400 * 14) return Math.round(s / 86400) + " days ago";
        return new Date(t * 1000).toLocaleDateString();
    };

    /** What the list and the delete dialog need of a workspace, on a page that has none. */
    function panelHost(scope) {
        const base = typeof window.plexoraUrl === "function" ? window.plexoraUrl("plugins/scimap") : "/plugins/scimap";
        API.setBase(base);
        let toastNode = null;
        let toastTimer = 0;
        return {
            root: scope,
            base,
            go(href) { window.location.href = href; },
            goNotebook(id) { window.location.href = base + "/notebook/" + encodeURIComponent(id); },
            toast(text) {
                if (toastNode) toastNode.remove();
                toastNode = h("div.sm-toast", { role: "status" }, h("span", null, text));
                scope.append(toastNode);
                clearTimeout(toastTimer);
                toastTimer = setTimeout(() => { if (toastNode) toastNode.remove(); }, 4200);
            },
            dialog(content, options) {
                const o = options || {};
                const scrim = h("div.sm-scrim");
                const box = h("div.sm-dialog", { role: o.alert ? "alertdialog" : "dialog", "aria-modal": "true",
                    style: o.width ? { width: o.width + "px" } : null });
                const opener = document.activeElement;
                let closed = false;
                const close = () => {
                    if (closed) return;
                    closed = true;
                    scrim.remove();
                    document.removeEventListener("keydown", onKey, true);
                    if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus();
                };
                const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } };
                box.append(...[].concat(content(close)).filter(Boolean));
                scrim.addEventListener("pointerdown", (e) => { if (e.target === scrim) close(); });
                scrim.append(box);
                scope.append(scrim);
                document.addEventListener("keydown", onKey, true);
                const first = box.querySelector("button:not([disabled])");
                if (first) first.focus();
                return close;
            },
        };
    }

    /** The Samples page's tab: the list in `host`, until the tab closes. */
    function mount(host) {
        // The list wears the Samples page's own look (its tokens, search box and button), as Figures does;
        // only the delete dialog and the notices bring the notebook's (.sm-workspace scope).
        const scope = h("div.sm-lib-embed");
        const modals = h("div.sm-workspace.sm-lib-modals");
        host.append(scope, modals);
        draw(panelHost(modals), scope);
        return () => { scope.remove(); modals.remove(); };
    }

    function draw(ws, into) {
        const count = h("span.sm-lib-count", null, "Loading…");
        const list = h("div.sm-lib-list", { role: "list", "aria-label": "Notebooks" });
        const field = h("input", { type: "text", placeholder: "Search notebooks…", autocomplete: "off", "aria-label": "Search notebooks" });
        const search = { input: field, node: h("div.open-project-search", null, h("span.fas.fa-magnifying-glass"), field) };
        const create = () => h("button.btn.btn-primary.open-project-create", { type: "button", onclick: () => ws.go(ws.base + "/notebook") },
            h("span.fas.fa-plus"), " New notebook");
        let all = [];
        let query = "";
        const paint = () => {
            list.innerHTML = "";
            const q = query.trim().toLowerCase();
            const shown = all.filter((nb) => !q || (nb.title + " " + ((nb.context || {}).name || "")).toLowerCase().includes(q));
            count.textContent = all.length ? (all.length === 1 ? "1 notebook" : n(all.length) + " notebooks") : "No notebooks yet";
            if (!all.length) {
                list.append(h("div.open-project-state.sm-lib-empty", null, h("span.fas.fa-book.open-project-state-icon"), h("p", null, "No notebooks yet"),
                    h("span", null, "Start one from a cell table, or from a project or dataset in Plexora."),
                    create()));
                return;
            }
            if (!shown.length) { list.append(h("p.sm-lib-none", null, "No notebook matches “" + query + "”.")); return; }
            shown.forEach((nb) => list.append(row(nb)));
        };
        const row = (nb) => {
            const ctx = nb.context || {};
            const open = () => ws.goNotebook(nb.id);
            const trash = h("button.project-action.project-action-danger.sm-lib-trash", { type: "button", "aria-label": "Delete " + nb.title,
                "data-tooltip": "Delete", onclick: (e) => {
                    e.stopPropagation();
                    confirmDelete(ws, nb, (out) => {
                        all = all.filter((x) => !(out.deleted || []).includes(x.id));
                        paint();
                    });
                } }, h("span.fas.fa-trash"));
            return h("div.sm-lib-row", { role: "listitem", tabindex: "0", onclick: open,
                onkeydown: (e) => { if (e.key === "Enter") open(); } },
            h("span.sm-lib-icon", null, icon(ctx.kind === "dataset" ? "layers" : "image", "sm")),
            // The data's name leads: most notebooks are called "Analysis" or "Dataset analysis".
            h("span.sm-lib-text", null, h("strong", null, ctx.name || nb.title),
                h("span", null, [ctx.name ? nb.title : null, ctx.kind === "dataset" ? "Dataset" : "Project",
                    nb.steps === 1 ? "1 step" : n(nb.steps || 0) + " steps", ago(nb.updated_at)].filter(Boolean).join(" · "))),
            trash, icon("chevR", "xs"));
        };
        search.input.addEventListener("input", () => { query = search.input.value; paint(); });
        into.append(h("div.sm-lib", null,
            h("div.open-project-toolbar.sm-lib-tools", null, search.node, count, h("span.sm-lib-spacer"), create()),
            list));
        API.notebooks().then((answer) => { all = answer.notebooks || []; paint(); })
            .catch((err) => { count.textContent = err.message; });
    }

    /** Delete a notebook, asking what goes with it: the data files it made
     *  (off unless ticked), and the other notebooks on the same data, each a
     *  tick. A file a remaining notebook uses is kept and said. */
    async function confirmDelete(ws, nb, onDone) {
        let plan;
        try { plan = await API.deletePlan(nb.id); } catch (err) { ws.toast(err.message); return; }
        const files = plan.files || [];
        const shared = plan.shared || [];
        const also = new Set();
        let withData = false;
        const Kit = window.ScimapKit;
        const fileNote = h("p.sm-lib-note");
        const go = button("Delete notebook", { kind: "danger" });
        const paint = () => {
            const k = 1 + also.size;
            go.textContent = k === 1 ? "Delete notebook" : "Delete " + k + " notebooks";
            const usedByOthers = shared.filter((s) => !also.has(s.id));
            fileNote.textContent = withData && usedByOthers.length
                ? "The working file stays while " + usedByOthers.map((s) => "“" + s.title + "”").join(", ") + (usedByOthers.length === 1 ? " uses it." : " use it.")
                : "";
            fileNote.hidden = !fileNote.textContent;
        };
        const total = files.reduce((a, f) => a + (f.size || 0), 0);
        const dataBox = files.length ? Kit.checkbox({ checked: false,
            label: "Also delete its data", onChange: (on) => { withData = on; paint(); } }) : null;
        const sharedRows = shared.map((s) => {
            const box = Kit.checkbox({ checked: false, label: "Delete " + s.title,
                onChange: (on) => { if (on) also.add(s.id); else also.delete(s.id); paint(); } });
            return h("label.sm-lib-pick", null, box.node, h("span.sm-lib-pick-text", null, h("strong", null, s.title),
                s.context ? h("span", null, s.context) : null));
        });
        const close = ws.dialog((done) => {
            go.onclick = async () => {
                go.disabled = true;
                try {
                    const out = await API.remove(nb.id, { data: withData, also: [...also] });
                    done();
                    const k = (out.deleted || []).length;
                    const freed = (out.removed || []).length;
                    ws.toast((k === 1 ? "Notebook deleted" : k + " notebooks deleted") +
                        (freed ? " · " + freed + (freed === 1 ? " data file" : " data files") + " deleted" : "") +
                        ((out.kept || []).length ? " · " + out.kept.length + " kept: in use" : ""));
                    if (onDone) onDone(out);
                } catch (err) {
                    go.disabled = false;
                    ws.toast(err.message);
                }
            };
            return [
                h("div.sm-dialog-head", null, h("div", null, h("h1", null, "Delete “" + (plan.title || nb.title) + "”?"),
                    h("p", null, "Its steps, their records and results go."))),
                h("div.sm-dialog-body.sm-lib-dialog", null,
                    dataBox ? h("div.sm-lib-section", null,
                        h("label.sm-lib-pick", null, dataBox.node, h("span.sm-lib-pick-text", null, h("strong", null, "Also delete its data"),
                            h("span", null, files.map((f) => f.name).join(", ") + " · " + bytes(total)))),
                        fileNote) : h("p.sm-lib-quiet", null, "It made no data files of its own; the tables it reads stay."),
                    shared.length ? h("div.sm-lib-section", null,
                        h("span.sm-lib-label", null, shared.length === 1 ? "Another notebook works on this data" : shared.length + " other notebooks work on this data"),
                        sharedRows) : null),
                h("div.sm-dialog-foot", null, button("Cancel", { onclick: done }), go),
            ];
        }, { alert: true, width: 480 });
        paint();
        return close;
    }

    window.PlexoraSamplesTabs = window.PlexoraSamplesTabs || {};
    window.PlexoraSamplesTabs.notebooks = { mount };

    return { mount, confirmDelete };
})();
