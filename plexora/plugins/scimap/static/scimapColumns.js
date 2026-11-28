// The column board of Prepare's Columns step: a flat table's columns sorted
// into the roles Scimap Pro reads (cell ID, position, image, cell type), the
// markers and the rest (metadata).
//
// Columns are chips. A click selects one, Shift extends the selection over a
// range, Cmd/Ctrl toggles one; dragging a selected chip carries the whole
// selection. The drag is the pointer-event drag core uses in the desktop app
// (services/pointerDrag.js), which works the same in a browser. Every drag has
// a keyboard and click path too: the selection bar moves the selection, a
// double-click moves one chip, a role slot opens a searchable list.
//
// The board edits a draft and says so through `onChange`; saving it to the
// project is the setup's job (scimapSetup.js), never the board's.
window.ScimapColumns = (function () {
    "use strict";
    const { h, icon } = window.ScimapDom;

    const ROLES = [
        { key: "cell_id", label: "Cell ID", icon: "key2", required: true,
          help: "The column that names each cell, such as CellID or Object. Each value appears once per image; it is how a cell in the analysis is found again on the image." },
        { key: "x", label: "X position", icon: "crosshair", required: true,
          help: "The cell's horizontal centre, in pixels of the image, such as X_centroid. Every spatial step and the overlay on the image use it." },
        { key: "y", label: "Y position", icon: "crosshair", required: true,
          help: "The cell's vertical centre, in pixels of the image, such as Y_centroid." },
        { key: "image_id", label: "Image", icon: "image", empty: "One image",
          help: "Which image (sample, ROI or core) each row comes from, when one table holds several, such as imageid. Leave it as One image when the whole table is one image." },
        { key: "celltype", label: "Cell type", icon: "tag", empty: "None", optional: true,
          help: "Cell labels you already have, from another tool or a past analysis. Optional: the notebook can also name cell types from gates or clusters." },
    ];
    const WORDS = { markers: "Markers", metadata: "Metadata" };
    const BOX_HELP = {
        markers: "The expression measurements: one column per stain (or gene), such as CD3 or PanCK. Clustering, gating and every expression plot read these.",
        metadata: "Everything else about a cell: its area, shape, the ID and position columns, and any labels. Kept with each cell, never analyzed as expression.",
    };

    function helpDot(label, text) {
        return h("span.sm-colboard-help", { tabindex: "0", role: "img", "aria-label": label + ": " + text, "data-tooltip": text }, "?");
    }

    /**
     * @param container - emptied and filled with the board.
     * @param o - {columns, markers, metadata, roles, singleImage, suggested,
     *   name, onChange(value)}. `columns` is the table's header in its own
     *   order; `markers` and `metadata` split it; `roles` name metadata
     *   columns; `suggested` lists the role keys (and "markers") that were
     *   guessed and not confirmed.
     * @returns {value(), destroy(), focus()}
     */
    function mount(container, o) {
        const order = new Map((o.columns || []).concat(o.markers || [], o.metadata || []).map((c, i) => [c, i]));
        const byOrder = (a, b) => (order.get(a) ?? 1e9) - (order.get(b) ?? 1e9);
        const state = {
            markers: (o.markers || []).slice(),
            metadata: (o.metadata || []).slice(),
            roles: Object.assign({ cell_id: null, x: null, y: null, image_id: null, celltype: null }, o.roles || {}),
            single: Boolean(o.singleImage),
            suggested: new Set(o.suggested || []),
        };
        // A column the record lists in neither group (a header read since)
        // is metadata until someone says otherwise.
        (o.columns || []).forEach((c) => {
            if (!state.markers.includes(c) && !state.metadata.includes(c)) state.metadata.push(c);
        });
        const sel = { box: null, names: new Set(), anchor: null };
        let query = "";

        const root = h("div.sm-colboard", { "data-guide": "setup.columns" });
        const slots = h("div.sm-colboard-roles", { role: "group", "aria-label": "Roles" });
        const search = h("input", { type: "search", placeholder: "Filter columns", "aria-label": "Filter columns",
            spellcheck: "false", autocomplete: "off" });
        const bar = h("div.sm-colboard-bar", { role: "status", "aria-live": "polite" });
        const boxes = {};
        const lists = {};
        ["markers", "metadata"].forEach((key) => {
            lists[key] = h("div.sm-colboard-chips", { role: "listbox", "aria-multiselectable": "true",
                "aria-label": WORDS[key], tabindex: "0" });
            boxes[key] = h("section.sm-colboard-box.is-" + key, { "data-drop": key }, lists[key]);
        });
        root.append(
            h("div.sm-colboard-section", null,
                h("strong", null, "1. Name the columns Scimap Pro needs"),
                h("span", null, "Drop a column on each role, or click a role to choose one. Hover ", h("span.sm-colboard-help.is-inline", null, "?"), " for what a role means.")),
            slots,
            h("div.sm-colboard-section", null,
                h("strong", null, "2. Separate the markers from the metadata"),
                h("span", null, "Markers are the expression columns that are analyzed; metadata is everything else. Numeric columns start as markers, so move area, shape and other measurements to Metadata.")),
            h("div.sm-colboard-tools", null,
                h("label.sm-colboard-search", null, icon("search", "xs"), search),
                bar),
            h("div.sm-colboard-boxes", null, boxes.markers, boxes.metadata));
        container.innerHTML = "";
        container.append(root);

        const roleOf = (column) => ROLES.find((r) => state.roles[r.key] === column);
        const shown = (key) => (key === "metadata"
            ? state.metadata.filter((c) => !roleOf(c)) : state.markers)
            .filter((c) => !query || c.toLowerCase().includes(query));

        // -- painting ----------------------------------------------------------

        function paint() {
            paintSlots();
            paintBox("markers");
            paintBox("metadata");
            paintBar();
        }

        function paintSlots() {
            slots.innerHTML = "";
            ROLES.forEach((r) => {
                const column = state.roles[r.key];
                const missing = r.required && !column;
                const suggested = column && state.suggested.has(r.key);
                const body = column
                    ? h("span.sm-chip-col.is-role", { "data-col": column, "data-from": "role:" + r.key, title: column }, column)
                    : h("span.sm-colboard-slot-empty", null, r.empty || "Drop a column");
                const choose = h("button.sm-colboard-slot-body", { type: "button",
                    "aria-label": r.label + ": " + (column || r.empty || "not set") + ". Choose a column",
                    onclick: (e) => pick(e.currentTarget, r) }, body);
                const slot = h("div.sm-colboard-slot" + (missing ? ".is-missing" : "") + (column ? ".is-set" : ""), {
                    "data-drop": "role:" + r.key, "data-role": r.key, role: "group", "aria-label": r.label,
                },
                h("span.sm-colboard-slot-head", null, icon(r.icon, "xs"), h("span", null, r.label),
                    helpDot(r.label, r.help),
                    r.required ? null : h("span.sm-colboard-opt", null, "optional"),
                    suggested ? h("span.sm-colboard-sugg", { "data-tooltip": "Read from the column names; saved when you continue" }, "Suggested") : null),
                choose);
                slots.append(slot);
            });
        }

        function paintBox(key) {
            const list = lists[key];
            const items = shown(key);
            const total = key === "metadata" ? state.metadata.filter((c) => !roleOf(c)).length : state.markers.length;
            const box = boxes[key];
            const head = box.querySelector(".sm-colboard-head") || h("div.sm-colboard-head");
            head.innerHTML = "";
            const allPicked = items.length > 0 && sel.box === key && items.every((c) => sel.names.has(c));
            head.append(...[
                h("span.sm-colboard-title", null, WORDS[key]),
                helpDot(WORDS[key], BOX_HELP[key]),
                h("span.sm-colboard-count", null, query ? items.length + " of " + total : String(total)),
                key === "markers" && state.suggested.has("markers")
                    ? h("span.sm-colboard-sugg", { "data-tooltip": "Numeric columns, read from the table; saved when you continue" }, "Suggested") : null,
                h("span.sm-spacer"),
                items.length ? h("button.sm-btn-link", { type: "button", onclick: () => {
                    if (allPicked) clear();
                    else { sel.box = key; sel.names = new Set(items); sel.anchor = items[0]; paint(); }
                } }, allPicked ? "Clear" : "Select all") : null].filter(Boolean));
            if (!head.isConnected) box.prepend(head);
            list.innerHTML = "";
            items.forEach((c) => {
                const on = sel.box === key && sel.names.has(c);
                list.append(h("span.sm-chip-col" + (on ? ".is-selected" : ""), {
                    role: "option", "aria-selected": String(on), "data-col": c, "data-from": key, title: c,
                }, c));
            });
            if (!items.length) {
                list.append(h("span.sm-colboard-empty", null, query ? "No column matches."
                    : key === "markers" ? "No markers. Drag the expression columns here." : "Nothing else."));
            }
        }

        function paintBar() {
            bar.innerHTML = "";
            const count = sel.names.size;
            if (!count) {
                bar.append(h("span.sm-colboard-hint", null, "Click to select · Shift for a range · drag to move"));
                return;
            }
            const other = sel.box === "markers" ? "metadata" : "markers";
            bar.append(h("span.sm-colboard-n", null, count + " selected"),
                h("button.sm-btn.sm-btn-sm", { type: "button", onclick: () => move(Array.from(sel.names), other) },
                    icon(other === "markers" ? "up" : "down", "xs"), h("span", null, "Move to " + WORDS[other])),
                h("button.sm-btn-link", { type: "button", onclick: clear }, "Clear"));
        }

        // -- edits ----------------------------------------------------------------

        function changed() {
            if (o.onChange) o.onChange(value());
        }

        function clear() {
            sel.names = new Set();
            sel.box = null;
            sel.anchor = null;
            paint();
        }

        /** Move columns into "markers", "metadata" or "role:<key>". */
        function move(names, where) {
            names = names.filter(Boolean);
            if (!names.length) return;
            if (where.startsWith("role:")) {
                const key = where.slice(5);
                const column = names[0];
                ROLES.forEach((r) => { if (state.roles[r.key] === column) state.roles[r.key] = null; });
                state.roles[key] = column;
                state.suggested.delete(key);
                if (key === "image_id") state.single = false;
                if (state.markers.includes(column)) {
                    state.markers = state.markers.filter((c) => c !== column);
                    state.metadata.push(column);
                    state.metadata.sort(byOrder);
                }
            } else {
                names.forEach((column) => {
                    // A column leaving its role clears the role it filled.
                    ROLES.forEach((r) => {
                        if (state.roles[r.key] === column) {
                            state.roles[r.key] = null;
                            state.suggested.delete(r.key);
                            if (r.key === "image_id") state.single = true;
                        }
                    });
                    state.markers = state.markers.filter((c) => c !== column);
                    state.metadata = state.metadata.filter((c) => c !== column);
                    (where === "markers" ? state.markers : state.metadata).push(column);
                });
                state.markers.sort(byOrder);
                state.metadata.sort(byOrder);
                state.suggested.delete("markers");
            }
            sel.names = new Set();
            sel.box = null;
            sel.anchor = null;
            paint();
            flash(names);
            changed();
        }

        function unset(key) {
            if (key === "image_id") state.single = true;
            state.roles[key] = null;
            state.suggested.delete(key);
            paint();
            changed();
        }

        function flash(names) {
            requestAnimationFrame(() => names.forEach((c) => {
                const node = root.querySelector('.sm-chip-col[data-col="' + cssEscape(c) + '"]');
                if (node) {
                    node.classList.add("is-landed");
                    setTimeout(() => node.classList.remove("is-landed"), 600);
                }
            }));
        }

        function pick(anchor, r) {
            const ui = window.ScimapUi;
            const candidates = (o.columns && o.columns.length ? o.columns : state.metadata.concat(state.markers)).slice();
            const items = [];
            if (!r.required) items.push({ value: "", label: r.empty || "None" });
            candidates.forEach((c) => items.push({ value: c, label: c }));
            if (!ui || typeof ui.pickList !== "function") return;
            ui.pickList(anchor, {
                title: r.label, noun: "columns", items, value: state.roles[r.key] || "",
                onChange: (v) => {
                    if (v) move([v], "role:" + r.key);
                    else unset(r.key);
                },
            });
        }

        // -- selection ------------------------------------------------------------

        function onClick(e) {
            const chip = e.target.closest(".sm-chip-col");
            if (!chip || !root.contains(chip)) return;
            const from = chip.dataset.from;
            if (!from || from.startsWith("role:")) return;
            e.preventDefault();
            const c = chip.dataset.col;
            if (sel.box !== from) { sel.box = from; sel.names = new Set(); sel.anchor = null; }
            if (e.shiftKey && sel.anchor) {
                const items = shown(from);
                const a = items.indexOf(sel.anchor);
                const b = items.indexOf(c);
                if (a >= 0 && b >= 0) {
                    const [lo, hi] = a < b ? [a, b] : [b, a];
                    if (!(e.metaKey || e.ctrlKey)) sel.names = new Set();
                    items.slice(lo, hi + 1).forEach((x) => sel.names.add(x));
                }
            } else if (e.metaKey || e.ctrlKey) {
                if (sel.names.has(c)) sel.names.delete(c); else sel.names.add(c);
                sel.anchor = c;
            } else if (sel.names.size === 1 && sel.names.has(c)) {
                sel.names = new Set();
                sel.anchor = null;
            } else {
                sel.names = new Set([c]);
                sel.anchor = c;
            }
            if (!sel.names.size) sel.box = null;
            paint();
        }

        function onDouble(e) {
            const chip = e.target.closest(".sm-chip-col");
            if (!chip || !root.contains(chip)) return;
            const from = chip.dataset.from;
            if (from === "markers") move([chip.dataset.col], "metadata");
            else if (from === "metadata") move([chip.dataset.col], "markers");
            else if (from && from.startsWith("role:")) move([chip.dataset.col], "metadata");
        }

        function onKey(e) {
            if (e.key === "Escape" && sel.names.size) { e.stopPropagation(); clear(); return; }
            if ((e.key === "a" || e.key === "A") && (e.metaKey || e.ctrlKey)) {
                const list = e.target.closest(".sm-colboard-chips");
                if (!list) return;
                e.preventDefault();
                const key = list.closest("[data-drop]").dataset.drop;
                sel.box = key;
                sel.names = new Set(shown(key));
                paint();
            }
        }

        root.addEventListener("click", onClick);
        root.addEventListener("dblclick", onDouble);
        root.addEventListener("keydown", onKey);
        search.addEventListener("input", () => { query = search.value.trim().toLowerCase(); paint(); });

        // -- drag ---------------------------------------------------------------------

        const drag = window.PlexoraPointerDrag && typeof window.PlexoraPointerDrag.attach === "function"
            ? window.PlexoraPointerDrag.attach(root, {
                source: ".sm-chip-col",
                payload: (el) => {
                    const from = el.dataset.from;
                    const c = el.dataset.col;
                    if (!c) return null;
                    const names = from === sel.box && sel.names.has(c)
                        ? shown(from).filter((x) => sel.names.has(x)) : [c];
                    root.classList.add("is-dragging");
                    return { names, from };
                },
                label: (data) => (data.names.length === 1 ? data.names[0] : data.names.length + " columns"),
                targetAt: (el, data) => {
                    const target = el.closest && el.closest("[data-drop]");
                    if (!target || !root.contains(target)) return null;
                    const where = target.dataset.drop;
                    if (where === data.from) return null;
                    if (where.startsWith("role:") && data.names.length !== 1) return null;
                    return target;
                },
                onOver: (target, over) => target.classList.toggle("is-over", over),
                onDrop: (target, data) => move(data.names, target.dataset.drop),
            })
            : () => {};
        const endDrag = () => root.classList.remove("is-dragging");
        window.addEventListener("pointerup", endDrag, true);
        window.addEventListener("pointercancel", endDrag, true);

        paint();

        function value() {
            const roles = Object.assign({}, state.roles);
            return {
                markers: state.markers.slice(),
                metadata: state.metadata.slice(),
                roles,
                single_image: state.single && !roles.image_id,
                missing: ROLES.filter((r) => r.required && !roles[r.key]).map((r) => r.key),
            };
        }

        return {
            value,
            focus: () => search.focus(),
            destroy: () => {
                drag();
                window.removeEventListener("pointerup", endDrag, true);
                window.removeEventListener("pointercancel", endDrag, true);
            },
        };
    }

    function cssEscape(text) {
        return window.CSS && window.CSS.escape ? window.CSS.escape(text) : String(text).replace(/["\\]/g, "\\$&");
    }

    return { mount, ROLES };
})();
