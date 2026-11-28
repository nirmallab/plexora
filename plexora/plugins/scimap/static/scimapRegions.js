// Regions from the viewer: which regions drawn in Plexora become columns,
// and what happens where two overlap.
//
// The regions are the viewer's (one record, the ROI store); this step only
// chooses. Its run is Scimap Pro's hl.syncFromViewer, one call per project.
// When the regions change in the viewer, the server notes it at once and the
// step follows when the notebook is idle (notebooks.sync_regions): the
// pending banner says what changed until it has.
window.ScimapRegions = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const UI = () => window.ScimapUi;
    const setups = new Map();

    function base() {
        const r = document.getElementById("sm_workspace");
        return ((r && r.dataset.base) || "/plugins/scimap").replace(/\/$/, "");
    }

    async function json(path) {
        const response = await fetch(base() + path);
        let body = null;
        try { body = await response.json(); } catch (err) { body = null; }
        if (!response.ok || !body || body.success === false) {
            throw new Error((body && body.message) || ("The server answered " + response.status));
        }
        return body;
    }

    function load(cell, ctx, fresh) {
        const key = cell.id;
        if (fresh || !setups.has(key)) {
            const promise = json("/api/notebooks/" + encodeURIComponent(ctx.nb.id) + "/regions/setup?cell=" +
                encodeURIComponent(cell.id)).then((a) => a.setup);
            promise.catch(() => setups.delete(key));
            setups.set(key, promise);
        }
        return setups.get(key);
    }

    /** Forget what was read, so the next draw asks again (a poll saw the regions change). */
    function reset() { setups.clear(); }

    function plural(count, word) {
        return n(count) + " " + word + (count === 1 ? "" : "s");
    }

    function categoryRow(cat, picked, images, onToggle) {
        const on = picked.has(cat.label);
        const where = Object.keys(cat.images || {}).length;
        const box = h("input.sm-check", { type: "checkbox", checked: on || null,
            "aria-label": "Use " + cat.label, onchange: (e) => onToggle(cat.label, e.target.checked) });
        return h("label.sm-region-row", null,
            box,
            h("span.sm-region-swatch", { style: "background:" + (cat.color || "var(--sm-ink-3)") }),
            h("span.sm-region-name", null, cat.label),
            h("span.sm-region-meta", null, plural(cat.count, "region") +
                (images > 1 ? " on " + where + " of " + images + " images" : "") +
                (cat.solid ? " · " + plural(cat.solid, "3-D region") + " left out" : "")));
    }

    function form(cell, ctx) {
        const wrap = h("div.sm-regions", { "data-guide": "regions.form" },
            h("p.sm-unit", null, "Reading the regions drawn in the viewer…"));
        load(cell, ctx).then((setup) => paint(wrap, setup, cell, ctx)).catch((err) => {
            wrap.innerHTML = "";
            wrap.append(h("div.sm-failure", null, h("p", null, err.message)));
        });
        return wrap;
    }

    function paint(wrap, setup, cell, ctx) {
        wrap.innerHTML = "";
        const params = cell.params || {};
        const plainCats = setup.categories.filter((c) => !c.qc);
        const qcCats = setup.categories.filter((c) => c.qc);
        const images = setup.images.length;
        if (!setup.categories.length) {
            const project = (setup.images[0] || {}).project;
            wrap.append(h("div.sm-banner", null, icon("map"),
                h("span.sm-banner-text", null, h("strong", null, "No regions are drawn in the viewer yet. "),
                    "Draw them with Regions in the viewer; they come in here by themselves."),
                project ? button("Open the viewer", { class: "sm-btn-sm", icon: "external",
                    onclick: () => window.open(ctx.viewerUrl(project), "_blank") }) : null));
            existing(wrap, setup);
            return;
        }
        const picked = new Set(params.categories || setup.chosen);
        const qcPicked = new Set(params.qc || setup.qc_chosen);
        const save = () => ctx.setParams(cell.id, { categories: [...picked], qc: [...qcPicked] });

        wrap.append(h("div.sm-form-label", null, "Regions"),
            h("div.sm-region-list", { role: "group", "aria-label": "Categories of regions" },
                plainCats.map((cat) => categoryRow(cat, picked, images, (label, on) => {
                    if (on) picked.add(label); else picked.delete(label);
                    save();
                }))));
        if (qcCats.length) {
            wrap.append(h("div.sm-form-label", null, "Quality-control regions",
                h("span.sm-form-hint", null, " · in a column of their own, " + (params.label || setup.label) + "_qc")),
            h("div.sm-region-list", { role: "group", "aria-label": "Quality-control regions" },
                qcCats.map((cat) => categoryRow(cat, qcPicked, images, (label, on) => {
                    if (on) qcPicked.add(label); else qcPicked.delete(label);
                    save();
                }))));
        }
        const overlap = UI().segmented({ label: "Where regions overlap",
            choices: setup.overlaps.map((o) => ({ value: o.value, label: o.label })),
            value: params.overlap || "combine",
            onChange: (v) => ctx.setParams(cell.id, { overlap: v }) });
        wrap.append(h("div.sm-form-label", null, "Where regions overlap",
            h("span.sm-form-hint", null, " · a cell inside two regions")), overlap.node);
        const label = h("input.sm-input", { type: "text", value: params.label || setup.label, spellcheck: "false",
            "aria-label": "Column name", onchange: (e) => ctx.setParams(cell.id, { label: e.target.value.trim() || null }) });
        wrap.append(h("div.sm-form-label", null, "Column", h("span.sm-form-hint", null,
            " · the region's category; each region's own name goes in <column>_name")), label);

        // Each image: how many regions, and whether its cells land on it.
        const rows = setup.images.map((img) => h("div.sm-region-image" + (img.problem ? ".is-warn" : ""), null,
            h("span.sm-region-name", null, img.name),
            h("span.sm-region-meta", null, img.regions ? plural(img.regions, "region")
                : (img.shown ? "No regions · its cells are labelled No regions" : "Shares its project's regions with another image")),
            img.problem ? h("span.sm-region-warn", { "data-tooltip": img.problem }, icon("warning", "xs"), img.problem) : null));
        wrap.append(h("div.sm-form-label", null, "Images"), h("div.sm-region-images", null, rows));
        existing(wrap, setup);
        wrap.append(h("p.sm-form-hint", null, "A cell is in a region when its centre is. Cells in no region are labelled " +
            "Outside. Regions drawn, reshaped or deleted in the viewer later update these columns by themselves."));
        const blocked = setup.images.some((i) => i.problem && i.regions);
        wrap.append(h("div.sm-form-actions", null, button(cell.run ? "Update the regions" : "Bring the regions in", {
            class: "sm-btn-primary", icon: "play", disabled: blocked || null,
            onclick: () => ctx.run(cell.id) })));
    }

    function existing(wrap, setup) {
        if (!(setup.existing || []).length) return;
        const words = { viewer: "from the viewer's Map to cells", qc: "QC regions", named: "named for regions", step: "made by another Regions step" };
        wrap.append(h("div.sm-banner.is-quiet", null, icon("info"),
            h("span.sm-banner-text", null, "Already in the data, and usable in every step as they are: ",
                setup.existing.map((c, i) => h("span", null, i ? ", " : "", h("code", null, c.name), " (" + (words[c.kind] || c.kind) + ")")))));
    }

    /** The banner of a done step whose regions changed in the viewer. */
    function pendingBanner(cell, ctx) {
        const pending = cell.pending;
        if (!pending) return null;
        return h("div.sm-banner.sm-regions-pending", { role: "status" }, icon("refresh"),
            h("span.sm-banner-text", null, h("strong", null, "The regions changed in the viewer: "),
                (pending.text || "regions changed") + ". The columns update when the notebook is idle."),
            button("Update now", { class: "sm-btn-sm", onclick: () => ctx.run(cell.id) }));
    }

    return { form, pendingBanner, reset };
})();
