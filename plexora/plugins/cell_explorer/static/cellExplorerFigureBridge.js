/**
 * cellExplorerFigureBridge.js - what Cell Explorer tells a figure about itself.
 *
 * Two DOM events and no import in either direction, exactly as
 * cellExplorerRoiBridge.js already does between this plugin and ROI: a build
 * with one and not the other has to work, and a listener nobody dispatches to
 * simply never fires.
 *
 *   plexora:figure-capture-state   "describe what you are drawing"
 *   plexora:figure-restore-state   "here is what you were drawing"
 *
 * ## What is restored, and what deliberately is not
 *
 * Which COLUMN is showing can be restored without persisting -- `select()`
 * takes `{persist: false}`, which exists precisely so a column can be shown
 * without becoming the project's remembered choice. That is the part that
 * matters: a panel captured on a phenotype map reopens on the phenotype map.
 *
 * The palette, the hidden rows and the manual range are PERSISTED preferences.
 * Applying them would be an edit to the project's own Cell Explorer settings,
 * made because the user looked at a figure panel -- which is the thing a figure
 * must never do. So they are reported rather than applied, and the figure says
 * which part the live viewer is not reproducing.
 *
 * ## What an export reads
 *
 * Figure Builder's export draws this layer itself, at print resolution, from
 * a colour per cell that `server/figure.py` rebuilds out of this state
 * (`Plugin.cell_colours_factory`). So the state carries the colours as they
 * were RESOLVED -- `categorical.resolved`, every visible category's colour,
 * palette ones included, the way `CellExplorerColors.buildLUT` assigned them,
 * and `continuous.domain`, the range actually drawn -- and the server never
 * re-derives the palette's position-based assignment. Panels captured before
 * these existed export with the colours the user chose and nothing else.
 */
(function () {
    const PLUGIN_NAME = "cell_explorer";

    function record() {
        return window.__plexora?.plugins?.get(PLUGIN_NAME) || null;
    }

    function controller() {
        return record()?.sidebarController || null;
    }

    /**
     * Every visible category's colour, exactly as `_fillCategorical` picks it:
     * a valid chosen colour, else the palette colour of its legend position;
     * `Unassigned` (cells with no value) unless that row is hidden.
     */
    // PlexoraColorRamps.parseHex's test, here so the bridge reads no ramp.
    const isHex = (value) => /^#[0-9a-f]{6}$/i.test(String(value || "").trim());

    function resolvedColours(state, column) {
        const entry = state.categorical(column);
        const chosen = entry.colors || {};
        const hidden = new Set(entry.hidden || []);
        const out = {};
        (state.descriptor?.(column)?.categories || []).forEach((category, index) => {
            const label = category.value;
            if (hidden.has(label)) return;
            out[label] = isHex(chosen[label])
                ? chosen[label] : CellExplorerColors.defaultCategoryColor(index);
        });
        const unassigned = CellExplorerColors.UNASSIGNED_LABEL;
        if (!hidden.has(unassigned)) {
            out[unassigned] = isHex(chosen[unassigned])
                ? chosen[unassigned] : CellExplorerColors.UNASSIGNED;
        }
        return out;
    }

    window.addEventListener("plexora:figure-capture-state", (event) => {
        const cell = controller();
        const state = cell?.state;
        if (!state || !state.column) return;   // nothing showing: contribute nothing

        const column = state.column;
        const kind = state.kindFor(column);
        event.detail?.contribute?.(PLUGIN_NAME, {
            version: record()?.definition?.version || "",
            state: {
                column: column,
                kind: kind,
                display: { ...state.settings.display },
                // The per-column preferences, and the colours they resolved
                // to, for the export's server-side render (see the header).
                categorical: kind === "categorical"
                    ? { ...state.categorical(column), resolved: resolvedColours(state, column) }
                    : null,
                continuous: kind === "continuous"
                    ? { ...state.continuous(column), domain: state.domainFor(column) }
                    : null,
            },
        });
    });

    window.addEventListener("plexora:figure-restore-state", (event) => {
        const wanted = event.detail?.plugins?.[PLUGIN_NAME];
        const report = event.detail?.report;
        if (!wanted) return;

        const cell = controller();
        if (!cell) return;   // not open; Figure Builder records "skipped" for us

        const state = wanted.state || {};
        if (!state.column) {
            report?.(PLUGIN_NAME, "ok");
            return;
        }

        // Without persisting: showing a column for a figure panel is not the
        // same as choosing it for the project.
        const alreadyShowing = cell.state?.column === state.column;
        if (!alreadyShowing) cell.select(state.column, { persist: false });

        // The palette and the hidden rows are the project's own settings and
        // are left alone. "partial" is the honest answer whenever they differ.
        const current = cell.state?.categorical?.(state.column);
        const wantedHidden = (state.categorical?.hidden || []).join("|");
        const currentHidden = (current?.hidden || []).join("|");
        report?.(PLUGIN_NAME, wantedHidden === currentHidden ? "ok" : "partial");
    });
})();
