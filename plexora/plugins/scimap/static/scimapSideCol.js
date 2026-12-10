// SCIMAP notebook: the column beside a map, outside the plot (scimapEmbed.js): what the map is read by and picked
// from, as sections that fold. The legend (the clusters, the groups, a number's scale) and, for a dataset of many
// images, the images.
//
// One section is open at a time, or none. The folded ones stay on top, one header each; the open one sits under
// them and takes the rest of the column. A change moves the headers to their new places and opens or folds the
// bodies, animated (none with prefers-reduced-motion). The open section and the column's width are kept per
// notebook.
//
// ScimapSideCol.create({ key, sections: [{ id, title, body }], open, onResize })
//   -> { root, section(id) -> { setTitle, setCount, setActions(nodes), setHidden(bool), body }, open(id), destroy() }
window.ScimapSideCol = (function () {
    "use strict";

    const MIN_W = 170;
    const MAX_W = 380;
    const MOVE_MS = 240;

    function h(tag, attrs, ...children) {
        const [name, ...classes] = tag.split(".");
        const node = document.createElement(name);
        if (classes.length) node.className = classes.join(" ");
        Object.entries(attrs || {}).forEach(([k, v]) => {
            if (v === null || v === undefined || v === false) return;
            if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
            else if (k === "hidden") node.hidden = Boolean(v);
            else node.setAttribute(k, v === true ? "" : String(v));
        });
        children.flat().forEach((c) => { if (c !== null && c !== undefined && c !== false) node.append(c); });
        return node;
    }

    const CHEVRON = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" '
        + 'stroke-linecap="round" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>';

    function store(key) {
        const name = "plexora.scimap.sidecol." + (key || "");
        return {
            get() { try { return JSON.parse(window.localStorage.getItem(name) || "{}"); } catch (err) { return {}; } },
            put(v) { try { window.localStorage.setItem(name, JSON.stringify(v)); } catch (err) { /* a preference */ } },
        };
    }

    const still = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let made = 0;

    function create(options) {
        const o = options || {};
        const prefs = store(o.key);
        const kept = prefs.get();
        const state = { open: kept.open !== undefined ? kept.open : (o.open || null),
                        width: Math.max(MIN_W, Math.min(MAX_W, kept.width || 220)) };
        const id = "sm-side-" + (made += 1);
        const sections = new Map();
        const grip = h("div.sm-side-grip", { role: "separator", "aria-orientation": "vertical", "aria-label": "Resize the column" });
        const root = h("aside.sm-side", { "aria-label": "Legend and images" }, grip);
        root.style.width = state.width + "px";

        function save() { prefs.put({ open: state.open, width: state.width }); }

        /** Each section where it now is: folded on top in their own order, the open one under them. */
        function place() {
            let k = 0;
            sections.forEach((s) => {
                const on = state.open === s.id && !s.node.hidden;
                s.node.classList.toggle("is-open", on);
                s.head.setAttribute("aria-expanded", String(on));
                s.inner.inert = !on;
                s.node.style.order = on ? 1000 : k;
                k += 1;
            });
            const any = [...sections.values()].some((s) => !s.node.hidden);
            root.hidden = !any;
        }

        /** FLIP: where each header was, where it is now, and the move between them. */
        function moveTo(next) {
            const before = new Map();
            const animate = !still() && root.isConnected;
            if (animate) sections.forEach((s) => { if (!s.node.hidden) before.set(s.id, s.node.getBoundingClientRect().top); });
            state.open = next;
            save();
            place();
            if (!animate) return;
            sections.forEach((s) => {
                if (!before.has(s.id)) return;
                const dy = before.get(s.id) - s.node.getBoundingClientRect().top;
                if (Math.abs(dy) < 0.5) return;
                s.node.style.transition = "none";
                s.node.style.transform = "translateY(" + dy + "px)";
                // The start position is laid out before the move begins.
                void s.node.offsetHeight;
                s.node.style.transition = "transform " + MOVE_MS + "ms cubic-bezier(.2,.7,.2,1)";
                s.node.style.transform = "";
            });
        }

        (o.sections || []).forEach((spec) => {
            const title = h("span.sm-side-title", null, spec.title || "");
            const count = h("span.sm-side-count");
            const actions = h("span.sm-side-actions");
            const chevron = h("span.sm-side-chev");
            chevron.innerHTML = CHEVRON;
            const inner = h("div.sm-side-inner", { id: id + "-" + spec.id }, spec.body || null);
            const head = h("button.sm-side-head", { type: "button", "aria-controls": id + "-" + spec.id, "aria-expanded": "false",
                // A click does not leave the header focused (some browsers ring a clicked button); the keyboard still does.
                onmousedown: (e) => e.preventDefault(),
                onclick: () => moveTo(state.open === spec.id ? null : spec.id) }, chevron, title, count);
            const node = h("section.sm-side-sec", { "data-id": spec.id },
                h("div.sm-side-bar", null, head, actions), h("div.sm-side-body", null, inner));
            node.addEventListener("transitionend", (e) => { if (e.target === node) node.style.transition = ""; });
            root.append(node);
            sections.set(spec.id, { id: spec.id, node, head, title, count, actions, inner });
        });
        if (state.open && !sections.has(state.open)) state.open = o.open || null;
        place();

        grip.addEventListener("pointerdown", (e) => {
            e.preventDefault();
            const x0 = e.clientX, w0 = state.width;
            // The column is right of the plot: dragging its left edge left widens it.
            grip.setPointerCapture(e.pointerId);
            const move = (ev) => {
                state.width = Math.max(MIN_W, Math.min(MAX_W, w0 - (ev.clientX - x0)));
                root.style.width = state.width + "px";
            };
            const up = () => {
                grip.removeEventListener("pointermove", move);
                save();
                if (o.onResize) o.onResize();
            };
            grip.addEventListener("pointermove", move);
            grip.addEventListener("pointerup", up, { once: true });
        });

        return {
            root,
            section(sid) {
                const s = sections.get(sid);
                if (!s) return null;
                return {
                    body: s.inner,
                    setTitle(text) { s.title.textContent = text || ""; s.head.title = text || ""; },
                    setCount(text) { s.count.textContent = text === undefined || text === null ? "" : String(text); },
                    setActions(nodes) { s.actions.textContent = ""; (nodes || []).filter(Boolean).forEach((n) => s.actions.append(n)); },
                    setHidden(hidden) {
                        if (s.node.hidden === Boolean(hidden)) return;
                        s.node.hidden = Boolean(hidden);
                        place();
                    },
                    get open() { return state.open === sid; },
                };
            },
            open(sid) { if (state.open !== sid) moveTo(sid); },
            destroy() { root.remove(); },
        };
    }

    return { create, MOVE_MS };
})();
