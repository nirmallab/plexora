/* Every saved notebook: the Samples page's "Single-cell analysis" tab (owner, 2026-12-05).
 *
 * Shaped as the Samples page is -- its tabs, a heading with the count, a
 * search, a list -- and drawn by the SCIMAP page (`data-view="library"`), so
 * its dialogs and toasts are the notebook's own. A row opens its notebook; its
 * trash button asks what to delete with it (`confirmDelete`, also the
 * notebook's own Delete): the data files the notebook made, and the other
 * notebooks working on the same data, each a tick.
 *
 * Public: ScimapLibrary.render(ws), ScimapLibrary.confirmDelete(ws, nb, onDone) */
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

    /** The Samples page's tab strip: Projects, then each plugin's tab, this one current. */
    function tabs(ws) {
        let items = [];
        try { items = JSON.parse(ws.root.dataset.tabs || "[]") || []; } catch (err) { items = []; }
        const here = (href) => /\/notebooks\/?$/.test(String(href || ""));
        return h("div.open-project-tabs.sm-lib-tabs", { role: "tablist" },
            h("a.open-project-tab", { role: "tab", "aria-selected": "false", href: ws.root.dataset.projectsUrl || "/open_project" }, "Projects"),
            items.map((it) => here(it.href)
                ? h("span.open-project-tab.is-active", { role: "tab", "aria-selected": "true" }, it.label)
                : h("a.open-project-tab", { role: "tab", "aria-selected": "false", href: it.href }, it.label)));
    }

    function render(ws) {
        ws.clear();
        const count = h("p.sm-lib-count", null, "Loading…");
        const list = h("div.sm-lib-list", { role: "list", "aria-label": "Notebooks" });
        const search = window.ScimapKit.input({ icon: "search", placeholder: "Search notebooks", label: "Search notebooks", clearable: true });
        let all = [];
        let query = "";
        const paint = () => {
            list.innerHTML = "";
            const q = query.trim().toLowerCase();
            const shown = all.filter((nb) => !q || (nb.title + " " + ((nb.context || {}).name || "")).toLowerCase().includes(q));
            count.textContent = all.length ? (all.length === 1 ? "1 notebook" : n(all.length) + " notebooks") : "No notebooks yet";
            if (!all.length) {
                list.append(h("div.sm-lib-empty", null, icon("book", "lg"), h("strong", null, "No notebooks yet"),
                    h("span", null, "Start one from a cell table, or from a project or dataset in Plexora."),
                    button("New notebook", { kind: "primary", icon: "plus", onclick: () => ws.go(ws.base + "/notebook") })));
                return;
            }
            if (!shown.length) { list.append(h("p.sm-lib-none", null, "No notebook matches “" + query + "”.")); return; }
            shown.forEach((nb) => list.append(row(nb)));
        };
        const row = (nb) => {
            const ctx = nb.context || {};
            const open = () => ws.goNotebook(nb.id);
            const trash = h("button.sm-icon-btn.sm-lib-trash", { type: "button", "aria-label": "Delete " + nb.title,
                "data-tooltip": "Delete", onclick: (e) => {
                    e.stopPropagation();
                    confirmDelete(ws, nb, (out) => {
                        all = all.filter((x) => !(out.deleted || []).includes(x.id));
                        paint();
                    });
                } }, icon("trash", "sm"));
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
        const page = h("div.sm-lib", null,
            tabs(ws),
            h("div.sm-lib-head", null, h("div", null, h("h1", null, "Notebooks"), count), h("span.sm-spacer"),
                button("New notebook", { kind: "primary", icon: "plus", onclick: () => ws.go(ws.base + "/notebook") })),
            h("div.sm-lib-tools", null, search.node),
            list);
        ws.root.append(ws.header("none"), h("div.sm-state-page.sm-lib-page", null, page));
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

    return { render, confirmDelete };
})();
