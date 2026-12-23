// The documentation's screenshots, as data. tools/docs/screenshots.mjs runs
// each entry: open `url`, run `steps`, wait for the network to go quiet, save
// website/public/media/<name>.webp at 2000x1250.
//
// Steps: {click: css} {at: [x, y]} (CSS px in the 1280x800 page) {hover: css}
// {drag: [[x, y], ...]} (press, move through, release) {move: [x, y]} (hover there)
// {goto: url} (load another page) {if: "js", then: [steps]} (only while true)
// {key: "m", modifiers: 4} (1 Alt, 2 Ctrl, 4 Meta, 8 Shift) {type: "text"}
// {eval: "js"} {waitFor: "js expression"} {wait: ms} {settle: quiet ms}.
// `{data}` in a step is replaced by $PLEXORA_DOCS_DATA, a folder holding the
// public demo files the import shots pick (see CONTRIBUTING_DOCS.md).
// `limit` caps each wait for the network (ms), for pages that poll.
// `manual: true` marks a shot taken by hand (a notebook); the script skips it.

/** Channels with their own colours and auto contrast, on any project whose
 * image has these markers; `soften` widens each window's top by that factor
 * (auto contrast is set for reading one channel, and four at full stretch
 * add up to white). Idempotent: the project remembers them. */
const channels = (want, soften = 2.2) => ({
    eval: `(async () => {
        await window.__plexoraReady;
        const s = __plexora.viewerSidebar;
        const want = ${JSON.stringify(want)};
        for (let i = 0; i < want.length; i += 1) {
            if (!s.channelSlots[i]) s.createAdditionalSlot(s.channelSlots.map((x) => x.name));
            s.setSlotMarker(i, want[i][0], { enable: true, reveal: true });
            if (!s.channelSlots[i].enabled) s.setSlotEnabled(i, true);
            s.setSlotColor(i, want[i][1], true);
        }
        while (s.channelSlots.filter((x) => x.visible).length > want.length) {
            s.removeChannelSlot(s.channelSlots.length - 1);
        }
        for (let i = 0; i < want.length; i += 1) {
            await s.autoChannel(i, { force: true });
            const [lo, hi] = s.channelSlots[i].range;
            s.setSlotRange(i, [lo, Math.round(lo + (hi - lo) * ${soften})], true);
        }
        s.selectSlot(0);
    })()`,
});

const EXEMPLAR = channels([["DNA_6", "#3d7dff"], ["CD45", "#ff3d9a"], ["ECAD", "#ffb020"], ["SMA", "#2bd46f"]]);

/** Fit the view to a rectangle in OpenSeadragon viewport units (image width = 1). */
const view = (x, y, w, h) => ({
    eval: `(() => {
        const v = __plexora.seaDragonViewer.viewer.viewport;
        v.fitBounds(new OpenSeadragon.Rect(${x}, ${y}, ${w}, ${h}), true);
    })()`,
});

const cells = (mode) => ({ click: `#cell_mode_${mode}` });

/** Regions for the ROI shots, imported once as GeoJSON in exemplar-001's
 * image pixels (the import refuses a document without the `plexora` member
 * that says what its coordinates are). */
const ROI_CATEGORIES = [
    ["c-docs-immune", "Immune aggregate", "#ff4fa3"],
    ["c-docs-tumor", "Tumor", "#ffb020"],
    ["c-docs-stroma", "Stroma", "#2bd46f"],
];
const ROIS = {
    type: "FeatureCollection",
    plexora: {
        schema_version: 1,
        coordinate_space: { type: "image_pixels", width: 2511, height: 3139, origin: "top-left", axis_order: "xy" },
        categories: ROI_CATEGORIES.map(([id, label, color], i) => ({ id, label, color, visible: true, locked: false, sort_order: i + 1 })),
    },
    features: [
        ["Immune aggregate", "#ff4fa3", [[1047, 933], [1315, 898], [1404, 1148], [1350, 1540], [1118, 1576], [958, 1326]]],
        ["Tumor", "#ffb020", [[83, 1398], [547, 1326], [690, 1755], [547, 2183], [190, 2273], [47, 1826]]],
        ["Stroma", "#2bd46f", [[1475, 1683], [1886, 1630], [2082, 2005], [1868, 2290], [1529, 2183]]],
    ].map(([category, color, ring], i) => ({
        type: "Feature",
        geometry: { type: "Polygon", coordinates: [[...ring, ring[0]]] },
        properties: { category_id: ROI_CATEGORIES[i][0], category, category_color: color, name: `${category} 1` },
    })),
};

const importRois = (datasource) => ({
    eval: `(async () => {
        const q = new URLSearchParams({ datasource: ${JSON.stringify(datasource)} });
        const state = await (await fetch("/plugins/roi/api/state?" + q)).json();
        if ((state.categories || []).some((c) => c.label === "Tumor")) return;
        await fetch("/plugins/roi/api/import", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ datasource: ${JSON.stringify(datasource)}, base_revision: state.revision,
                                   document: ${JSON.stringify(ROIS)} }),
        });
    })()`,
});

/** Local chip › Add a server… › Add a new server: the preset cards. */
const ADD_SERVER = [
    { click: "#quick_view_where" },
    { wait: 400 },
    { eval: "[...document.querySelectorAll('[role=menuitem], button, li')].find((e) => /Add a server/.test(e.textContent) && e.offsetParent)?.click()" },
    { wait: 800 },
    { eval: "[...document.querySelectorAll('button')].find((b) => /Add a new server/.test(b.textContent) && b.offsetParent)?.click()" },
    { waitFor: "[...document.querySelectorAll('dialog[open], [role=dialog]')].some((d) => /A Slurm cluster/.test(d.innerText))" },
];

/** Open one preset card by its title. */
const preset = (title) => ({
    eval: `[...document.querySelectorAll("button, [role=button], div")]
        .find((e) => e.children.length && e.textContent.trim().startsWith(${JSON.stringify(title)})
                     && e.offsetParent && e.getBoundingClientRect().height < 150)?.click()`,
});

/** Type into the open dialog's fields, found by the start of their label.
 * Nothing is submitted: every server shot ends with the form on screen. */
const fill = (values) => ({
    eval: `(() => {
        const values = ${JSON.stringify(values)};
        const fields = [...document.querySelectorAll("dialog[open] input, [role=dialog] input")].filter((e) => e.offsetParent);
        for (const [label, value] of Object.entries(values)) {
            const field = fields.find((e) => (e.labels?.[0]?.textContent || "").trim().startsWith(label));
            if (!field) continue;
            const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
            set.call(field, value);
            field.dispatchEvent(new Event("input", { bubbles: true }));
            field.dispatchEvent(new Event("change", { bubbles: true }));
        }
        document.activeElement?.blur();
    })()`,
});

/** Three Figure Builder captures of exemplar-001, taken once: C opens the
 * frame, S takes it. Stops at three however often the script runs. */
const CAPTURES = {
    eval: `(async () => {
        const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
        const press = (k) => document.dispatchEvent(new KeyboardEvent("keydown", { key: k, code: "Key" + k.toUpperCase(), bubbles: true }));
        const count = () => Number(document.querySelector(".fb-strip-count")?.textContent || 0);
        const v = __plexora.seaDragonViewer.viewer.viewport;
        for (const [x, y, w, h] of [[0.3, 0.45, 0.4, 0.33], [0.05, 0.5, 0.3, 0.25], [0.55, 0.6, 0.3, 0.25]]) {
            if (count() >= 3) break;
            v.fitBounds(new OpenSeadragon.Rect(x, y, w, h), true);
            await sleep(2500);
            press("c");
            await sleep(800);
            press("s");
            await sleep(3000);
        }
    })()`,
};

/** A figure on the Figure Canvas with the three captures placed on its
 * first page: the library's first figure, or a new one. Each step only runs
 * while its part is missing, so a second run changes nothing. */
const OBJECTS = "Number(document.body.innerText.match(/(\\d+) objects?/)?.[1] || 0)";
const TRAY = "document.querySelectorAll('#fb_tray_panel .fb-tray-item').length";
const button = (text) => ({
    eval: `[...document.querySelectorAll("button")].find((b) => b.textContent.trim().startsWith(${JSON.stringify(text)}) && b.offsetParent)?.click()`,
});
const place = (n, x, y) => ({ if: `${OBJECTS} < ${n} && ${TRAY} > 0`, then: [{ drag: [[170, 300], [400, 290], [600, 280], [x - 10, y], [x, y]] }, { wait: 2000 }] });
const FIGURE = [
    { goto: "/plugins/figure_builder/figures" },
    { eval: `(() => {
        const a = document.querySelector('#fb_library_results a[href*="/figure/fig_"]');
        if (a) location.href = a.href; else document.getElementById("fb_library_create").click();
    })()` },
    { wait: 3500 },
    { settle: 900 },
    { if: `${OBJECTS} < 3 && ${TRAY} === 0`, then: [button("Captures"), { wait: 1500 }, button("Select all"), { wait: 500 }, button("Add to this figure"), { wait: 4000 }] },
    place(1, 770, 250),
    place(2, 885, 250),
    place(3, 770, 370),
    { at: [1150, 640] },
];

/** Open the navbar menu whose toggle has this id. */
const menu = (id) => ({ click: `#${id}` });

/** Cell display opacity, 0..1, through the sidebar's own slider. */
const opacity = (value) => ({
    eval: `(() => {
        const el = document.getElementById("cell_layer_opacity");
        if (!el) return;
        el.value = String(${value} * (Number(el.max) || 1));
        el.dispatchEvent(new Event("input", { bubbles: true }));
        el.dispatchEvent(new Event("change", { bubbles: true }));
    })()`,
});

/** Orion crop's two layer cards in a known state: the H&E layer listed but
 * off and folded, the multiplex image on and open. Clicks only what differs. */
const ORION_LAYERS = {
    eval: `(() => {
        const [he, img] = document.querySelectorAll("#layer_card_list > .layer-card");
        const off = (c) => c.classList.contains("is-layer-off");
        const folded = (c) => c.classList.contains("is-collapsed");
        if (!off(he)) he.querySelector(".layer-card-eye").click();
        if (off(img)) img.querySelector(".layer-card-eye").click();
        if (!folded(he)) he.querySelector(".layer-card-collapse").click();
        if (folded(img)) img.querySelector(".layer-card-collapse").click();
    })()`,
};

/** A shot of the whole window with nothing transient on it: no key hint
 * over the image, no toast, and the pointer parked on the empty menu bar so
 * no tooltip opens. */
const QUIET = [
    { eval: `(() => {
        const style = document.createElement("style");
        style.textContent = "#viewer_overlay_hint, .plx-toast { visibility: hidden !important; }";
        document.head.append(style);
    })()` },
    { move: [1100, 20] },
];

/** Orion crop's H&E layer off, so Cell Explorer colours sit on the multiplex
 * image; the cards' folds are left as they are. */
const HE_OFF = { eval: `(() => {
    const he = document.querySelector("#layer_card_list > .layer-card");
    if (he && !he.classList.contains("is-layer-off")) he.querySelector(".layer-card-eye").click();
})()` };

/** The Cell Explorer card open and the image cards folded above it. */
const EXPLORER_OPEN = { eval: `(() => {
    const cards = [...document.querySelectorAll("#layer_card_list > .layer-card")];
    for (const card of cards) if (!card.classList.contains("is-collapsed")) card.querySelector(".layer-card-collapse")?.click();
    const explorer = document.getElementById("cell_explorer_panel_section")?.closest(".layer-card, [class*=card]");
    if (explorer?.classList.contains("is-collapsed")) explorer.querySelector(".layer-card-collapse, [class*=collapse]")?.click();
})()` };

/** Close any toast a first visit raises. */
const DISMISS = { eval: "document.querySelectorAll('.plx-toast-dismiss').forEach((b) => b.click())" };


/** Single-cell analysis: the notebook tools/docs/analysis_setup.py made
 * ({notebook}, and {fresh} for the one nobody has opened yet). */
const NOTEBOOK = "/plugins/scimap/notebook/{notebook}";
const NB_READY = { waitFor: "document.querySelectorAll('.sm-cell .sm-view[data-panel]').length >= 5", limit: 90000 };
/** Helpers on the page: a step by its tool name, a view of it picked, a control by its text. */
const NB_KIT = { eval: `(() => {
    window.__sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    window.__cell = (name) => [...document.querySelectorAll(".sm-cell")]
        .find((e) => e.querySelector("h2, h3, .sm-cell-name")?.textContent.trim() === name);
    window.__text = (text, root = document) => [...root.querySelectorAll("button, [role=button], [role=menuitem], [role=tab], summary, a")]
        .find((e) => e.offsetParent && e.textContent.trim().replace(/\\s+/g, " ").startsWith(text));
    window.__pick = async (name, panel) => {
        const cell = __cell(name);
        cell.scrollIntoView({ block: "start" });
        const view = cell.querySelector(panel ? ".sm-view[data-panel='" + panel + "']" : ".sm-view[data-panel]");
        const r = view.getBoundingClientRect();
        view.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, clientX: r.x + 40, clientY: r.y + 40 }));
        view.click();
        await __sleep(1200);
    };
    window.__colorBy = async (column) => {
        const side = document.querySelector("[aria-label='Plot settings']");
        const button = [...side.querySelectorAll("button")].find((b) => /leiden|celltypes|neighborhoods/.test(b.textContent));
        if (!button || button.textContent.includes(column)) return;
        button.click();
        await __sleep(600);
        [...document.querySelectorAll("[role=option]")].find((o) => o.textContent.trim().startsWith(column))?.click();
        await __sleep(2000);
    };
})()` };
/** A sheet left open by an earlier shot is closed first. */
const NB = [NB_READY, NB_KIT, ...QUIET, { key: "Escape" }, { wait: 400 }];
/** No focus ring or tooltip left on the last control clicked. */
const NB_REST = [{ eval: "document.activeElement?.blur()" }, { move: [1100, 20] }, { wait: 600 }];
/** The UMAP step, coloured by cell type, with How to read this open. */
const NB_UMAP = [...NB,
    { eval: "(async () => { await __pick('UMAP'); await __colorBy('celltypes'); __text('How to read this', document.querySelector(\"[aria-label='Plot settings']\"))?.click(); await __sleep(1500); })()" },
];

export const SHOTS = [
    // -- getting started -------------------------------------------------------------
    { name: "getting-started/home-page", url: "/" },
    {
        name: "getting-started/import-dialog",
        url: "/open_project",
        steps: [
            { eval: "PlexoraImportSample.open({paths: ['{data}/imc-steinbock/ome/ome/Patient1_001.ome.tiff', '{data}/imc-steinbock/masks_deepcell/masks_deepcell/Patient1_001.tiff', '{data}/imc-steinbock/intensities/intensities/Patient1_001.csv']})" },
            { waitFor: "document.querySelector('dialog[open]')?.innerText.includes('TABLE')" },
        ],
        after: 800,
    },
    { name: "getting-started/samples-page", url: "/open_project" },
    {
        name: "getting-started/interface",
        url: "/exemplar-001",
        steps: [EXEMPLAR, view(0.22, 0.38, 0.62, 0.5), cells("outlines"), opacity(0.6), ...QUIET],
        after: 2500,
    },

    // -- features --------------------------------------------------------------------
    {
        name: "features/opening-local-chip",
        url: "/",
        steps: [{ click: "#quick_view_where" }],
        after: 600,
    },
    {
        name: "features/new-dataset",
        url: "/open_project",
        steps: [
            { eval: "PlexoraDatasetBuilder.open({name: 'IMC cohort', root: '{data}/imc-steinbock'})" },
            { waitFor: "document.querySelector('dialog[open]')?.innerText.includes('Matched')", limit: 60000 },
        ],
        after: 800,
    },
    {
        name: "features/viewer-depth-strip",
        url: "/f8iic-smallchunk",
        steps: [DISMISS, { click: "[data-depth-mode=slab]" }, { wait: 4000 }, ...QUIET],
        after: 2500,
        limit: 60000,
    },
    {
        name: "features/viewer-3d",
        url: "/f8iic-smallchunk",
        steps: [DISMISS, { click: "[data-depth-mode=volume]" }, { wait: 4000 }],
        after: 3000,
        limit: 60000,
    },
    {
        name: "features/channels-panel",
        url: "/exemplar-001",
        steps: [EXEMPLAR, view(0.3, 0.45, 0.4, 0.33), { eval: "__plexora.viewerSidebar.toggleSlotExpanded(1)" }],
        after: 2500,
    },
    {
        name: "features/channels-histogram",
        url: "/exemplar-001",
        steps: [EXEMPLAR, view(0.3, 0.45, 0.4, 0.33), { eval: "__plexora.viewerSidebar.selectSlot(2); __plexora.viewerSidebar.openHistogram()" }],
        after: 2500,
    },
    {
        name: "features/layers-panel",
        url: "/Orion%20crop",
        steps: [ORION_LAYERS],
        after: 2500,
    },
    {
        name: "features/cells-row",
        url: "/exemplar-001",
        steps: [EXEMPLAR, view(0.42, 0.55, 0.18, 0.15), cells("outlines"), opacity(1)],
        after: 2500,
    },
    {
        name: "features/cells-filled",
        url: "/exemplar-001",
        steps: [EXEMPLAR, view(0.42, 0.55, 0.18, 0.15), cells("filled"), opacity(0.5)],
        after: 2500,
    },
    {
        name: "features/projects-samples-list",
        url: "/open_project",
        steps: [{ click: "#project-view-list" }],
        after: 600,
    },
    {
        // The capture server's data root is a scratch folder named by
        // --data-dir; a reader's default location is shown in its place, and
        // the "set by the environment" notice that flag raises is hidden.
        name: "features/projects-settings-data-dir",
        url: "/settings",
        steps: [{ eval: `(() => {
            const panel = document.getElementById("settings_panel_data");
            for (const el of panel.querySelectorAll("*")) {
                if (el.children.length) continue;
                if (el.textContent.includes("shots-root") || el.textContent.startsWith("/")) el.textContent = "~/Library/Application Support/plexora";
                el.textContent = el.textContent.replace(/ · chosen by .*$/, "");
            }
            const notice = [...panel.querySelectorAll("*")].find((e) => e.textContent.trim().startsWith("Set by the environment"));
            (notice?.closest("[class*=notice], [class*=callout], [class*=warn], [class*=card]") || notice?.parentElement)?.style.setProperty("display", "none");
        })()` }, ...QUIET],
        limit: 8000,
    },
    {
        name: "features/export-menu",
        url: "/exemplar-001",
        steps: [EXEMPLAR, menu("navbarFileDropdown"), { hover: "#nav_export_menu" }],
        after: 800,
    },
    {
        name: "features/remote-connect",
        url: "/",
        steps: [{ click: "#quick_view_where" }, { wait: 300 }, { eval: "[...document.querySelectorAll('[role=menuitem], button, li')].find((e) => /Add a server/.test(e.textContent) && e.offsetParent)?.click()" },
                ...QUIET],
        after: 1000,
    },

    // -- remote servers ----------------------------------------------------------------
    { name: "remote/presets", url: "/", steps: [...ADD_SERVER, ...QUIET, { eval: "document.activeElement?.blur()" }], after: 600, limit: 6000 },
    {
        name: "remote/slurm-form",
        url: "/",
        steps: [...ADD_SERVER, preset("A Slurm cluster"), { wait: 800 },
                fill({ "Name this connection": "cluster", "Your username": "me", "Address": "login.cluster.example.edu",
                       "How long to keep it": "4:00:00", "CPU cores": "4", "Memory": "16G" }), ...QUIET],
        after: 600,
        limit: 6000,
    },
    {
        name: "remote/files-form",
        url: "/",
        steps: [...ADD_SERVER, preset("Files on an SSH server"), { wait: 800 },
                fill({ "Name this connection": "files", "Your username": "me", "Address": "files.university.example.edu" }), ...QUIET],
        after: 600,
        limit: 6000,
    },
    {
        name: "remote/gcloud-form",
        url: "/",
        steps: [...ADD_SERVER, preset("Google Cloud (GCP)"), { wait: 3000 }, ...QUIET],
        after: 800,
        limit: 8000,
    },
    {
        name: "remote/settings-servers",
        url: "/settings",
        steps: [{ click: "[data-section=remotes]" }, { wait: 800 }, ...QUIET],
        after: 600,
        limit: 6000,
    },

    // -- plugins ---------------------------------------------------------------------
    {
        name: "plugins/tools-menu",
        url: "/exemplar-001",
        steps: [EXEMPLAR, menu("navbarToolsDropdown")],
        after: 800,
    },
    {
        name: "plugins/card-anatomy",
        url: "/exemplar-001?tool=roi",
        steps: [EXEMPLAR, importRois("exemplar-001"), { goto: "/exemplar-001?tool=roi" }, view(0.33, 0.24, 0.33, 0.3), ...QUIET],
        after: 2000,
    },
    {
        name: "plugins/thresholding",
        url: "/exemplar-001?tool=gating",
        steps: [
            EXEMPLAR, view(0.3, 0.45, 0.4, 0.33),
            { click: "#gate_marker_select input, #gate_marker_select button" }, { type: "CD45" }, { key: "Enter" },
            { wait: 1500 }, { click: "#gate_auto_button" },
        ],
        after: 3000,
    },
    {
        name: "plugins/thresholding-classifier",
        url: "/exemplar-001?tool=gating",
        steps: [EXEMPLAR, view(0.3, 0.45, 0.4, 0.33), { click: "#gating_mode_button" }],
        after: 3000,
    },
    {
        name: "plugins/roi",
        url: "/exemplar-001?tool=roi",
        steps: [EXEMPLAR, importRois("exemplar-001"), { goto: "/exemplar-001?tool=roi" }],
        after: 2500,
    },
    {
        name: "plugins/roi-magic-select",
        url: "/exemplar-001?tool=roi",
        steps: [EXEMPLAR, view(0.3, 0.45, 0.4, 0.33), { click: "#roi_tool_magic" }],
        after: 2500,
    },
    { name: "plugins/qc", url: "/exemplar-001?tool=qc", steps: [EXEMPLAR], after: 2500 },
    {
        name: "plugins/qc-registration",
        url: "/exemplar-001?tool=qc",
        steps: [EXEMPLAR, { click: "#qc_reg_fold" }],
        after: 2500,
    },
    {
        name: "plugins/qc-segmentation",
        url: "/exemplar-001?tool=qc",
        steps: [EXEMPLAR, { if: "document.getElementById('qc_seg_fold')?.getAttribute('aria-expanded') !== 'true' || !document.getElementById('qc_seg_body')?.offsetHeight", then: [{ click: "#qc_seg_fold" }] }, { wait: 2500 }, EXPLORER_OPEN, { wait: 800 }, ...QUIET],
        after: 2500,
    },
    {
        name: "plugins/cell-explorer",
        url: "/Orion%20crop?tool=cell_explorer",
        steps: [HE_OFF, { eval: "__plexora.plugins.get('cell_explorer').sidebarController.select('phenotype')" }, { wait: 2500 }, EXPLORER_OPEN, { wait: 800 }, ...QUIET],
        after: 3000,
    },
    {
        name: "plugins/cell-explorer-numeric",
        url: "/Orion%20crop?tool=cell_explorer",
        steps: [HE_OFF, { eval: "__plexora.plugins.get('cell_explorer').sidebarController.select('Area')" }, { wait: 3000 }, EXPLORER_OPEN, { wait: 800 }, ...QUIET],
        after: 3000,
    },
    {
        name: "plugins/figure-dock",
        url: "/exemplar-001?tool=figure_builder",
        steps: [EXEMPLAR, cells("none"), CAPTURES, view(0.3, 0.45, 0.4, 0.33), ...QUIET],
        after: 2000,
    },
    { name: "plugins/figure-canvas", url: "/", steps: [...FIGURE, ...QUIET], after: 1500, limit: 8000 },
    {
        name: "plugins/figure-export",
        url: "/",
        steps: [...FIGURE, { click: "#fb_export_open" }, { wait: 1500 }, ...QUIET],
        after: 1500,
        limit: 8000,
    },

    // -- home page ---------------------------------------------------------------------
    {
        // The frame the home page lays its demo clip into: the stack in 3-D,
        // no tool open. What matters is the canvas box, not the tissue.
        name: "home/video-frame",
        url: "/f8iic-smallchunk",
        steps: [DISMISS, { click: "[data-depth-mode=volume]" }, { wait: 4000 }, ...QUIET],
        after: 3000,
        limit: 60000,
    },
    {
        name: "home/explore-viewer",
        url: "/exemplar-001",
        steps: [EXEMPLAR, cells("none"), view(0.3, 0.45, 0.4, 0.33), ...QUIET],
        after: 2500,
    },
    {
        name: "home/explore-plugins",
        url: "/exemplar-001?tool=roi",
        steps: [EXEMPLAR, cells("none"), importRois("exemplar-001"), { goto: "/exemplar-001?tool=roi" }, ...QUIET],
        after: 2500,
    },
    // Taken by tools/docs/notebook_shot.mjs against a running JupyterLab.
    { name: "notebook/cell", manual: true },
    { name: "home/explore-notebook", manual: true },
    // Windows' own dialogs: SmartScreen and the NSIS installer, captured by
    // hand on Windows 11 at their native size (no 2000x1250 here; the page
    // caps each at its own width). The location shot's path names `you`.
    { name: "getting-started/windows-smartscreen-more-info", manual: true },
    { name: "getting-started/windows-smartscreen-run-anyway", manual: true },
    { name: "getting-started/windows-setup-welcome", manual: true },
    { name: "getting-started/windows-setup-license", manual: true },
    { name: "getting-started/windows-setup-location", manual: true },
    { name: "getting-started/windows-setup-installing", manual: true },
    { name: "getting-started/windows-setup-finish", manual: true },
    // macOS's own windows: the disk image and Gatekeeper, captured by window
    // (screencapture -o -l) on macOS 26 at 2x; the page sizes them in points.
    // The Privacy & Security shot is cropped to the Security section, below
    // the account rows; the dmg window to its two icons.
    { name: "getting-started/macos-dmg-licence", manual: true },
    { name: "getting-started/macos-dmg-window", manual: true },
    { name: "getting-started/macos-not-opened", manual: true },
    { name: "getting-started/macos-privacy-open-anyway", manual: true },
    { name: "getting-started/macos-open-anyway-confirm", manual: true },
    { name: "getting-started/macos-open-anyway-authenticate", manual: true },
    { name: "home/explore-python", url: "/open_project", steps: [...QUIET] },    // Single-cell analysis, on Orion CRC (tools/docs/analysis_setup.py).
    { name: "analysis/notebook", url: NOTEBOOK, steps: NB_UMAP, after: 1500, limit: 8000 },
    { name: "home/analysis", url: NOTEBOOK, steps: NB_UMAP, after: 1500, limit: 8000 },
    {
        name: "analysis/image-overlay", url: NOTEBOOK, after: 2500, limit: 8000,
        steps: [...NB, { eval: "(async () => { await __pick('UMAP'); __text('Image overlay')?.click(); await __sleep(5000); })()" }, ...NB_REST],
    },
    // "View in tissue" leaves the page for the viewer, so the click waits for the eval to return.
    {
        name: "analysis/view-in-tissue", url: NOTEBOOK, after: 2500, limit: 8000,
        steps: [...NB, { eval: "(async () => { await __pick('UMAP'); const b = __text('View in tissue'); setTimeout(() => b?.click(), 300); })()" }, { wait: 22000 }, ...NB_REST],
    },
    {
        name: "home/explore-analysis", url: NOTEBOOK, after: 2500, limit: 8000,
        steps: [...NB, { eval: "(async () => { await __pick('UMAP'); const b = __text('View in tissue'); setTimeout(() => b?.click(), 300); })()" }, { wait: 22000 }, ...NB_REST],
    },
    {
        name: "analysis/builder", url: "/plugins/scimap/notebook/{builder}?open=celltypes", after: 2000, limit: 8000,
        steps: [{ waitFor: "document.querySelector('#ctb-chCust')", limit: 90000 }, ...QUIET, { click: "#ctb-chCust" }, { wait: 5000 }, { key: "Escape" }, ...NB_REST],
    },
    { name: "analysis/rois", url: NOTEBOOK, after: 2500, limit: 8000, steps: [...NB, { eval: "__text('ROIs')?.click()" }, { wait: 5000 }, ...NB_REST] },
    { name: "analysis/subsets", url: NOTEBOOK, after: 2500, limit: 8000, steps: [...NB, { eval: "__text('Subsets')?.click()" }, { wait: 4000 }, ...NB_REST] },
    {
        name: "analysis/export", url: NOTEBOOK, after: 1500, limit: 8000,
        steps: [...NB, { click: "[aria-label^='Notebook:']" }, { wait: 800 }, { eval: "__text('Export…')?.click()" }, { wait: 2000 }, ...NB_REST],
    },
    {
        name: "analysis/history", url: NOTEBOOK, after: 1500, limit: 8000,
        steps: [...NB, { eval: "(async () => { const c = __cell('Neighborhood detection'); c.scrollIntoView({ block: 'start' }); await __sleep(1500); [...c.querySelectorAll('button')].find((b) => /^v\\d/.test(b.textContent.trim()))?.click(); await __sleep(2500); })()" }, ...NB_REST],
    },
    { name: "analysis/guided", url: "/plugins/scimap/notebook/{fresh}", steps: [...QUIET], after: 2500, limit: 8000 },
];
