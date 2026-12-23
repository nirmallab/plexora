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
 * Public: ScimapLibrary.mount(host), ScimapLibrary.confirmDelete(ws, nb, onDone, onStart) */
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
        if (s < 86400 * 1.5) return "1 day ago";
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
            // On core's Samples page: its dialogs are core's (PlexoraConfirm), as every tab's are.
            samples: true,
            go(href) { window.location.href = href; },
            goNotebook(id) { window.location.href = base + "/notebook/" + encodeURIComponent(id); },
            toast(text) {
                // Core's notice on core's page, in the page's theme -- the notebook's own was light here.
                if (window.PlexoraToast && typeof window.PlexoraToast.show === "function") {
                    window.PlexoraToast.show({ title: text });
                    return;
                }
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

    /** The notebooks as the Samples page draws its projects: core's toolbar (`ctx.toolbar`: Select all,
     *  search, locations, sort, grid or list), core's cards and rows (.project-card / .project-row, the
     *  tick, the actions), the count under "Samples" and New notebook where Projects keeps Import. */
    function draw(ws, into, ctx) {
        const c = ctx || {};
        const count = h("span.sm-lib-count", null, "Loading…");
        // Core's grid alone, as Projects and Figures have it (`.sm-lib-grid` is the analysis library's, wider).
        const list = h("div.project-results.project-grid", { role: "list", "aria-label": "Notebooks" });
        const create = (id) => h("button.btn.btn-primary.open-project-create", { type: "button", id: id || null,
            onclick: () => ws.go(ws.base + "/notebook?new=1") }, h("span.fas.fa-plus"), " New notebook…");
        const empty = h("div.open-project-state", { hidden: true }, h("span.fas.fa-book.open-project-state-icon"),
            h("p", null, "No notebooks yet"),
            h("p.sm-lib-hint", null, "Start one from a cell table, or from a project or dataset in Plexora."), create());
        const none = h("div.open-project-state", { hidden: true }, h("span.fas.fa-magnifying-glass.open-project-state-icon"),
            h("p", null, "No notebooks match your search"));
        let all = [];
        let shownNow = [];
        let query = "";
        let place = "";
        const selected = new Set();
        const SORTS = {
            updated: (a, b) => (b.updated_at || 0) - (a.updated_at || 0),
            created: (a, b) => (b.created_at || 0) - (a.created_at || 0),
            name: (a, b) => nameOf(a).localeCompare(nameOf(b), undefined, { sensitivity: "base", numeric: true }),
        };
        const nameOf = (nb) => ((nb.context || {}).name || nb.title || "");
        const placeOf = (nb) => nb.results_dir || "";
        const placeLabel = (dir) => {
            const parts = String(dir).split(/[\\/]/).filter(Boolean);
            const tail = parts[parts.length - 1] === "scimap_analysis" ? parts.slice(-3, -1) : parts.slice(-2);
            return tail.length ? tail.join("/") : dir;
        };
        const bar = c.toolbar ? c.toolbar({
            select: { onAll: (on) => { if (on) shownNow.forEach((nb) => selected.add(nb.id)); else selected.clear(); paint(); } },
            bulk: [{ label: "Delete…", icon: "trash", danger: true, onClick: () => {
                const chosen = all.filter((nb) => selected.has(nb.id));
                if (chosen.length) confirmDelete(ws, chosen, gone, going);
            } }],
            search: { placeholder: "Search notebooks…", onInput: (q) => { query = q; paint(); } },
            locations: { options: [], onChange: (v) => { place = v; paint(); } },
            sort: { options: [{ value: "updated", label: "Recently Changed" }, { value: "created", label: "Date Created" },
                { value: "name", label: "Name (A–Z)" }], onChange: () => paint() },
            view: { onChange: () => paint() },
        }) : null;
        const gone = (out) => {
            const dead = new Set(out.deleted || []);
            all = all.filter((x) => !dead.has(x.id));
            dead.forEach((id) => selected.delete(id));
            paint();
        };
        /** The cards go the moment the delete is confirmed (2026-12-22): a notebook deleted with its data
         *  (piece projects, the working file, its imported tables) takes the server a while, and its card stood
         *  there with the dialog closed and nothing said until the page was reloaded. Returns the way back,
         *  for a delete that failed. */
        const going = (ids) => {
            const leaving = new Set(ids);
            const held = all.filter((x) => leaving.has(x.id));
            all = all.filter((x) => !leaving.has(x.id));
            paint();
            return () => {
                const here = new Set(all.map((x) => x.id));
                all = all.concat(held.filter((x) => !here.has(x.id)));
                paint();
            };
        };
        const paint = () => {
            const q = query.trim().toLowerCase();
            const sort = SORTS[(bar && bar.sort) || "updated"] || SORTS.updated;
            shownNow = all.filter((nb) => (!place || placeOf(nb) === place)
                && (!q || (nb.title + " " + nameOf(nb)).toLowerCase().includes(q))).sort(sort);
            const row = Boolean(bar && bar.view === "list");
            list.className = "project-results " + (row ? "project-list" : "project-grid");
            list.replaceChildren(...shownNow.map((nb) => card(nb, row)));
            count.textContent = all.length === 1 ? "1 notebook" : n(all.length) + " notebooks";
            empty.hidden = Boolean(all.length);
            none.hidden = !all.length || Boolean(shownNow.length);
            for (const id of Array.from(selected)) if (!all.some((nb) => nb.id === id)) selected.delete(id);
            if (bar) bar.setSelection(shownNow.filter((nb) => selected.has(nb.id)).length, shownNow.length);
        };
        const card = (nb, row) => {
            const kind = row ? "row" : "card";
            const ctxOf = nb.context || {};
            const on = selected.has(nb.id);
            const tick = h("span.project-select", { role: "checkbox", tabindex: "0", "aria-checked": String(on), title: "Select",
                onclick: (e) => { e.preventDefault(); e.stopPropagation(); flip(); },
                onkeydown: (e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); flip(); } } },
            h("span.fas.fa-check"));
            const flip = () => { if (selected.has(nb.id)) selected.delete(nb.id); else selected.add(nb.id); paint(); };
            const trash = h("a.project-action.project-action-danger", { href: "#", title: "Delete", "aria-label": "Delete " + nb.title,
                onclick: (e) => { e.preventDefault(); e.stopPropagation(); confirmDelete(ws, nb, gone, going); } }, h("span.fas.fa-trash"));
            // The data's name leads: most notebooks are called "Analysis" or "Dataset analysis".
            return h("div.project-" + kind + (on ? ".is-selected" : ""), { role: "listitem" }, tick,
                h("a.project-" + kind + "-link", { href: ws.base + "/notebook/" + encodeURIComponent(nb.id),
                    title: nameOf(nb) + " · " + nb.title },
                thumb(ctxOf, row),
                h("span.project-" + kind + "-name", null, nameOf(nb)),
                h("span.project-" + kind + "-date", null, [ctxOf.name ? nb.title : null,
                    nb.steps === 1 ? "1 step" : n(nb.steps || 0) + " steps", ago(nb.updated_at)].filter(Boolean).join(" · "))),
                h("span.project-actions", null, trash));
        };
        /** The card's picture: the images the notebook analyses, as the Projects tab shows them (core's
         *  `project_thumbnail`), one for a sample and up to four for a dataset, with a badge saying which.
         *  An image that cannot be had leaves its tile out; with none, the icon is left, as core leaves it. */
        const thumbUrl = (project) => (typeof window.plexoraUrl === "function"
            ? window.plexoraUrl("project_thumbnail/" + encodeURIComponent(project))
            : "/project_thumbnail/" + encodeURIComponent(project));
        const thumb = (ctxOf, row) => {
            const dataset = ctxOf.kind === "dataset";
            // `thumbs`: a slide split into tissue pieces is pictured by its pieces (the server's list).
            const projects = (ctxOf.thumbs || ctxOf.projects || []).filter(Boolean);
            // The icon only when there is no picture: behind the tiles it shows through their seams.
            const glyph = () => h("span.fas.project-thumb-icon" + (dataset ? ".fa-layer-group" : ".fa-chart-simple"));
            const node = h("span.project-thumb.sm-lib-thumb");
            const shown = projects.slice(0, row ? 1 : 4);
            if (!shown.length) { node.classList.add("project-thumb-fallback"); node.append(glyph()); }
            if (shown.length) {
                const tiles = h("span.sm-lib-tiles.is-" + shown.length, { "aria-hidden": "true" });
                shown.forEach((project) => {
                    const img = h("img", { loading: "lazy", decoding: "async", alt: "", src: thumbUrl(project) });
                    const tile = h("span.sm-lib-tile", null, img);
                    // Not an inline onerror: the website's Content-Security-Policy runs none.
                    img.addEventListener("error", () => {
                        tile.remove();
                        const left = tiles.children.length;
                        if (!left) { tiles.remove(); node.classList.add("project-thumb-fallback"); node.prepend(glyph()); return; }
                        tiles.className = "sm-lib-tiles is-" + left;
                    });
                    tiles.append(tile);
                });
                node.append(tiles);
            }
            if (!row) {
                const many = projects.length;
                node.append(h("span.sm-lib-badge", null, h("span.fas" + (dataset ? ".fa-layer-group" : ".fa-chart-simple")),
                    h("span", null, dataset ? (many === 1 ? "1 sample" : n(many) + " samples") : "Sample")));
            }
            return node;
        };

        if (c.crumb) c.crumb.textContent = "All notebooks";
        if (c.subtitle) c.subtitle.replaceChildren(count);
        if (c.actions) c.actions.replaceChildren(create("sm_lib_create"));
        into.append(h("div.sm-lib", null, list, empty, none));
        API.notebooks().then((answer) => {
            all = answer.notebooks || [];
            if (bar) {
                const dirs = [...new Set(all.map(placeOf).filter(Boolean))];
                bar.setLocations(dirs.map((d) => ({ value: d, label: placeLabel(d) })).sort((a, b) => a.label.localeCompare(b.label)));
            }
            paint();
        }).catch((err) => { count.textContent = err.message; });
    }

    /** The toast after a delete: the notebooks, the data files and imported tables deleted, and whether
     *  some data was kept because a notebook left still uses it. */
    function deletedText(out) {
        const k = (out.deleted || []).length;
        const files = (out.removed || []).length;
        const lib = out.library || {};
        const tables = (lib.removed || []).filter((x) => x.kind === "project").length;
        const freed = [files ? files + (files === 1 ? " data file" : " data files") : "",
            tables ? tables + (tables === 1 ? " imported table" : " imported tables") : ""].filter(Boolean);
        const kept = [...(out.kept || []), ...(lib.kept || [])];
        return (k === 1 ? "Notebook deleted" : k + " notebooks deleted") +
            (freed.length ? " · " + freed.join(" and ") + " deleted" : "") +
            (kept.some((x) => (x.by || []).length) ? " · some data kept: in use" : "") +
            (kept.some((x) => x.why) ? " · some data could not be deleted" : "");
    }

    /** Delete a notebook, asking what goes with it (owner, 2026-12-05): what always goes (its steps,
     *  records and results), then a card for its data files -- off unless chosen -- and a card for each
     *  other notebook on the same data. The button says what it will delete; focus starts on Cancel. A
     *  file a remaining notebook uses is kept and said. */
    /** `onStart(ids)`, when given, is called as the delete is sent, with every notebook it deletes; what it
     *  returns is called if the delete fails. */
    async function confirmDelete(ws, which, onDone, onStart) {
        // One notebook, or several chosen in the list (one delete for all of them).
        const many = Array.isArray(which) ? which : [which];
        const nb = many[0];
        let plans;
        try { plans = await Promise.all(many.map((x) => API.deletePlan(x.id))); } catch (err) { ws.toast(err.message); return null; }
        const plan = plans[0];
        const ids = new Set(many.map((x) => x.id));
        const files = [...new Map(plans.flatMap((p) => p.files || []).map((f) => [f.path, f])).values()];
        // What importing the tables put in the library: the dataset and its projects (copies of the tables).
        const libs = [...new Map(plans.map((p) => p.library).filter((l) => l && (l.projects || []).length)
            .map((l) => [(l.dataset ? l.dataset.id : "") + ":" + l.projects.join("\u0000"), l])).values()];
        const shared = [...new Map(plans.flatMap((p) => p.shared || []).filter((x) => !ids.has(x.id)).map((x) => [x.id, x])).values()];
        const also = new Set();
        let withData = false;
        const total = files.reduce((a, f) => a + (f.size || 0), 0) + libs.reduce((a, l) => a + (l.size || 0), 0);
        // "pca.h5ad and 3 imported tables"; with no working file, "Dataset “pca” and its 3 imported tables".
        const libWords = (alone) => {
            const tables = libs.reduce((a, l) => a + l.projects.length, 0);
            const counted = tables + (tables === 1 ? " imported table" : " imported tables");
            const one = libs.length === 1 ? libs[0] : null;
            if (!alone) return counted;
            return one && one.dataset ? "Dataset “" + one.dataset.name + "” and its " + counted : counted.charAt(0).toUpperCase() + counted.slice(1);
        };
        const sources = [...new Set(libs.map((l) => l.source).filter(Boolean))];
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
        let coreGo = null;  // core's dialog's own Delete button, when the dialog is core's
        const paint = () => {
            const k = many.length + also.size;
            const what = k === 1 ? "notebook" : k + " notebooks";
            const stays = shared.filter((x) => !also.has(x.id));
            // The button claims the data only when it goes: a notebook left on it keeps it (said under the card).
            go.textContent = withData && (files.length || libs.length) && !stays.length
                ? "Delete " + what + " and data (" + bytes(total) + ")" : "Delete " + what;
            if (coreGo) coreGo.textContent = go.textContent;
            note.textContent = withData && stays.length
                ? "The data stays: " + stays.map((x) => "“" + x.title + "”").join(", ") + (stays.length === 1 ? " still uses it." : " still use it.")
                : "";
            note.hidden = !note.textContent;
        };
        // One line for what goes: the working file, the subsets kept, and the library's dataset and tables.
        const names = files.map((f) => f.name).join(", ");
        const goes = !libs.length ? names : files.length ? names + " and " + libWords(false) : libWords(true);
        const where = files.length && !libs.length ? folderOf(files[0].path) : "";
        const dataCard = files.length || libs.length ? card("database", many.length === 1 ? "Also delete its data" : "Also delete their data",
            goes + " · " + bytes(total) + (where ? " · " + where : ""),
            (on) => { withData = on; }) : null;
        // The person's own tables are never part of it.
        const untouched = sources.length ? h("p.sm-del-always.is-quiet", null, icon("info", "xs"),
            h("span", null, "Your tables in " + sources.map((s) => folderOf(s + "/x") || s).join(", ") + " are not touched.")) : null;
        const sharedCards = shared.map((x) => card("book", "Also delete “" + x.title + "”", x.context || "Uses the same data",
            (on) => { if (on) also.add(x.id); else also.delete(x.id); }));
        const always = h("p.sm-del-always", null, icon("check", "xs"),
            h("span", null, many.length === 1 ? "Its steps, their records and results are deleted."
                : "Their steps, records and results are deleted."));
        const named = many.length === 1
            ? (ctxOf.name || plan.title || nb.title) + (ctxOf.name ? " · " + (plan.title || nb.title) : "")
            : many.slice(0, 3).map((x) => (x.context || {}).name || x.title).join(", ") + (many.length > 3 ? " and " + (many.length - 3) + " more" : "");
        const finish = (out) => {
            ws.toast(deletedText(out));
            if (onDone) onDone(out);
        };
        const started = () => (onStart ? onStart([...many.map((x) => x.id), ...also]) : null);
        if (ws.samples && window.PlexoraConfirm && typeof window.PlexoraConfirm.choose === "function") {
            // The Samples page: core's own dialog, as Projects', Figures' and Captures' deletes are, with the
            // choices inside it.
            const content = h("div.sm-del-core", null, always,
                dataCard ? h("div.sm-del-group", null, dataCard, note, untouched)
                    : h("p.sm-del-always.is-quiet", null, icon("info", "xs"),
                        h("span", null, "It made no data files of its own; the tables it reads stay where they are.")),
                shared.length ? h("div.sm-del-group", null, h("span.sm-del-label", null, shared.length === 1
                    ? "Another notebook works on this data" : shared.length + " other notebooks work on this data"), ...sharedCards) : null);
            const asked = window.PlexoraConfirm.choose({
                title: many.length === 1 ? "Delete notebook?" : "Delete " + many.length + " notebooks?",
                body: named + ". This cannot be undone.",
                content,
                choices: [{ value: false, label: "Cancel", focus: true }, { value: true, label: go.textContent, kind: "danger" }],
            });
            requestAnimationFrame(() => {
                const dialog = content.closest("dialog");
                coreGo = dialog ? dialog.querySelector('[data-choice="1"]') : null;
                paint();
            });
            const yes = await asked;
            if (!yes) return null;
            const back = started();
            try {
                finish(await API.remove(nb.id, { data: withData, also: [...many.slice(1).map((x) => x.id), ...also] }));
            } catch (err) {
                if (back) back();
                ws.toast(err.message);
            }
            return null;
        }
        const cancel = button("Cancel");
        const close = ws.dialog((done) => {
            cancel.onclick = done;
            go.onclick = async () => {
                go.disabled = true;
                cancel.disabled = true;
                go.textContent = "Deleting…";
                const back = started();
                try {
                    const out = await API.remove(nb.id, { data: withData, also: [...many.slice(1).map((x) => x.id), ...also] });
                    done();
                    finish(out);
                } catch (err) {
                    if (back) back();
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
                        h("h1", null, many.length === 1 ? "Delete notebook?" : "Delete " + many.length + " notebooks?"),
                        many.length === 1
                            ? h("p", null, h("strong", null, ctxOf.name || plan.title || nb.title),
                                ctxOf.name ? " · " + (plan.title || nb.title) : "")
                            : h("p", null, many.slice(0, 3).map((x) => (x.context || {}).name || x.title).join(", ")
                                + (many.length > 3 ? " and " + (many.length - 3) + " more" : "")))),
                h("div.sm-del-body", null,
                    h("p.sm-del-always", null, icon("check", "xs"),
                        h("span", null, many.length === 1 ? "Its steps, their records and results are deleted."
                            : "Their steps, records and results are deleted.")),
                    dataCard ? h("div.sm-del-group", null, dataCard, note, untouched)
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
