// SCIMAP notebook: the images of a multi-image dataset, as a narrow column beside an Image overlay (scimapEmbed.js).
//
// It changes the notebook's one current image (ScimapImagePick), so every map follows. Search, sort (the data's
// order, by name, by a number per image: cells, or the view's own metric), a quiet mark on the image shown, the
// number beside each name. It folds to a chip ("‹ name 3/12 ›") and its width is dragged and kept per notebook.
// Only the rows on screen are built, so a study of a thousand images scrolls as one of ten.
//
// `bare: true`: only the search, the order and the list, for a section of the column beside a map
// (scimapSideCol.js), which is then its head, its fold and its width; `onCount(text)` says how many are listed.
//
// ScimapImageNav.create({ notebookId, onPick(value), display(value), bare, onCount(text) })
//   -> { root, set({ images, current, metric: {value: number}, metricLabel, format(number) }), step(d), destroy() }
window.ScimapImageNav = (function () {
    "use strict";

    const ROW = 28;
    const MIN_W = 150;
    const MAX_W = 360;

    function h(tag, attrs, ...children) {
        const [name, ...classes] = tag.split(".");
        const node = document.createElement(name);
        if (classes.length) node.className = classes.join(" ");
        Object.entries(attrs || {}).forEach(([k, v]) => {
            if (v === null || v === undefined || v === false) return;
            if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
            else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
            else if (k === "hidden") node.hidden = Boolean(v);
            else node.setAttribute(k, v === true ? "" : String(v));
        });
        children.flat().forEach((c) => { if (c !== null && c !== undefined && c !== false) node.append(c); });
        return node;
    }

    const fmt = (n) => (n === undefined || n === null || Number.isNaN(n) ? "" : Number(n).toLocaleString("en-US",
        { maximumFractionDigits: Math.abs(n) < 10 ? 2 : 0 }));

    function store(notebookId) {
        const key = "plexora.scimap.imagenav." + (notebookId || "");
        return {
            get() { try { return JSON.parse(window.localStorage.getItem(key) || "{}"); } catch (err) { return {}; } },
            put(v) { try { window.localStorage.setItem(key, JSON.stringify(v)); } catch (err) { /* a preference */ } },
        };
    }

    function create(options) {
        const o = options || {};
        const prefs = store(o.notebookId);
        const kept = prefs.get();
        const state = { images: [], current: null, metric: null, metricLabel: "Cells", query: "", sort: kept.sort || "order",
                        folded: Boolean(kept.folded), width: Math.max(MIN_W, Math.min(MAX_W, kept.width || 200)) };
        let rows = [];
        const say = (v) => (o.display ? o.display(v) : String(v));

        const search = h("input.sm-nav-search", { type: "search", placeholder: "Search images", "aria-label": "Search images",
                                                  spellcheck: "false", autocomplete: "off" });
        const sorts = h("div.sm-nav-sorts", { role: "radiogroup", "aria-label": "Order the images" });
        const count = h("span.sm-nav-count");
        const fold = h("button.sm-nav-fold", { type: "button", "aria-label": "Fold the image list", "data-tip": "Fold" }, "‹");
        const list = h("div.sm-nav-list", { role: "listbox", "aria-label": "Images", tabindex: "0" });
        const spacer = h("div.sm-nav-spacer");
        list.append(spacer);
        const grip = h("div.sm-nav-grip", { role: "separator", "aria-orientation": "vertical", "aria-label": "Resize the image list" });
        const prev = h("button.sm-nav-step", { type: "button", "aria-label": "Previous image" }, "‹");
        const next = h("button.sm-nav-step", { type: "button", "aria-label": "Next image" }, "›");
        const chipName = h("button.sm-nav-chipname", { type: "button", "data-tip": "Show the image list" });
        const chip = h("div.sm-nav-chip.sm-glass", { hidden: true }, prev, chipName, next);
        const panel = h("div.sm-nav-panel", null,
            h("div.sm-nav-head", null, h("strong", null, "Images"), count, fold), search, sorts, list, grip);
        const root = o.bare ? h("div.sm-nav-bare", { role: "navigation", "aria-label": "Images" }, search, sorts, list)
            : h("div.sm-nav", { role: "navigation", "aria-label": "Images" }, panel);

        function order() {
            const q = state.query.trim().toLowerCase();
            let out = state.images.map((v, i) => ({ v, i, name: say(v), m: state.metric ? state.metric[v] : undefined }));
            if (q) out = out.filter((r) => r.name.toLowerCase().includes(q) || String(r.v).toLowerCase().includes(q));
            if (state.sort === "name") out.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
            else if (state.sort === "metric") out.sort((a, b) => (b.m ?? -Infinity) - (a.m ?? -Infinity) || a.i - b.i);
            return out;
        }

        function paintSorts() {
            sorts.textContent = "";
            [["order", "Order"], ["name", "A–Z"], ["metric", state.metricLabel]].forEach(([v, label]) => {
                if (v === "metric" && !state.metric) return;
                sorts.append(h("button.sm-nav-sort" + (state.sort === v ? ".is-on" : ""), { type: "button", role: "radio",
                    "aria-checked": String(state.sort === v),
                    onclick: () => { state.sort = v; save(); paintSorts(); paintList(true); } }, label));
            });
        }

        /** Only the rows in view, over a spacer as tall as every row. */
        function paintRows() {
            const top = list.scrollTop, height = list.clientHeight || 400;
            const first = Math.max(0, Math.floor(top / ROW) - 4);
            const last = Math.min(rows.length, Math.ceil((top + height) / ROW) + 4);
            spacer.style.height = rows.length * ROW + "px";
            spacer.textContent = "";
            for (let k = first; k < last; k += 1) {
                const r = rows[k];
                const on = String(r.v) === String(state.current);
                spacer.append(h("div.sm-nav-row" + (on ? ".is-current" : ""), { role: "option", "aria-selected": String(on),
                    style: { top: k * ROW + "px" }, title: r.name, onclick: () => pick(r.v) },
                h("span.sm-nav-name", null, r.name), h("span.sm-nav-metric", null, r.m === undefined ? "" : state.format ? state.format(r.m) : fmt(r.m))));
            }
        }

        function paintList(scrollToCurrent) {
            rows = order();
            count.textContent = state.query ? rows.length + " of " + state.images.length : String(state.images.length);
            if (o.onCount) o.onCount(count.textContent);
            if (scrollToCurrent) {
                const k = rows.findIndex((r) => String(r.v) === String(state.current));
                const height = list.clientHeight || 400;
                if (k >= 0 && (k * ROW < list.scrollTop || (k + 1) * ROW > list.scrollTop + height)) {
                    list.scrollTop = Math.max(0, k * ROW - height / 2);
                }
            }
            paintRows();
            const at = state.images.findIndex((v) => String(v) === String(state.current));
            chipName.textContent = (state.current !== null ? say(state.current) : "") + "  " + (at + 1) + "/" + state.images.length;
        }

        function paintFold() {
            if (o.bare) return;
            panel.hidden = state.folded;
            chip.hidden = !state.folded;
            root.classList.toggle("is-folded", state.folded);
            root.style.width = state.folded ? "" : state.width + "px";
        }

        function save() { prefs.put({ sort: state.sort, folded: state.folded, width: state.width }); }

        function pick(value) {
            if (String(value) === String(state.current)) return;
            state.current = value;
            paintList(false);
            if (o.onPick) o.onPick(value);
        }

        function step(d) {
            if (!rows.length) return;
            const k = rows.findIndex((r) => String(r.v) === String(state.current));
            pick(rows[(k + d + rows.length) % rows.length].v);
        }

        search.addEventListener("input", () => { state.query = search.value; list.scrollTop = 0; paintList(false); });
        search.addEventListener("keydown", (e) => {
            e.stopPropagation();
            if (e.key === "Enter" && rows.length) pick(rows[0].v);
        });
        list.addEventListener("scroll", paintRows, { passive: true });
        // The rows drawn are the ones on screen when painted: a list that grows afterwards (its section opening,
        // the column resized) draws again, or rows above an old scroll position are left blank.
        const sized = typeof ResizeObserver === "function" ? new ResizeObserver(() => paintRows()) : null;
        if (sized) sized.observe(list);
        list.addEventListener("keydown", (e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); e.stopPropagation(); step(e.key === "ArrowDown" ? 1 : -1); }
        });
        fold.addEventListener("click", () => { state.folded = true; save(); paintFold(); });
        chipName.addEventListener("click", () => { state.folded = false; save(); paintFold(); paintList(true); });
        prev.addEventListener("click", () => step(-1));
        next.addEventListener("click", () => step(1));
        grip.addEventListener("pointerdown", (e) => {
            e.preventDefault();
            const x0 = e.clientX, w0 = state.width;
            grip.setPointerCapture(e.pointerId);
            const move = (ev) => {
                state.width = Math.max(MIN_W, Math.min(MAX_W, w0 + ev.clientX - x0));
                root.style.width = state.width + "px";
            };
            const up = () => { grip.removeEventListener("pointermove", move); save(); window.dispatchEvent(new Event("resize")); };
            grip.addEventListener("pointermove", move);
            grip.addEventListener("pointerup", up, { once: true });
        });

        // A press on the chip is not a pan or a lasso of the map under it.
        ["pointerdown", "wheel", "dblclick"].forEach((type) => chip.addEventListener(type, (e) => e.stopPropagation()));
        paintFold();
        return {
            root,
            chip,
            set(next) {
                const n = next || {};
                state.images = (n.images || []).slice();
                state.current = n.current === undefined ? state.current : n.current;
                state.metric = n.metric || null;
                state.metricLabel = n.metricLabel || "Cells";
                state.format = n.format || null;
                if (state.sort === "metric" && !state.metric) state.sort = "order";
                paintSorts();
                paintList(true);
            },
            step,
            destroy() { if (sized) sized.disconnect(); root.remove(); chip.remove(); },
        };
    }

    return { create, ROW };
})();
