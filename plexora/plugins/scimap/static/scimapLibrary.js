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
    /** The page's own colours (core's tokens where the panel sits) on the notebook's dialog and notices,
     *  so they follow the page they open on -- dark on a dark Samples page, light on a light one -- and
     *  never bring the notebook's white with them (owner, 2026-12-05). */
    function wearPage(from, scope) {
        const css = getComputedStyle(from);
        const read = (name) => css.getPropertyValue(name).trim();
        const t = {
            surface0: read("--surface-0"), surface1: read("--surface-1"), surface2: read("--surface-2") || read("--surface-1"),
            edge: read("--border-subtle"), edgeStrong: read("--border-strong") || read("--border-subtle"),
            ink: read("--text-primary"), ink2: read("--text-secondary") || read("--text-muted"), muted: read("--text-muted"),
            accent: read("--accent-channel"),
        };
        if (!t.surface1 || !t.ink) return;  // no tokens to follow: the notebook's own look stays
        const set = (name, value) => { if (value) scope.style.setProperty(name, value); };
        set("--surface-0", t.surface0); set("--surface-1", t.surface1); set("--surface-2", t.surface2);
        set("--border-subtle", t.edge); set("--border-strong", t.edgeStrong);
        set("--text-primary", t.ink); set("--text-secondary", t.ink2); set("--text-muted", t.muted);
        set("--accent-channel", t.accent);
        set("--sm-ink", t.ink); set("--sm-icon-ink", t.ink2); set("--sm-rule", t.edge); set("--sm-field-edge", t.edgeStrong);
        set("--sm-disabled-ink", t.muted); set("--sm-ui-edge", t.edge); set("--sm-ui-edge-strong", t.edgeStrong);
        set("--sm-ui-fill", t.surface2); set("--sm-ui-fill-strong", t.surface2); set("--sm-ui-mark", t.ink);
        set("--sm-primary", t.accent);
        set("--sm-primary-hover", "color-mix(in srgb, " + t.accent + " 85%, black)");
        set("--sm-hover", "color-mix(in srgb, " + t.ink + " 8%, transparent)");
        set("--sm-press", "color-mix(in srgb, " + t.ink + " 14%, transparent)");
        // A dark page: a dark dialog, its shadow deeper, the browser's own controls dark too.
        const rgb = (window.getComputedStyle(from).backgroundColor.match(/\d+(\.\d+)?/g) || []).map(Number);
        const bg = t.surface0 || "";
        const dark = /^#/.test(bg) ? parseInt(bg.slice(1, 3), 16) + parseInt(bg.slice(3, 5), 16) + parseInt(bg.slice(5, 7), 16) < 384
            : rgb.length >= 3 && rgb[0] + rgb[1] + rgb[2] < 384;
        if (dark) {
            scope.style.colorScheme = "dark";
            set("--sm-dialog", "0 1px 2px rgba(0, 0, 0, 0.4), 0 20px 50px rgba(0, 0, 0, 0.6)");
            set("--sm-pop", "0 1px 2px rgba(0, 0, 0, 0.4), 0 10px 30px rgba(0, 0, 0, 0.5)");
            scope.classList.add("is-dark");
        }
    }

    function mount(host, ctx) {
        // The list wears the Samples page's own look (its tokens, search box and button), as Figures does;
        // the delete dialog and the notices use the notebook's components in the page's colours.
        const c = ctx || {};
        const scope = h("div.sm-lib-embed");
        // On <body>, not inside the panel: an animated ancestor would become the frame a fixed dialog sits in.
        const modals = h("div.sm-workspace.sm-lib-modals");
        host.append(scope);
        document.body.append(modals);
        wearPage(host, modals);
        draw(panelHost(modals), scope, c);
        return () => { scope.remove(); modals.remove(); };
    }

    /** The notebooks as the Samples page draws its projects and Figures its figures: a grid of cards
     *  (core's .project-card), the search alone on the toolbar, the count under "Samples" and New notebook
     *  where Projects keeps Import (`ctx.subtitle`, `ctx.actions`; in the toolbar without them). */
    function draw(ws, into, ctx) {
        const c = ctx || {};
        const count = h("span.sm-lib-count", null, "Loading…");
        const list = h("div.project-results.project-grid.sm-lib-grid", { role: "list", "aria-label": "Notebooks" });
        const field = h("input", { type: "text", placeholder: "Search notebooks…", autocomplete: "off", "aria-label": "Search notebooks" });
        const search = h("div.open-project-search", null, h("span.fas.fa-magnifying-glass"), field);
        const create = (id) => h("button.btn.btn-primary.open-project-create", { type: "button", id: id || null,
            onclick: () => ws.go(ws.base + "/notebook") }, h("span.fas.fa-plus"), " New notebook…");
        const empty = h("div.open-project-state", { hidden: true }, h("span.fas.fa-book.open-project-state-icon"),
            h("p", null, "No notebooks yet"),
            h("p.sm-lib-hint", null, "Start one from a cell table, or from a project or dataset in Plexora."),
            create());
        const none = h("div.open-project-state", { hidden: true }, h("span.fas.fa-magnifying-glass.open-project-state-icon"),
            h("p", null, "No notebooks match your search"));
        let all = [];
        let query = "";
        const paint = () => {
            list.replaceChildren();
            const q = query.trim().toLowerCase();
            const shown = all.filter((nb) => !q || (nb.title + " " + ((nb.context || {}).name || "")).toLowerCase().includes(q));
            count.textContent = all.length === 1 ? "1 notebook" : n(all.length) + " notebooks";
            empty.hidden = Boolean(all.length);
            none.hidden = !all.length || Boolean(shown.length);
            shown.forEach((nb) => list.append(card(nb)));
        };
        const card = (nb) => {
            const ctxOf = nb.context || {};
            const href = ws.base + "/notebook/" + encodeURIComponent(nb.id);
            const trash = h("button.project-action.project-action-danger", { type: "button", title: "Delete",
                "aria-label": "Delete " + nb.title, onclick: (e) => {
                    e.preventDefault();
                    e.stopPropagation();
                    confirmDelete(ws, nb, (out) => {
                        all = all.filter((x) => !(out.deleted || []).includes(x.id));
                        paint();
                    });
                } }, h("span.fas.fa-trash"));
            // The data's name leads: most notebooks are called "Analysis" or "Dataset analysis".
            const when = ago(nb.updated_at);
            return h("div.project-card", { role: "listitem" },
                h("a.project-card-link", { href, title: (ctxOf.name || nb.title) + " · " + nb.title },
                    h("span.project-thumb.sm-lib-thumb", null,
                        h("span.fas.project-thumb-icon" + (ctxOf.kind === "dataset" ? ".fa-layer-group" : ".fa-chart-simple"))),
                    h("span.project-card-name", null, ctxOf.name || nb.title),
                    h("span.project-card-date", null, [ctxOf.name ? nb.title : null,
                        nb.steps === 1 ? "1 step" : n(nb.steps || 0) + " steps", when].filter(Boolean).join(" · "))),
                h("span.project-actions", null, trash));
        };
        field.addEventListener("input", () => { query = field.value; paint(); });
        if (c.crumb) c.crumb.textContent = "All notebooks";
        if (c.subtitle) c.subtitle.replaceChildren(count);
        if (c.actions) c.actions.replaceChildren(create("sm_lib_create"));
        into.append(h("div.sm-lib", null,
            h("div.open-project-toolbar", null, search, c.subtitle ? null : count, c.actions ? null : create()),
            list, empty, none));
        API.notebooks().then((answer) => { all = answer.notebooks || []; paint(); })
            .catch((err) => { count.textContent = err.message; });
    }

    /** Delete a notebook, asking what goes with it (owner, 2026-12-05): what always goes (its steps,
     *  records and results), then a card for its data files -- off unless chosen -- and a card for each
     *  other notebook on the same data. The button says what it will delete; focus starts on Cancel. A
     *  file a remaining notebook uses is kept and said. */
    async function confirmDelete(ws, nb, onDone) {
        let plan;
        try { plan = await API.deletePlan(nb.id); } catch (err) { ws.toast(err.message); return null; }
        const files = plan.files || [];
        const shared = plan.shared || [];
        const also = new Set();
        let withData = false;
        const total = files.reduce((a, f) => a + (f.size || 0), 0);
        const ctxOf = nb.context || {};
        const folderOf = (path) => {
            const parts = String(path || "").split(/[\\/]/).filter(Boolean);
            return parts.length > 1 ? "…/" + parts.slice(-3, -1).join("/") : "";
        };
        const tick = () => h("span.sm-del-tick", { "aria-hidden": "true",
            html: '<svg viewBox="0 0 16 16"><path d="M4.2 8.3 6.9 11 11.9 5.6"/></svg>' });
        /** One choice as a card: a tick, an icon, a title and a line under it. */
        const card = (glyph, title, sub, onToggle) => {
            const node = h("button.sm-del-card", { type: "button", role: "checkbox", "aria-checked": "false",
                onclick: () => {
                    const on = node.getAttribute("aria-checked") !== "true";
                    node.setAttribute("aria-checked", String(on));
                    node.classList.toggle("is-on", on);
                    onToggle(on);
                    paint();
                } },
            tick(), h("span.sm-del-card-icon", null, icon(glyph, "sm")),
            h("span.sm-del-card-text", null, h("strong", null, title), sub ? h("span", null, sub) : null));
            return node;
        };
        const note = h("p.sm-del-note", { hidden: true });
        const go = button("Delete notebook", { kind: "danger" });
        const paint = () => {
            const k = 1 + also.size;
            const what = k === 1 ? "notebook" : k + " notebooks";
            go.textContent = withData && files.length ? "Delete " + what + " and data (" + bytes(total) + ")" : "Delete " + what;
            const stays = shared.filter((x) => !also.has(x.id));
            note.textContent = withData && stays.length
                ? "The working file stays: " + stays.map((x) => "“" + x.title + "”").join(", ") + (stays.length === 1 ? " still uses it." : " still use it.")
                : "";
            note.hidden = !note.textContent;
        };
        const dataCard = files.length ? card("database", "Also delete its data",
            files.map((f) => f.name).join(", ") + " · " + bytes(total) + (folderOf(files[0].path) ? " · " + folderOf(files[0].path) : ""),
            (on) => { withData = on; }) : null;
        const sharedCards = shared.map((x) => card("book", "Also delete “" + x.title + "”", x.context || "Uses the same data",
            (on) => { if (on) also.add(x.id); else also.delete(x.id); }));
        const cancel = button("Cancel");
        const close = ws.dialog((done) => {
            cancel.onclick = done;
            go.onclick = async () => {
                go.disabled = true;
                cancel.disabled = true;
                go.textContent = "Deleting…";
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
                    cancel.disabled = false;
                    paint();
                    ws.toast(err.message);
                }
            };
            return [
                h("div.sm-del-head", null,
                    h("span.sm-del-badge", { "aria-hidden": "true" }, icon("trash", "sm")),
                    h("div.sm-del-title", null,
                        h("h1", null, "Delete notebook?"),
                        h("p", null, h("strong", null, ctxOf.name || plan.title || nb.title),
                            ctxOf.name ? " · " + (plan.title || nb.title) : ""))),
                h("div.sm-del-body", null,
                    h("p.sm-del-always", null, icon("check", "xs"),
                        h("span", null, "Its steps, their records and results are deleted.")),
                    dataCard ? h("div.sm-del-group", null, dataCard, note)
                        : h("p.sm-del-always.is-quiet", null, icon("info", "xs"),
                            h("span", null, "It made no data files of its own; the tables it reads stay where they are.")),
                    shared.length ? h("div.sm-del-group", null,
                        h("span.sm-del-label", null, shared.length === 1 ? "Another notebook works on this data"
                            : shared.length + " other notebooks work on this data"),
                        ...sharedCards) : null),
                h("div.sm-del-foot", null,
                    h("span.sm-del-warn", null, icon("warning", "xs"), "This cannot be undone."),
                    h("span.sm-spacer"), cancel, go),
            ];
        }, { alert: true, width: 540 });
        paint();
        requestAnimationFrame(() => cancel.focus());
        return close;
    }

    window.PlexoraSamplesTabs = window.PlexoraSamplesTabs || {};
    window.PlexoraSamplesTabs.notebooks = { mount };

    return { mount, confirmDelete };
})();
