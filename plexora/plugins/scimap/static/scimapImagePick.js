// The notebook's one current image, and the compact picker that changes it.
//
// Every plot that draws the tissue (a cluster's map, the quality flags, a
// distance map, neighborhoods, a UMAP's tissue view, the preview beside Name
// groups) shows the same image, and the picker at the top-left of any of them
// changes it for all of them at once. The image starts as the one last open
// in the image viewer, when it belongs to this data, else the first with a
// tissue image, else the first one; the choice is kept per notebook in this
// browser.
//
// Values are the table's own image values (`working.images`, read from the
// record's image column, which may be `section_id`); what the picker shows is
// the registry's display name -- a project's name when the project holds one
// value (server/images.py). A page holding the registry's own map can hand it
// over (`adopt`), and it then wins over the rule worked out here.
window.ScimapImagePick = (function () {
    "use strict";
    const { h, icon } = window.ScimapDom;
    const VIEWER_KEY = "plexora.scimap.viewerProject";

    let ws = null;
    let current = null;
    let served = null; // {value: display} from Edit data settings
    const listeners = new Set();

    function storeKey() {
        return "plexora.scimap.image." + (ws && ws.notebookId ? ws.notebookId : "");
    }

    function read(key) {
        try { return window.localStorage.getItem(key); } catch (err) { return null; }
    }

    function write(key, value) {
        try {
            if (value === null || value === undefined) window.localStorage.removeItem(key);
            else window.localStorage.setItem(key, value);
        } catch (err) { /* a preference */ }
    }

    function images() {
        const w = (ws && ws.view && ws.view.working) || {};
        return (w.images || []).map(String);
    }

    function projects() {
        const c = ws && ws.view && ws.view.notebook && ws.view.notebook.context;
        return (c && c.projects ? c.projects : []).map(String);
    }

    /** The project a value belongs to, by the registry's rules (no links known here). */
    function projectOf(value) {
        const list = projects();
        if (list.includes(value)) return value;
        return list.length === 1 ? list[0] : null;
    }

    /** What a value is called on the page. */
    function display(value) {
        const v = String(value);
        if (served && served[v]) return served[v];
        const project = projectOf(v);
        if (project && project !== v && images().filter((x) => projectOf(x) === project).length === 1) return project;
        return v;
    }

    /** The registry's own names, from Edit data settings' answer. */
    function adopt(map) {
        if (!map || !Array.isArray(map.entries)) return;
        served = {};
        map.entries.forEach((e) => { served[String(e.value)] = e.display || String(e.value); });
    }

    function fromViewer(list) {
        const project = read(VIEWER_KEY);
        if (!project) return null;
        if (list.includes(project)) return project;
        const mine = list.filter((v) => projectOf(v) === project);
        return mine.length === 1 ? mine[0] : null;
    }

    /** The first image with a picture under its cells, when some samples are a cell table alone. */
    function pictured(list) {
        const missing = ((ws && ws.view && ws.view.images_missing) || []).map(String);
        return missing.length ? list.find((v) => { const p = projectOf(v); return p && !missing.includes(p); }) : null;
    }

    /** Called with every view: keeps the current image one of the data's. */
    function bind(workspace) {
        if (ws !== workspace) {
            ws = workspace;
            current = null;
            served = null;
        }
        const list = images();
        if (current && list.includes(current)) return;
        const kept = read(storeKey());
        current = kept && list.includes(kept) ? kept : (fromViewer(list) || pictured(list) || list[0] || null);
    }

    function get() {
        return current;
    }

    function set(value) {
        const v = value === null || value === undefined ? null : String(value);
        if (v === current || (v !== null && !images().includes(v))) return;
        current = v;
        write(storeKey(), v);
        listeners.forEach((fn) => { try { fn(v); } catch (err) { /* a listener's own problem */ } });
    }

    function watch(fn) {
        listeners.add(fn);
        return () => listeners.delete(fn);
    }

    /**
     * The compact picker: "[image icon] name ▾", a searchable list when there
     * are many. Nothing when the data has one image (there is nothing to pick).
     * `choices` narrows it to the values a view can show.
     */
    function control(options) {
        const o = options || {};
        const list = (o.choices || images()).map(String);
        if (list.length < 2) return null;
        // `value`/`onChange`: a view with an image of its own (the ROIs sheet) uses the same control.
        const pickedNow = o.value !== undefined ? String(o.value) : current;
        const value = list.includes(pickedNow) ? pickedNow : list[0];
        const choose = typeof o.onChange === "function" ? o.onChange : set;
        const label = o.label || display;
        const at = list.indexOf(value);
        const step = (d) => choose(list[(at + d + list.length) % list.length]);
        const name = h("span.sm-ipick-name", null, label(value));
        const node = h("button.sm-ipick", { type: "button", "aria-haspopup": "dialog", "aria-expanded": "false",
            "aria-label": "Image: " + label(value) + ". Choose another image",
            "data-tooltip": o.tooltip || "The image every tissue plot shows",
            onclick: (e) => {
                e.stopPropagation();
                window.ScimapUi.pickList(e.currentTarget, {
                    title: "Image", noun: "images", value,
                    // Several images: always a search box (owner, 2026-12-05).
                    search: list.length > 1,
                    items: list.map((v) => ({ value: v, label: label(v), hint: o.hint ? o.hint(v) : "" })),
                    onChange: (v) => choose(v),
                });
            } },
        icon("image", "xs"), name, h("span.sm-ipick-of", null, (at + 1) + " / " + list.length),
        h("span.sm-ipick-chev", { "aria-hidden": "true" }, icon("chevD", "xs")));
        // The ROIs sheet's stepper, everywhere (owner, 2026-12-05): previous, the list, next.
        const arrow = (d, glyph, words) => h("button.sm-ipick-arrow", { type: "button", "aria-label": words,
            "data-tooltip": words, onclick: (e) => { e.stopPropagation(); step(d); } }, icon(glyph, "xs"));
        const wrap = h("span.sm-ipick-step", { role: "group", "aria-label": "Image" },
            arrow(-1, "chevL", "Previous image"), node, arrow(1, "chevR", "Next image"));
        wrap.addEventListener("pointerdown", (e) => e.stopPropagation());
        return wrap;
    }

    /** Remember the project the viewer shows (scimapViewerReturn.js calls this there). */
    function noteViewer(project) {
        if (project) write(VIEWER_KEY, String(project));
    }

    return { bind, get, set, watch, control, display, adopt, projectOf, noteViewer, images };
})();
