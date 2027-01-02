// The Columns step of Prepare's setup: which columns identify a cell (the
// mapping), and which are markers and which metadata (two lists).
//
// Mapping: no role is required. Without X and Y the data is prepared for expression-only steps and the
// spatial steps are off (owner, 2026-12-18); only half a pair is flagged. Cell ID (cells numbered 1…n without
// one) and Image are optional too. Each
// is a searchable dropdown, and a drop target for a column dragged from the
// lists. Detect reads the roles from the column names again.
//
// Lists: the same list as every dropdown in the notebook (scimapUi.js
// pickList) -- round marks, Select all and Clear selection, two or three
// columns for a long list. A press on a row selects it; Shift extends from
// the last one pressed; pressing and dragging selects every row the pointer
// passes over (or, from a selected row, deselects them), also from empty
// space in the list. A row's handle drags it, or
// the whole selection when it is selected, to the other list or onto a role.
// The arrows between the lists do the same without dragging. Undo steps back
// one change, Reset returns to how the step opened.
//
// The drag is core's pointer-event drag (services/pointerDrag.js), which the
// desktop app needs and which works the same in a browser. The board edits a
// draft and says so through `onChange`; saving it to the project is the
// setup's job (scimapSetup.js), never the board's.
window.ScimapColumns = (function () {
    "use strict";
    const { h, icon } = window.ScimapDom;
    const Kit = window.ScimapKit;

    const NO_POSITION = "None (no spatial steps)";
    /** The roles still to choose: a required one, or the other half of a position pair. */
    const missingRoles = (roles) => ROLES.filter((r) => !roles[r.key] && (r.required || (r.pair && roles[r.pair])))
        .map((r) => r.key);
    const ROLES = [
        { key: "cell_id", label: "Cell ID", short: "ID", empty: "Number the cells 1…n",
          help: "Names each cell, such as CellID. It is how a cell in the analysis is found again on the image. A table without one has its cells numbered 1 to n in the order of its rows." },
        { key: "x", label: "X position", short: "X", empty: NO_POSITION, pair: "y",
          help: "The cell's horizontal center in image pixels, such as X_centroid." },
        { key: "y", label: "Y position", short: "Y", empty: NO_POSITION, pair: "x",
          help: "The cell's vertical center in image pixels, such as Y_centroid." },
        { key: "image_id", label: "Image ID", short: "Image", empty: "One image",
          help: "Which image (sample, ROI or core) each row comes from, when one table holds several. Leave it as One image otherwise." },
        // No Cell type role: no step reads it. A column of labels from another
        // tool stays metadata, and any step's Group by can use it.
    ];
    const WORDS = { markers: "Markers", metadata: "Metadata" };
    const HELP = {
        markers: "One column per stain or gene. Clustering, gating and every expression plot read these.",
        metadata: "Everything else: area, shape, positions, IDs and labels. Kept with each cell, never analyzed as expression.",
    };
    // Read from a column's name; the first column that matches wins.
    const DETECT = {
        cell_id: /^(cell[ _]?id|object([ _]?id)?|object[ _]?number|cell[ _]?index|label|id)$/i,
        x: /^(x|x[ _]?centroid|centroid[ _]?x|cell[ _]?x|x[ _]?(position|coord|coordinate|location)|center[ _]?x|x[ _]?um|x_?centroid[ _]?um)$/i,
        y: /^(y|y[ _]?centroid|centroid[ _]?y|cell[ _]?y|y[ _]?(position|coord|coordinate|location)|center[ _]?y|y[ _]?um|y_?centroid[ _]?um)$/i,
        image_id: /^(image[ _]?id|imageid|sample[ _]?id|sample|image|roi|core|fov)$/i,
    };
    // Shape and position measurements: metadata, whatever their type.
    const SHAPE = /^(area|eccentricity|solidity|extent|orientation|perimeter|major[ _]?axis[ _]?length|minor[ _]?axis[ _]?length|convex[ _]?area|equivalent[ _]?diameter|euler[ _]?number|compactness|circularity|roundness|nucleus[ _]?area|cell[ _]?area|[xyz][ _]?centroid|centroid[ _]?[xyz]|[xyz])$/i;

    /**
     * @param container - emptied and filled with the board.
     * @param o - {columns, markers, metadata, roles, singleImage, suggested,
     *   onChange(value)}. `columns` is the table's header in its own order;
     *   `markers` and `metadata` split it; `roles` name metadata columns;
     *   `suggested` lists the role keys (and "markers") that were read from
     *   the table and not confirmed.
     * @returns {value(), destroy(), focus()}
     */
    function mount(container, o) {
        const header = (o.columns || []).slice();
        const order = new Map(header.concat(o.markers || [], o.metadata || []).map((c, i) => [c, i]));
        const byOrder = (a, b) => (order.get(a) ?? 1e9) - (order.get(b) ?? 1e9);
        const state = {
            markers: (o.markers || []).slice(),
            metadata: (o.metadata || []).slice(),
            roles: Object.assign({ cell_id: null, x: null, y: null, image_id: null, celltype: null }, o.roles || {}),
            single: Boolean(o.singleImage),
        };
        // A column the record lists in neither group (a header read since)
        // is metadata until someone says otherwise.
        header.forEach((c) => {
            if (!state.markers.includes(c) && !state.metadata.includes(c)) state.metadata.push(c);
        });
        state.metadata.sort(byOrder);
        const suggested = new Set(o.suggested || []);
        const initial = snapshot();
        const history = [];
        const sel = { markers: new Set(), metadata: new Set() };
        const anchor = { markers: null, metadata: null };
        const active = { markers: -1, metadata: -1 };
        const query = { markers: "", metadata: "" };
        let detectNote = "";

        // -- the frame ------------------------------------------------------------

        const root = h("div.sm-cb", { "data-guide": "setup.columns" });
        const fields = h("div.sm-cb-map", { role: "group", "aria-label": "Column mapping" });
        const detectBtn = h("button.sm-btn.sm-btn-sm", { type: "button", "data-tooltip": "Fill the mapping from the column names",
            onclick: () => detect() }, icon("wand", "xs"), h("span", null, "Detect"));
        const detectSay = h("span.sm-cb-say", { role: "status", "aria-live": "polite" });
        const undoBtn = h("button.sm-btn.sm-btn-sm.sm-btn-quiet", { type: "button", "data-tooltip": "Undo the last change  ⌘Z",
            onclick: () => undo() }, icon("undo", "xs"), h("span", null, "Undo"));
        const resetBtn = h("button.sm-btn.sm-btn-sm.sm-btn-quiet", { type: "button", "data-tooltip": "Back to how this step opened",
            onclick: () => reset() }, icon("refresh", "xs"), h("span", null, "Reset"));
        const listSugg = h("span");

        const panes = {};
        const lists = {};
        const heads = {};
        const acts = {};
        ["markers", "metadata"].forEach((key) => {
            const search = Kit.input({ icon: "search", placeholder: "Search " + WORDS[key].toLowerCase(), label: "Search " + WORDS[key].toLowerCase(), clearable: true });
            search.input.type = "search";
            search.input.addEventListener("input", () => { query[key] = search.input.value.trim().toLowerCase(); active[key] = -1; paintPane(key); });
            heads[key] = h("div.sm-cb-pane-head");
            acts[key] = { all: h("button.sm-ui-link", { type: "button", onclick: () => selectShown(key, true) }),
                none: h("button.sm-ui-link.is-quiet", { type: "button", onclick: () => selectShown(key, false) }) };
            lists[key] = h("div.sm-cb-list", { role: "listbox", "aria-multiselectable": "true", "aria-label": WORDS[key], tabindex: "0", "data-pane": key });
            panes[key] = h("section.sm-cb-pane.is-" + key, { "data-drop": key, "aria-label": WORDS[key] },
                heads[key], h("div.sm-cb-pane-search", null, search.node),
                h("div.sm-cb-pane-acts", null, acts[key].all, acts[key].none), lists[key]);
        });
        const toMeta = h("button.sm-cb-arrow", { type: "button", "aria-label": "Move the selected markers to Metadata",
            "data-tooltip": "Move to Metadata", onclick: () => move(selected("markers"), "metadata") }, icon("arrowR", "sm"));
        const toMarkers = h("button.sm-cb-arrow", { type: "button", "aria-label": "Move the selected metadata columns to Markers",
            "data-tooltip": "Move to Markers", onclick: () => move(selected("metadata"), "markers") }, icon("arrowL", "sm"));

        root.append(
            Kit.card({ title: "Column mapping", desc: "The columns that identify each cell and where it is.",
                actions: [detectSay, detectBtn], className: "is-map" }, h("div.sm-kit-card-body", null, fields)),
            Kit.card({ title: "Sort the columns into markers and metadata",
                desc: "Drag each column into the bin it belongs in. Only markers are analyzed as expression.",
                actions: [listSugg, undoBtn, resetBtn], className: "is-lists" },
            h("div.sm-kit-card-body", null,
                h("div.sm-cb-ask", { role: "note" },
                    h("span.sm-cb-ask-bin.is-markers", null, h("strong", null, "Markers"), h("span", null, HELP.markers)),
                    h("span.sm-cb-ask-bin.is-metadata", null, h("strong", null, "Metadata"), h("span", null, HELP.metadata))),
                h("div.sm-cb-panes", null, panes.markers, h("div.sm-cb-arrows", null, toMeta, toMarkers), panes.metadata),
                h("p.sm-cb-hint", null, "Drag ", h("span.sm-cb-hint-grip", null, icon("grip", "xs")),
                    " to move a column, or the whole selection, into the other bin · drag across rows to select several · Shift-click selects a range"))));
        container.innerHTML = "";
        container.append(root);

        const roleOf = (column) => ROLES.find((r) => state.roles[r.key] === column);
        const all = (key) => (key === "markers" ? state.markers : state.metadata);
        const shown = (key) => all(key).filter((c) => !query[key] || c.toLowerCase().includes(query[key]));
        const selected = (key) => shown(key).filter((c) => sel[key].has(c));

        // -- painting --------------------------------------------------------------

        function paint() {
            paintMap();
            paintPane("markers");
            paintPane("metadata");
            paintTools();
        }

        function paintMap() {
            fields.innerHTML = "";
            const items = header.length ? header : state.metadata.concat(state.markers);
            ROLES.forEach((r) => {
                const column = state.roles[r.key];
                const missing = missingRoles(state.roles).includes(r.key);
                const choices = (r.required ? [] : [{ value: "", label: r.empty }]).concat(items.map((c) => ({ value: c, label: c })));
                const pick = Kit.select({ value: column || "", items: choices, empty: r.required ? "Choose a column" : r.empty,
                    title: r.label, noun: "columns", label: r.label, mono: Boolean(column),
                    onChange: (v) => { if (v) move([v], "role:" + r.key); else unset(r.key); } });
                fields.append(h("div.sm-cb-field" + (missing ? ".is-missing" : ""), { "data-role": r.key, "data-drop": "role:" + r.key },
                    h("div.sm-cb-field-label", null,
                        h("span.sm-cb-field-name", null, r.label),
                        Kit.tip(r.label, r.help),
                        h("span.sm-spacer"),
                        column && suggested.has(r.key) ? h("span.sm-cb-detected", { "data-tooltip": "Read from the column names; saved when you continue" }, "Detected")
                            : h("span.sm-cb-req" + (r.required ? ".is-required" : ""), null, r.required ? "Required" : "Optional")),
                    pick.node));
            });
        }

        function paintPane(key) {
            const items = shown(key);
            const total = all(key).length;
            const head = heads[key];
            head.innerHTML = "";
            head.append(
                h("strong.sm-cb-pane-title", null, WORDS[key]),
                Kit.badge(query[key] ? items.length + " of " + total : total),
                h("span.sm-spacer"),
                sel[key].size ? h("span.sm-cb-picked", null, sel[key].size + " selected") : h("span.sm-cb-picked.is-none"));
            const a = acts[key];
            a.all.textContent = query[key] ? "Select results" : "Select all";
            a.none.textContent = query[key] ? "Clear results" : "Clear selection";
            a.all.disabled = !items.some((c) => !sel[key].has(c));
            a.none.disabled = !items.some((c) => sel[key].has(c));
            const list = lists[key];
            // A long list sits in two or three columns, as the dropdowns do.
            const cols = window.ScimapUi && window.ScimapUi.columnsFor ? window.ScimapUi.columnsFor(items) : 1;
            list.classList.toggle("is-grid", cols > 1);
            list.style.setProperty("--cols", String(cols));
            list.innerHTML = "";
            items.forEach((c, i) => {
                const on = sel[key].has(c);
                const role = roleOf(c);
                list.append(h("div.sm-cb-item" + (on ? ".is-selected" : "") + (i === active[key] ? ".is-active" : ""), {
                    role: "option", "aria-selected": String(on), "data-col": c, "data-pane": key, "data-i": String(i), title: c,
                },
                window.ScimapUi.mark(),
                h("span.sm-cb-name", null, c),
                role ? h("span.sm-cb-role", null, role.short) : h("span"),
                h("span.sm-cb-handle", { "aria-hidden": "true", "data-tooltip": "Drag to move" }, icon("grip", "sm"))));
            });
            if (!items.length) {
                list.append(h("div.sm-cb-empty", null, query[key] ? "No column matches “" + query[key] + "”."
                    : key === "markers" ? "No markers yet. Drag the stain or gene columns here." : "No metadata columns. Drag area, shape and ID columns here."));
            }
        }

        function selectShown(key, on) {
            shown(key).forEach((c) => { if (on) sel[key].add(c); else sel[key].delete(c); });
            paintPane(key);
            paintTools();
        }

        function paintTools() {
            toMeta.disabled = !selected("markers").length;
            toMarkers.disabled = !selected("metadata").length;
            undoBtn.disabled = !history.length;
            resetBtn.disabled = same(snapshot(), initial);
            listSugg.innerHTML = "";
            if (suggested.has("markers")) listSugg.append(Kit.pill("todo", "Detected from the table"));
            detectSay.textContent = detectNote;
        }

        // Selection changed under a drag: classes only, so the list is not rebuilt per move.
        function paintSelection(key) {
            lists[key].querySelectorAll(".sm-cb-item").forEach((row) => {
                const on = sel[key].has(row.dataset.col);
                row.classList.toggle("is-selected", on);
                row.setAttribute("aria-selected", String(on));
            });
        }

        // -- edits ------------------------------------------------------------------

        function snapshot() {
            return { markers: state.markers.slice(), metadata: state.metadata.slice(), roles: Object.assign({}, state.roles), single: state.single };
        }

        function same(a, b) {
            return JSON.stringify(a) === JSON.stringify(b);
        }

        function restore(s) {
            state.markers = s.markers.slice();
            state.metadata = s.metadata.slice();
            state.roles = Object.assign({}, s.roles);
            state.single = s.single;
        }

        function changed() {
            if (o.onChange) o.onChange(value());
        }

        function remember() {
            history.push(snapshot());
            if (history.length > 100) history.shift();
        }

        function undo() {
            if (!history.length) return;
            restore(history.pop());
            detectNote = "";
            clearSelection();
            paint();
            changed();
        }

        function reset() {
            if (same(snapshot(), initial)) return;
            remember();
            restore(initial);
            detectNote = "";
            clearSelection();
            paint();
            changed();
        }

        function clearSelection() {
            sel.markers.clear();
            sel.metadata.clear();
        }

        function assign(key, column) {
            ROLES.forEach((r) => { if (state.roles[r.key] === column) state.roles[r.key] = null; });
            state.roles[key] = column;
            suggested.delete(key);
            if (key === "image_id") state.single = false;
            if (state.markers.includes(column)) {
                state.markers = state.markers.filter((c) => c !== column);
                state.metadata.push(column);
                state.metadata.sort(byOrder);
            }
        }

        /** Move columns into "markers", "metadata" or "role:<key>". */
        function move(names, where) {
            names = (names || []).filter(Boolean);
            if (!names.length) return;
            remember();
            detectNote = "";
            if (where.startsWith("role:")) {
                assign(where.slice(5), names[0]);
            } else {
                // One pass over each list for the whole move, not two per column: moving 5,000 columns took
                // 50 million comparisons.
                const moving = new Set(names);
                if (where === "markers") {
                    // A column leaving Metadata clears the role it filled.
                    ROLES.forEach((r) => {
                        if (moving.has(state.roles[r.key])) {
                            state.roles[r.key] = null;
                            suggested.delete(r.key);
                            if (r.key === "image_id") state.single = true;
                        }
                    });
                }
                state.markers = state.markers.filter((c) => !moving.has(c));
                state.metadata = state.metadata.filter((c) => !moving.has(c));
                const into = where === "markers" ? state.markers : state.metadata;
                moving.forEach((column) => into.push(column));
                state.markers.sort(byOrder);
                state.metadata.sort(byOrder);
                suggested.delete("markers");
            }
            clearSelection();
            paint();
            flash(names);
            changed();
        }

        function unset(key) {
            if (!state.roles[key]) return;
            remember();
            if (key === "image_id") state.single = true;
            state.roles[key] = null;
            suggested.delete(key);
            paint();
            changed();
        }

        function detect() {
            const columns = header.length ? header : state.metadata.concat(state.markers);
            const before = snapshot();
            remember();
            const found = [];
            ROLES.forEach((r) => {
                const hit = columns.find((c) => DETECT[r.key].test(String(c).trim()));
                if (hit && state.roles[r.key] !== hit && !roleOf(hit)) { assign(r.key, hit); found.push(r.label); }
                else if (hit && state.roles[r.key] === hit) found.push(r.label);
            });
            const shape = state.markers.filter((c) => SHAPE.test(String(c).trim()));
            if (shape.length) {
                state.markers = state.markers.filter((c) => !shape.includes(c));
                state.metadata = state.metadata.concat(shape).sort(byOrder);
            }
            if (same(before, snapshot())) history.pop();
            detectNote = found.length ? "Found " + found.length + " of " + ROLES.length : "No match in the names";
            clearSelection();
            paint();
            if (shape.length) flash(shape);
            changed();
        }

        function flash(names) {
            requestAnimationFrame(() => names.forEach((c) => {
                const node = root.querySelector('.sm-cb-item[data-col="' + cssEscape(c) + '"]');
                if (node) {
                    node.classList.add("is-landed");
                    setTimeout(() => node.classList.remove("is-landed"), 700);
                }
            }));
        }

        // -- selecting --------------------------------------------------------------
        //
        // A press on a row (not its handle) toggles it; moving on with the
        // button down paints that state over every row passed. Shift extends
        // from the last row pressed instead.

        let paintRun = null;

        function rowAt(key, x, y) {
            const el = document.elementFromPoint(x, y);
            const row = el && el.closest && el.closest(".sm-cb-item");
            return row && row.dataset.pane === key ? row : null;
        }

        function touch(row) {
            const run = paintRun;
            if (!row || run.seen.has(row.dataset.col)) return;
            run.seen.add(row.dataset.col);
            if (run.on) sel[run.key].add(row.dataset.col); else sel[run.key].delete(row.dataset.col);
            run.changed = true;
        }

        function onDown(e) {
            if (e.button !== 0) return;
            const list = e.target.closest && e.target.closest(".sm-cb-list");
            if (!list || !root.contains(list) || e.target.closest(".sm-cb-handle")) return;
            const key = list.dataset.pane;
            const row = e.target.closest(".sm-cb-item");
            const items = shown(key);
            e.preventDefault();
            list.classList.remove("is-keys");
            list.focus({ preventScroll: true });
            if (row) active[key] = Number(row.dataset.i);
            if (row && e.shiftKey && anchor[key] && items.includes(anchor[key])) {
                const from = items.indexOf(anchor[key]);
                const at = items.indexOf(row.dataset.col);
                const [lo, hi] = from < at ? [from, at] : [at, from];
                items.slice(lo, hi + 1).forEach((x) => sel[key].add(x));
                paintPane(key);
                paintTools();
                return;
            }
            // From a row: its state decides whether the sweep selects or
            // clears. From empty space in the list: it selects.
            const on = row ? !sel[key].has(row.dataset.col) : true;
            if (row) anchor[key] = row.dataset.col;
            paintRun = { key, on, seen: new Set(), x: e.clientX, y: e.clientY, changed: false };
            touch(row);
            paintSelection(key);
            window.addEventListener("pointermove", onMoveSel, true);
            window.addEventListener("pointerup", onUpSel, true);
            window.addEventListener("pointercancel", onUpSel, true);
        }

        // Every row the pointer crossed since the last move, not only where it is.
        function onMoveSel(e) {
            const run = paintRun;
            if (!run) return;
            const list = lists[run.key];
            const r = list.getBoundingClientRect();
            // Near an edge, the list scrolls on.
            if (e.clientY < r.top + 24) list.scrollTop -= 10;
            else if (e.clientY > r.bottom - 24) list.scrollTop += 10;
            const cx = Math.max(r.left + 2, Math.min(r.right - 2, e.clientX));
            const cy = Math.max(r.top + 2, Math.min(r.bottom - 2, e.clientY));
            const dx = cx - run.x;
            const dy = cy - run.y;
            const steps = Math.max(1, Math.ceil(Math.hypot(dx, dy) / 6));
            for (let i = 1; i <= steps; i += 1) touch(rowAt(run.key, run.x + dx * i / steps, run.y + dy * i / steps));
            run.x = cx;
            run.y = cy;
            paintSelection(run.key);
        }

        function onUpSel() {
            window.removeEventListener("pointermove", onMoveSel, true);
            window.removeEventListener("pointerup", onUpSel, true);
            window.removeEventListener("pointercancel", onUpSel, true);
            const key = paintRun && paintRun.key;
            paintRun = null;
            if (key) { paintPane(key); paintTools(); }
        }

        function onKey(e) {
            const list = e.target.closest && e.target.closest(".sm-cb-list");
            if ((e.key === "z" || e.key === "Z") && (e.metaKey || e.ctrlKey) && !e.shiftKey && !/^(INPUT|TEXTAREA)$/.test(e.target.tagName)) {
                e.preventDefault();
                undo();
                return;
            }
            if (!list) return;
            const key = list.dataset.pane;
            const items = shown(key);
            if (/^Arrow|^ $/.test(e.key)) list.classList.add("is-keys");
            if (e.key === "Escape" && sel[key].size) {
                e.preventDefault();
                e.stopPropagation();
                sel[key].clear();
                paintPane(key);
                paintTools();
            } else if ((e.key === "a" || e.key === "A") && (e.metaKey || e.ctrlKey)) {
                e.preventDefault();
                items.forEach((c) => sel[key].add(c));
                paintPane(key);
                paintTools();
            } else if (/^Arrow(Down|Up|Left|Right)$/.test(e.key)) {
                e.preventDefault();
                const cols = Number(list.style.getPropertyValue("--cols")) || 1;
                const step = { ArrowDown: cols, ArrowUp: -cols, ArrowRight: 1, ArrowLeft: -1 }[e.key];
                const next = Math.max(0, Math.min(items.length - 1, active[key] + step));
                active[key] = next;
                if (e.shiftKey && items[next]) sel[key].add(items[next]);
                paintPane(key);
                paintTools();
                const row = list.querySelector('.sm-cb-item[data-i="' + next + '"]');
                if (row) row.scrollIntoView({ block: "nearest" });
            } else if (e.key === " " && items[active[key]]) {
                e.preventDefault();
                const c = items[active[key]];
                if (sel[key].has(c)) sel[key].delete(c); else sel[key].add(c);
                anchor[key] = c;
                paintPane(key);
                paintTools();
            } else if (e.key === "Enter") {
                // Moves the selection across; never the setup's Next.
                e.preventDefault();
                e.stopPropagation();
                move(selected(key), key === "markers" ? "metadata" : "markers");
            }
        }

        root.addEventListener("pointerdown", onDown);
        root.addEventListener("keydown", onKey);

        // -- dragging -----------------------------------------------------------------

        const drag = window.PlexoraPointerDrag && typeof window.PlexoraPointerDrag.attach === "function"
            ? window.PlexoraPointerDrag.attach(root, {
                source: ".sm-cb-handle",
                payload: (el) => {
                    const row = el.closest(".sm-cb-item");
                    if (!row) return null;
                    const from = row.dataset.pane;
                    const c = row.dataset.col;
                    const names = sel[from].has(c) ? selected(from) : [c];
                    root.classList.add("is-dragging");
                    names.forEach((x) => {
                        const n = lists[from].querySelector('.sm-cb-item[data-col="' + cssEscape(x) + '"]');
                        if (n) n.classList.add("is-carried");
                    });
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
        const endDrag = () => {
            root.classList.remove("is-dragging");
            root.querySelectorAll(".is-carried").forEach((n) => n.classList.remove("is-carried"));
        };
        window.addEventListener("pointerup", endDrag, true);
        window.addEventListener("pointercancel", endDrag, true);

        paint();

        function value() {
            const roles = Object.assign({}, state.roles);
            return {
                markers: state.markers.slice(),
                metadata: state.metadata.slice(),
                roles,
                // The board shows "One image" whenever no column is the image ID: that is the answer saved.
                single_image: !roles.image_id,
                missing: missingRoles(roles),
            };
        }

        return {
            value,
            focus: () => lists.markers.focus(),
            destroy: () => {
                drag();
                onUpSel();
                window.removeEventListener("pointerup", endDrag, true);
                window.removeEventListener("pointercancel", endDrag, true);
            },
        };
    }

    function cssEscape(text) {
        return window.CSS && window.CSS.escape ? window.CSS.escape(text) : String(text).replace(/["\\]/g, "\\$&");
    }

    return { mount, ROLES, missingRoles };
})();
