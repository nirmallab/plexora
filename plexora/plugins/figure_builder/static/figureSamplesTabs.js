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
    <div class="open-project-toolbar fb-samples-bar">
        <div class="open-project-search">
            <span class="fas fa-magnifying-glass"></span>
            <input type="text" id="fb_library_search" placeholder="Search figures&hellip;" autocomplete="off">
        </div>
        <span class="fb-samples-count" id="fb_library_count">Loading&hellip;</span>
        <span class="fb-samples-spacer"></span>
        <button type="button" class="btn btn-primary open-project-create" id="fb_library_create">
            <span class="fas fa-plus"></span> New Figure&hellip;
        </button>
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
<div class="fb-library fb-samples-tab">
    <p class="fb-samples-lede">Everything you have captured that is not in a figure yet. Nothing here expires.</p>
    <div id="fb_captures_root" class="fb-bin"></div>
</div>`;

    window.PlexoraSamplesTabs = window.PlexoraSamplesTabs || {};

    window.PlexoraSamplesTabs.figures = {
        mount(host) {
            host.innerHTML = FIGURES;
            FigureLibrary.boot();
            // The delete dialog is bootstrap's; one left open must not outlive the tab.
            return () => document.querySelectorAll(".modal-backdrop").forEach((node) => node.remove());
        },
    };

    window.PlexoraSamplesTabs.captures = {
        mount(host) {
            host.innerHTML = CAPTURES;
            const grid = FigureCaptureBinGrid.boot();
            return () => { if (grid && typeof grid.destroy === "function") grid.destroy(); };
        },
    };
})();
