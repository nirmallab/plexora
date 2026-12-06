/**
 * figureSamplesTabs.js -- Figures and Captures as tabs of the Samples page.
 *
 * Core's Samples page draws a plugin's tab in place (views/samplesTabs.js): it
 * loads this plugin's files and calls `mount(host)` on what is registered here
 * under the tab's panel id (NavItem `panel` in __init__.py). Each mount lays
 * down the markup its controller expects and boots that controller -- the same
 * FigureLibrary and FigureCaptureBinGrid the standalone pages ran, so the list,
 * the search, rename, duplicate, delete and "Add to figure" are not a second
 * implementation.
 *
 * Captures is a tab of its own beside Figures (owner, 2026-12-05): a capture is
 * not a figure, and a tab inside a tab was one more place to look.
 */
(function () {
    "use strict";

    const FIGURES = `
<div class="fb-library fb-samples-tab">
    <div id="fb_library_results" class="project-results project-grid"></div>
    <div id="fb_library_empty" class="open-project-state" hidden>
        <span class="fas fa-images open-project-state-icon"></span>
        <p>No figures yet</p>
        <p class="fb-muted">Open a project, find a view worth keeping, and capture it &mdash;
            or start an empty figure here.</p>
        <button type="button" class="btn btn-primary" id="fb_library_create_empty">Create your first figure&hellip;</button>
    </div>
    <div id="fb_library_no_results" class="open-project-state" hidden>
        <span class="fas fa-magnifying-glass open-project-state-icon"></span>
        <p>No figures match your search</p>
    </div>
</div>`;

    const CAPTURES = `
<div class="fb-library fb-samples-tab fb-samples-captures">
    <div id="fb_captures_root" class="fb-bin"></div>
</div>`;

    // The count under "Samples" and the tab's button where Projects keeps Import (core hands both over:
    // `ctx.subtitle`, `ctx.actions`), so every tab is the same from the outside (owner, 2026-12-05).
    const COUNT = '<span id="fb_library_count">Loading&hellip;</span>';
    const CREATE = `<button type="button" class="btn btn-primary open-project-create" id="fb_library_create">
            <span class="fas fa-plus"></span> New Figure&hellip;</button>`;

    /** The library on core's Samples toolbar (owner, 2026-12-05): Select all with a bulk Delete, the
     *  search, the sort and grid or list -- as Projects has them. The library keeps its own cards'
     *  actions (rename, duplicate, delete); this adds the tick and the row. */
    const SORTS = {
        updated: (a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")),
        created: (a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")),
        name: (a, b) => String(a.title || "").localeCompare(String(b.title || ""), undefined, { sensitivity: "base", numeric: true }),
    };

    function withToolbar(library, c) {
        const selected = new Set();
        let shown = [];
        const bar = c.toolbar({
            select: { onAll: (on) => { if (on) shown.forEach((f) => selected.add(f.figure_id)); else selected.clear(); library.render(); } },
            bulk: [{ label: "Delete…", icon: "trash", danger: true, onClick: () => deleteChosen() }],
            search: { placeholder: "Search figures…", onInput: (q) => { library.query = q; library.render(); } },
            sort: { options: [{ value: "updated", label: "Recently Changed" }, { value: "created", label: "Date Created" },
                { value: "name", label: "Name (A–Z)" }], onChange: () => library.render() },
            view: { onChange: () => library.render() },
        });
        const baseFiltered = library.filtered.bind(library);
        library.filtered = () => {
            shown = baseFiltered().sort(SORTS[bar.sort] || SORTS.updated);
            return shown;
        };
        const baseCard = library.cardMarkup.bind(library);
        library.cardMarkup = (figure) => {
            const id = FigureSchema.escapeHtml(figure.figure_id);
            const on = selected.has(figure.figure_id);
            // Delete asks with core's dialog, as every Samples tab does, not the library's Bootstrap modal.
            let html = baseCard(figure).trim().replace(/\s*data-bs-toggle="modal"\s*data-bs-target="#fb_delete_modal"/g, "");
            // The tick that selects without opening, first in the card as on Projects' cards.
            html = html.replace(/^<div class="project-card([^"]*)">/, (m, rest) =>
                `<div class="project-card${rest}${on ? " is-selected" : ""}" data-figure-card="${id}">`
                + `<span class="project-select" role="checkbox" tabindex="0" aria-checked="${on}" title="Select"`
                + ` data-select-figure="${id}"><span class="fas fa-check"></span></span>`);
            if (bar.view === "list") {
                html = html.replace(/project-card-(link|name|date)/g, "project-row-$1").replace(/class="project-card/, 'class="project-row');
            }
            return html;
        };
        const baseRender = library.render.bind(library);
        library.render = () => {
            baseRender();
            library.resultsEl.classList.toggle("project-list", bar.view === "list");
            library.resultsEl.classList.toggle("project-grid", bar.view !== "list");
            for (const id of Array.from(selected)) if (!library.figures.some((f) => f.figure_id === id)) selected.delete(id);
            bar.setSelection(shown.filter((f) => selected.has(f.figure_id)).length, shown.length);
        };
        library.resultsEl.addEventListener("click", async (event) => {
            const del = event.target.closest('[data-fb-action="delete"]');
            if (del) {
                event.preventDefault();
                event.stopPropagation();
                const figure = library.figures.find((f) => f.figure_id === del.dataset.figureId);
                selected.clear();
                selected.add(del.dataset.figureId);
                await deleteChosen(figure ? figure.title : null);
                return;
            }
            const tick = event.target.closest("[data-select-figure]");
            if (!tick) return;
            event.preventDefault();
            event.stopPropagation();
            const id = tick.dataset.selectFigure;
            if (selected.has(id)) selected.delete(id); else selected.add(id);
            library.render();
        }, true);
        async function deleteChosen(name) {
            const ids = Array.from(selected);
            if (!ids.length) return;
            const ok = await window.PlexoraConfirm.ask({
                title: ids.length === 1 ? `Delete “${name || "this figure"}”?` : `Delete ${ids.length} figures?`,
                body: "Their layouts, captured scenes and previews are removed from disk and cannot be recovered. "
                    + "The images they referenced are untouched.",
                confirm: ids.length === 1 ? "Delete figure" : `Delete ${ids.length} figures`,
            });
            if (!ok) return;
            const task = window.PlexoraStatus?.begin("Deleting");
            let failed = 0;
            for (const id of ids) {
                const result = await library.api.deleteFigure(id);
                if (result.ok) selected.delete(id); else failed += 1;
            }
            if (failed) task?.fail(failed === 1 ? "1 figure could not be deleted" : `${failed} figures could not be deleted`);
            else task?.done();
            library.refresh();
        }
        library.render();
    }

    /** The bin on core's Samples toolbar: Select all (its All and None), its Add to figure and Delete as
     *  the selection bar's actions, the search, its two filters (Bookmarked, Previously used) beside it,
     *  a sort and grid or list. Its own bar and foot -- made for the canvas dialog -- are hidden here. */
    const CAPTURE_SORTS = {
        newest: (a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")),
        oldest: (a, b) => String(a.created_at || "").localeCompare(String(b.created_at || "")),
        name: (a, b) => String(a.label || a.datasource || "").localeCompare(String(b.label || b.datasource || ""),
            undefined, { sensitivity: "base", numeric: true }),
    };

    function capturesToolbar(grid, host, c) {
        const root = host.querySelector(".fb-samples-captures");
        const press = (role) => { const b = host.querySelector(`[data-role="${role}"]`); if (b && !b.disabled) b.click(); };
        // The bin's own filter chips, worn as toolbar buttons; each presses the real one.
        const chip = (role, label, iconName, title) => {
            if (!host.querySelector(`[data-role="${role}"]`)) return null;
            const b = document.createElement("button");
            b.type = "button";
            b.className = "fb-samples-chip";
            b.title = title;
            b.innerHTML = (iconName ? `<span class="fas fa-${iconName}" aria-hidden="true"></span> ` : "") + label;
            b.addEventListener("click", () => press(role));
            b.dataset.mirror = role;
            return b;
        };
        const chips = [chip("bookmarked", "Bookmarked", "bookmark", "Show only the views bookmarked in the viewer (M)"),
            chip("used", "Previously used", "", "Show the images already used in a figure")].filter(Boolean);
        const bar = c.toolbar({
            select: { onAll: (on) => press(on ? "all" : "none") },
            bulk: [{ label: "Add to figure…", icon: "plus", onClick: () => press("add") },
                { label: "Delete…", icon: "trash", danger: true, onClick: () => press("delete") }],
            search: { placeholder: "Search by name, image or channel…", onInput: (q) => grid.setQuery(q) },
            extras: chips,
            sort: { options: [{ value: "newest", label: "Newest First" }, { value: "oldest", label: "Oldest First" },
                { value: "name", label: "Image (A–Z)" }], onChange: () => grid.render() },
            view: { onChange: () => grid.render() },
        });
        const baseRender = grid.render.bind(grid);
        grid.render = () => {
            if (Array.isArray(grid.captures)) grid.captures.sort(CAPTURE_SORTS[bar.sort] || CAPTURE_SORTS.newest);
            baseRender();
            root.classList.toggle("is-list", bar.view === "list");
            chips.forEach((b) => {
                const real = host.querySelector(`[data-role="${b.dataset.mirror}"]`);
                const on = real && real.getAttribute("aria-pressed") === "true";
                b.classList.toggle("is-active", Boolean(on));
                b.setAttribute("aria-pressed", String(Boolean(on)));
            });
            const shown = typeof grid.filtered === "function" ? grid.filtered() : [];
            const picked = shown.filter((x) => grid.checked.has(x.capture_id)).length;
            bar.setSelection(picked, shown.length);
        };
        grid.render();
    }

    window.PlexoraSamplesTabs = window.PlexoraSamplesTabs || {};

    window.PlexoraSamplesTabs.figures = {
        mount(host, ctx) {
            const c = ctx || {};
            host.innerHTML = FIGURES;
            if (c.crumb) c.crumb.textContent = "All figures";
            if (c.subtitle) c.subtitle.innerHTML = COUNT; else host.insertAdjacentHTML("afterbegin", COUNT);
            if (c.actions) c.actions.innerHTML = CREATE; else host.insertAdjacentHTML("afterbegin", CREATE);
            const library = FigureLibrary.boot();
            if (library && c.toolbar) withToolbar(library, c);
            // The delete dialog is bootstrap's; one left open must not outlive the tab.
            return () => document.querySelectorAll(".modal-backdrop").forEach((node) => node.remove());
        },
    };

    window.PlexoraSamplesTabs.captures = {
        mount(host, ctx) {
            const c = ctx || {};
            host.innerHTML = CAPTURES;
            if (c.crumb) c.crumb.textContent = "All captures";
            const grid = FigureCaptureBinGrid.boot();
            if (grid && c.toolbar) capturesToolbar(grid, host, c);
            // The bin asks with Figure Builder's own dialog; on the Samples page every tab asks with core's.
            // A class declaration is a global binding, not a property of window: typeof, not window.FigureConfirm.
            const ownAsk = typeof FigureConfirm !== "undefined" ? FigureConfirm.ask : null;
            if (ownAsk && window.PlexoraConfirm) FigureConfirm.ask = (options) => window.PlexoraConfirm.ask(options);
            // The bin's own count ("12 captures"), said under "Samples" as the other tabs say theirs.
            const own = host.querySelector('[data-role="count"]');
            let watch = null;
            if (c.subtitle && own) {
                // Only a count, never the empty moment while the bin reads its list: no flicker.
                c.subtitle.textContent = "Loading…";
                const copy = () => { if (own.textContent.trim()) c.subtitle.textContent = own.textContent; };
                copy();
                watch = new MutationObserver(copy);
                watch.observe(own, { childList: true, characterData: true, subtree: true });
            }
            return () => {
                if (ownAsk) FigureConfirm.ask = ownAsk;
                if (watch) watch.disconnect();
                if (grid && typeof grid.destroy === "function") grid.destroy();
            };
        },
    };
})();
