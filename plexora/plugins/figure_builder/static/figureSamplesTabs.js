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
    <div class="open-project-toolbar">
        <div class="open-project-search">
            <span class="fas fa-magnifying-glass"></span>
            <input type="text" id="fb_library_search" placeholder="Search figures&hellip;" autocomplete="off">
        </div>
    </div>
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
    <div class="modal fade" id="fb_delete_modal" tabindex="-1" aria-hidden="true">
        <div class="modal-dialog modal-dialog-centered">
            <div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title">Delete figure?</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
                </div>
                <div class="modal-body">
                    <p>Delete <strong id="fb_delete_modal_name"></strong>? Its layout, captured
                        scenes and previews are removed from disk and cannot be recovered.</p>
                    <p class="fb-muted">The images it referenced are untouched.</p>
                </div>
                <div class="modal-footer">
                    <button type="button" class="btn btn-outline-light" data-bs-dismiss="modal">Cancel</button>
                    <button id="fb_delete_modal_confirm" type="button" class="btn btn-danger"
                            data-bs-dismiss="modal">Delete</button>
                </div>
            </div>
        </div>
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

    window.PlexoraSamplesTabs = window.PlexoraSamplesTabs || {};

    window.PlexoraSamplesTabs.figures = {
        mount(host, ctx) {
            const c = ctx || {};
            host.innerHTML = FIGURES;
            const bar = host.querySelector(".open-project-toolbar");
            if (c.subtitle) c.subtitle.innerHTML = COUNT; else bar.insertAdjacentHTML("beforeend", COUNT);
            if (c.actions) c.actions.innerHTML = CREATE; else bar.insertAdjacentHTML("beforeend", CREATE);
            FigureLibrary.boot();
            // The delete dialog is bootstrap's; one left open must not outlive the tab.
            return () => document.querySelectorAll(".modal-backdrop").forEach((node) => node.remove());
        },
    };

    window.PlexoraSamplesTabs.captures = {
        mount(host, ctx) {
            const c = ctx || {};
            host.innerHTML = CAPTURES;
            const grid = FigureCaptureBinGrid.boot();
            // The bin's own count ("12 captures"), said under "Samples" as the other tabs say theirs.
            const own = host.querySelector('[data-role="count"]');
            let watch = null;
            if (c.subtitle && own) {
                const copy = () => { c.subtitle.textContent = own.textContent || "Everything captured that is not in a figure yet"; };
                copy();
                watch = new MutationObserver(copy);
                watch.observe(own, { childList: true, characterData: true, subtree: true });
            }
            return () => {
                if (watch) watch.disconnect();
                if (grid && typeof grid.destroy === "function") grid.destroy();
            };
        },
    };
})();
