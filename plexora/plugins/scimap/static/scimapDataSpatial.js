// View data > Spatial: the cells where they are in the tissue, to look at.
//
// The notebook's own tissue map (ScimapEmbed, the WebGL scatter every step
// view uses) in its read-only form: the image (only when there are several),
// colour by any marker, number or label column with its layer, the legend's
// groups shown or hidden, point size, opacity and a number's colour map, pan, zoom and fit, the ROIs'
// outlines, a card for the cell under the pointer, and lasso selection.
// Nothing here writes: a selection is temporary, shared with the Data and
// Distributions tabs (and the viewer's selection bus) and gone when the sheet
// closes. "View in tissue" on a cell's card opens the image viewer centred on
// it (scimapViewerReturn.js reads the note left here).
//
// Public: ScimapDataSpatial.mount(host, shared) -> {destroy, shown}
window.ScimapDataSpatial = (function () {
    "use strict";
    const { h } = window.ScimapDom;
    const KEY = "plexora:scimap-dv-spatial";
    const FOCUS_KEY = "plexora:scimap-focus";

    function mount(host, shared) {
        const ws = shared.ws;
        const root = h("div.sm-dvs");
        host.append(root);
        let embed = null;
        let alive = true;
        // Kept per notebook across visits, as the sheet keeps its tab (scimapData.js).
        const key = KEY + ":" + shared.nbId;
        let kept = {};
        try { kept = JSON.parse(localStorage.getItem(key) || "{}") || {}; } catch (_) { kept = {}; }
        const save = (patch) => {
            kept = Object.assign(kept, patch);
            try { localStorage.setItem(key, JSON.stringify(kept)); } catch (_) { /* private mode */ }
        };
        const off = shared.on((what) => { if (what === "data") build(); });

        /** A color to start from: a phenotype or cluster column of the data shown (a subset has its own), else the
         *  first marker. */
        async function firstColor() {
            let roles = ws.view.roles || {};
            let names = (shared.working.columns || []).filter((c) => c.kind === "category").map((c) => c.name);
            try {
                const a = await shared.about();
                if (a.labels) names = Object.keys(a.labels);
                if (a.roles && Object.keys(a.roles).length) roles = a.roles;
            } catch (_) { /* All cells' columns stand in */ }
            const pick = ["labels", "clusters", "neighborhoods", "regions"].map((r) => names.find((n) => roles[n] === r)).find(Boolean);
            return pick || (shared.working.markers || [])[0] || null;
        }

        function imageFor() {
            const images = shared.working.images || [];
            const fromPick = window.ScimapImagePick && window.ScimapImagePick.get ? window.ScimapImagePick.get() : null;
            return [kept.image, fromPick, images[0]].find((i) => i && images.includes(i)) || images[0] || null;
        }

        function openInViewer(cell) {
            const context = ws.view.notebook.context || {};
            const project = cell.project || (context.kind === "dataset" ? cell.image : (context.projects || [])[0]);
            if (!project) return;
            // A table-only project asks for its image first, as every way to the viewer does.
            if (ws.askImageFirst && ws.askImageFirst(project)) return;
            if (Number.isFinite(cell.x) && Number.isFinite(cell.y)) {
                try {
                    sessionStorage.setItem(FOCUS_KEY, JSON.stringify({ project, x: cell.x, y: cell.y, width: 200, t: Date.now() }));
                } catch (_) { /* private mode: the viewer opens where it was */ }
            }
            ws.leaveReturn();
            ws.go(ws.viewerHref(project));
        }

        let building = 0;
        async function build() {
            const mine = ++building;
            if (embed) { embed.destroy(); embed = null; }
            shared.setSelection(null);
            root.innerHTML = "";
            const color = kept.color || await firstColor();
            if (!alive || mine !== building) return;
            const scatter = { key: "spatial", image: imageFor(), color, layer: kept.layer || null,
                points: kept.points || 1 };
            if (kept.opacity) scatter.opacity = kept.opacity;
            if (kept.cmap) scatter.cmap = kept.cmap;
            // Cells as dots, outlines or fills, and image or cells alone: kept as set on the map's bottom bar.
            const look = {};
            if (kept.mask) look.mask = kept.mask;
            if (kept.show) look.show = kept.show;
            if (kept.mode === "overlay") scatter.overlay = look; else scatter.overlay_off = look;
            embed = window.ScimapEmbed.create({
                notebookId: shared.nbId, dataId: shared.dataId, theme: "light",
                readOnly: true, outlines: true, inspect: true, dock: true, scatter,
                onColor: (column) => save({ color: column }),
                onPoints: (points) => save({ points }),
                onOpacity: (opacity) => save({ opacity }),
                onCmap: (cmap) => save({ cmap }),
                imageToggle: true,
                countImage: true,
                onImageMode: (mode) => save({ mode }),
                onOverlay: (key, value) => { if (key === "mask" || key === "show") save({ [key]: value }); },
                onSelection: (sel) => {
                    if (!sel || !sel.changed) return;
                    shared.setSelection(sel.count ? { rows: sel.rows, count: sel.count } : null);
                },
                onOpenInViewer: (cell) => openInViewer(cell),
            });
            root.append(embed.root);
            shared.clearSelection = () => { if (embed) embed.clear(); shared.setSelection(null); };
            requestAnimationFrame(() => { if (alive && embed) embed.resize(); });
        }

        // The image picker on the map is the notebook's (ScimapImagePick): follow it, and keep the choice here.
        const unwatch = window.ScimapImagePick && window.ScimapImagePick.watch ? window.ScimapImagePick.watch(() => {
            if (!embed || !alive) return;
            const image = window.ScimapImagePick.get();
            if (!image || image === (embed.scatter || {}).image) return;
            save({ image });
            embed.setScatter(Object.assign({}, embed.scatter, { image }));
        }) : null;

        build();
        return {
            destroy() {
                alive = false;
                off();
                if (typeof unwatch === "function") unwatch();
                shared.clearSelection = null;
                if (embed) embed.destroy();
                root.remove();
            },
            shown() { if (embed) requestAnimationFrame(() => embed.resize()); },
        };
    }

    return { mount };
})();
