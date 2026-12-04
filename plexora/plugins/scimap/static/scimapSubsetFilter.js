// SCIMAP notebook: the filter of one subset, in the Subset sheet (scimapSubsetSheet.js).
//
// A filter is what SCIMAP Pro's tl.subset reads: the {column: rule} form, or an expression --
// {"all": [...]}, {"any": [...]}, {"not": ...} around conditions on an obs column, a marker's
// expression, or a shape drawn on the map. The editor holds it as a group of rows:
//
//   group: {kind: "group", op: "all" | "any", neg, items: [row | group]}
//   row:   {kind: "row", neg, leaf}          leaf = one SCIMAP Pro condition
//
// One row shows no group chrome at all; a second row brings the All of / Any of switch; a group
// nests. Each row is variable -> operator -> value, and what is offered follows the variable:
// a category its values (counted within the parent), a number or a marker a range over its
// histogram, text "contains", a gate positive or negative, a drawn shape its image.
//
// ScimapSubsetFilter.fromExpr(expr) -> group     .toExpr(group) -> expr | null
// ScimapSubsetFilter.words(expr) -> "phenotype is CD8 T, PD1 ≥ 2.5"   (the server's subsets.words)
// ScimapSubsetFilter.editor(host, ctx) -> { set(group), refresh(summaries) }
//   ctx: { fields, gated, parentName, describe(variable) -> summary | null, onChange(group),
//          pickVariable(anchor, done), drawOnMap(row) }
window.ScimapSubsetFilter = (function () {
    "use strict";

    const GATE_AT = 0.5;
    const OBS_KEYS = ["obs", "in", "not", "min", "max", "contains", "missing"];
    const MARKER_KEYS = ["marker", "layer", "min", "max"];
    const POLYGON_KEYS = ["polygon", "image", "imageId", "x", "y"];

    // -- the expression model ------------------------------------------------------

    const keys = (o) => Object.keys(o || {});
    const within = (o, allowed) => keys(o).every((k) => allowed.includes(k));

    function leafKind(node) {
        if (!node || typeof node !== "object") return null;
        const k = keys(node);
        if (typeof node.obs === "string" && k.length > 1 && within(node, OBS_KEYS)) return "obs";
        if (typeof node.marker === "string" && within(node, MARKER_KEYS) && ("min" in node || "max" in node)) return "marker";
        if (Array.isArray(node.polygon) && within(node, POLYGON_KEYS)) return "polygon";
        return null;
    }

    function isExpression(node) {
        if (!node || typeof node !== "object" || Array.isArray(node)) return false;
        const k = keys(node);
        if (k.length === 1 && (k[0] === "all" || k[0] === "any")) return Array.isArray(node[k[0]]) && node[k[0]].every((v) => v && typeof v === "object");
        if (k.length === 1 && k[0] === "not") return isExpression(node.not);
        return leafKind(node) !== null;
    }

    /** Either form as an expression (the columns form as an `all` of obs leaves); null for none. */
    function asExpression(expr) {
        if (!expr || !keys(expr).length) return null;
        if (isExpression(expr)) return expr;
        const leaves = keys(expr).map((column) => {
            const rule = expr[column];
            if (rule && typeof rule === "object" && !Array.isArray(rule)) {
                return keys(rule).length ? Object.assign({ obs: column }, rule) : { obs: column, not: [] };
            }
            return { obs: column, in: Array.isArray(rule) ? rule.slice() : [rule] };
        });
        return leaves.length === 1 ? leaves[0] : { all: leaves };
    }

    const isGate = (leaf, gated) => leafKind(leaf) === "marker" && leaf.layer === (gated || "gated")
        && keys(leaf).length === 3 && Number(leaf.min) === GATE_AT;

    function fromExpr(expr) {
        const e = asExpression(expr);
        const group = (op, items, neg) => ({ kind: "group", op, neg: Boolean(neg), items });
        if (!e) return group("all", [], false);
        const convert = (node) => {
            const k = keys(node);
            if (k.length === 1 && (k[0] === "all" || k[0] === "any")) return group(k[0], node[k[0]].map(convert), false);
            if (k.length === 1 && k[0] === "not") {
                const inner = convert(node.not);
                inner.neg = !inner.neg;
                return inner;
            }
            return { kind: "row", neg: false, leaf: JSON.parse(JSON.stringify(node)) };
        };
        const top = convert(e);
        if (top.kind === "row" || top.neg) return group("all", [top], false);
        return top;
    }

    const set = (v) => v !== undefined && v !== null && v !== "";

    /** Whether a row says enough to count: a value picked, an end of a range, a shape drawn. */
    function complete(leaf) {
        const kind = leafKind(clean(leaf));
        if (kind === "obs") {
            const c = clean(leaf);
            return keys(c).some((k) => k !== "obs" && (!Array.isArray(c[k]) || c[k].length || k === "not"))
                && !(keys(c).length === 2 && Array.isArray(c.in) && !c.in.length)
                && !(keys(c).length === 2 && Array.isArray(c.not) && !c.not.length);
        }
        if (kind === "marker") return set(leaf.min) || set(leaf.max);
        if (kind === "polygon") return (leaf.polygon || []).length >= 3;
        return false;
    }

    /** A leaf without the ends of a range left empty. */
    function clean(leaf) {
        const out = {};
        keys(leaf).forEach((k) => { if ((k === "min" || k === "max") && !set(leaf[k])) return; out[k] = leaf[k]; });
        return out;
    }

    function toExpr(group) {
        const convert = (item) => {
            if (item.kind === "row") {
                if (!item.leaf || !complete(item.leaf)) return null;
                const leaf = JSON.parse(JSON.stringify(clean(item.leaf)));
                return item.neg ? { not: leaf } : leaf;
            }
            const parts = item.items.map(convert).filter(Boolean);
            if (!parts.length) return null;
            const inner = parts.length === 1 ? parts[0] : { [item.op]: parts };
            return item.neg ? { not: inner } : inner;
        };
        return convert(group);
    }

    // -- words: the server's subsets.words, so a filter reads aloud as it is edited ----

    const num = (v) => { const n = Number(v); return Number.isFinite(n) ? String(+n.toPrecision(6)) : String(v); };
    function values(list, limit = 3) {
        const v = (Array.isArray(list) ? list : [list]).map(String);
        if (v.length <= limit) return v.length <= 2 ? v.join(" or ") : v.slice(0, -1).join(", ") + " or " + v[v.length - 1];
        return v.slice(0, limit).join(", ") + " or " + (v.length - limit) + " more";
    }
    function range(name, n) {
        const lo = n.min, hi = n.max;
        if (lo !== undefined && lo !== null && hi !== undefined && hi !== null) return name + " " + num(lo) + " to " + num(hi);
        if (lo !== undefined && lo !== null) return name + " ≥ " + num(lo);
        return name + " ≤ " + num(hi);
    }
    function words(expr, gated) {
        const e = asExpression(expr);
        if (!e) return "Every cell";
        const say = (node, top) => {
            const k = keys(node);
            if (k.length === 1 && k[0] === "all") {
                const parts = node.all.map((c) => say(c));
                return top ? parts.join(", ") : parts.length > 1 ? "(" + parts.join(", ") + ")" : parts[0];
            }
            if (k.length === 1 && k[0] === "any") {
                const parts = node.any.map((c) => say(c));
                return top || parts.length === 1 ? parts.join(" or ") : "(" + parts.join(" or ") + ")";
            }
            if (k.length === 1 && k[0] === "not") {
                if (isGate(node.not, gated)) return node.not.marker + "−";
                return "not " + say(node.not);
            }
            const kind = leafKind(node);
            if (kind === "marker") {
                if (isGate(node, gated)) return node.marker + "+";
                return range(node.marker + (node.layer && node.layer !== "X" ? " (" + node.layer + ")" : ""), node);
            }
            if (kind === "polygon") return "drawn on the map" + (node.image !== undefined && node.image !== null ? " (" + node.image + ")" : "");
            const c = node.obs || "?";
            const parts = [];
            if (node.in !== undefined && node.in !== null) parts.push(c + " is " + values(node.in));
            if (node.not && node.not.length) parts.push(c + " is not " + values(node.not));
            if ((node.min !== undefined && node.min !== null) || (node.max !== undefined && node.max !== null)) parts.push(range(c, node));
            if (node.contains) parts.push(c + " contains “" + node.contains + "”");
            if (node.missing === true) parts.push(c + " has no value");
            else if (node.missing === false) parts.push(c + " has a value");
            return parts.join(", ") || c + ": any value";
        };
        return say(e, true);
    }

    // -- variables -------------------------------------------------------------------

    /** What a row's leaf reads, as the variable the picker lists. */
    function variableOf(leaf, gated) {
        const kind = leafKind(leaf) || (leaf && leaf.polygon ? "polygon" : leaf && "marker" in leaf ? "marker" : "obs");
        if (kind === "polygon") return { type: "polygon" };
        if (kind === "marker") {
            if (leaf.layer === (gated || "gated")) return { type: "gate", name: leaf.marker };
            return { type: "marker", name: leaf.marker, layer: leaf.layer || null };
        }
        return { type: "obs", name: leaf ? leaf.obs : null };
    }

    /** The kind of an obs column: category, number or text. */
    function columnKind(fields, name) {
        const c = ((fields && fields.columns) || []).find((x) => x.name === name);
        if (!c) return "text";
        if (c.kind === "category") return "category";
        if (c.kind === "number") return "number";
        return "text";
    }

    /** The operators a variable offers, and what each writes. */
    function operators(variable, fields) {
        if (variable.type === "polygon") return [{ id: "inside", label: "inside" }];
        if (variable.type === "gate") return [{ id: "pos", label: "positive" }, { id: "neg", label: "negative" }];
        if (variable.type === "marker") return [{ id: "between", label: "between" }, { id: "atLeast", label: "at least" }, { id: "atMost", label: "at most" }];
        const kind = columnKind(fields, variable.name);
        if (kind === "category") return [{ id: "any", label: "is any of" }, { id: "none", label: "is none of" }];
        if (kind === "number") return [{ id: "between", label: "between" }, { id: "atLeast", label: "at least" }, { id: "atMost", label: "at most" },
            { id: "has", label: "has a value" }, { id: "hasNot", label: "has no value" }];
        return [{ id: "contains", label: "contains" }, { id: "oneOf", label: "is one of" }, { id: "has", label: "has a value" }, { id: "hasNot", label: "has no value" }];
    }

    /** Which operator a row stands at now. */
    function operatorOf(row, fields, gated) {
        const leaf = row.leaf || {};
        const v = variableOf(leaf, gated);
        if (v.type === "polygon") return "inside";
        if (v.type === "gate") return row.neg ? "neg" : "pos";
        if (leaf.missing === false) return "has";
        if (leaf.missing === true) return "hasNot";
        if ("contains" in leaf) return "contains";
        if (v.type === "obs" && columnKind(fields, v.name) === "category") return leaf.not && leaf.not.length ? "none" : "any";
        if (v.type === "obs" && columnKind(fields, v.name) === "text") return "oneOf";
        const lo = leaf.min !== undefined && leaf.min !== null, hi = leaf.max !== undefined && leaf.max !== null;
        return lo && hi ? "between" : lo ? "atLeast" : hi ? "atMost" : "between";
    }

    /** A fresh leaf for a variable picked in a row (a range starts empty, to be set on the histogram). */
    function leafFor(variable, gated) {
        if (variable.type === "gate") return { marker: variable.name, layer: gated || "gated", min: GATE_AT };
        if (variable.type === "marker") return Object.assign({ marker: variable.name }, variable.layer ? { layer: variable.layer } : {}, { min: null, max: null });
        if (variable.type === "polygon") return { polygon: [] };
        return { obs: variable.name };
    }

    /** Switch a row's operator, keeping what still fits. */
    function applyOperator(row, op) {
        const leaf = row.leaf;
        if (op === "pos" || op === "neg") { row.neg = op === "neg"; return; }
        const base = leaf.obs !== undefined ? { obs: leaf.obs } : Object.assign({ marker: leaf.marker }, leaf.layer ? { layer: leaf.layer } : {});
        const lo = leaf.min, hi = leaf.max, picked = (leaf.in && leaf.in.length ? leaf.in : leaf.not) || [];
        if (op === "any") row.leaf = Object.assign(base, { in: picked.slice() });
        else if (op === "none") row.leaf = Object.assign(base, { not: picked.slice() });
        else if (op === "between") row.leaf = Object.assign(base, { min: lo ?? null, max: hi ?? null });
        else if (op === "atLeast") row.leaf = Object.assign(base, { min: lo ?? hi ?? null });
        else if (op === "atMost") row.leaf = Object.assign(base, { max: hi ?? lo ?? null });
        else if (op === "has") row.leaf = Object.assign(base, { missing: false });
        else if (op === "hasNot") row.leaf = Object.assign(base, { missing: true });
        else if (op === "contains") row.leaf = Object.assign(base, { contains: leaf.contains || "" });
        else if (op === "oneOf") row.leaf = Object.assign(base, { in: picked.slice() });
    }

    // -- the editor ------------------------------------------------------------------

    function editor(host, ctx) {
        const { h, icon } = window.ScimapDom;
        const UI = () => window.ScimapUi;
        let root = fromExpr(null);
        let summaries = new Map();
        // A picker open over the editor: counts arriving fill it in place, and the editor's own repaint waits
        // until it closes (a repaint under it would move what it hangs from).
        let live = null, held = false;
        const floatOpen = () => Boolean(UI().isOpen && UI().isOpen());
        const floatOptions = (width, onUpdate) => {
            live = { update: onUpdate || null };
            return { width, onClose: () => { live = null; if (held) { held = false; paint(); } } };
        };

        const changed = () => ctx.onChange(root);
        const fields = () => ctx.fields() || { columns: [], markers: [], layers: [] };

        function paint() {
            host.textContent = "";
            host.append(groupNode(root, true));
        }

        function groupNode(group, top) {
            const many = group.items.length > 1;
            const box = h("div.sb-group" + (top ? ".is-top" : "") + (group.neg ? ".is-not" : ""));
            if (many || !top || group.neg) {
                const head = h("div.sb-group-head");
                if (group.neg) head.append(h("span.sb-not-tag", null, "Not"));
                if (many) {
                    head.append(UI().segmented({ label: "How the conditions combine", value: group.op,
                        choices: [{ value: "all", label: "All of" }, { value: "any", label: "Any of" }],
                        onChange: (v) => { group.op = v; changed(); paint(); } }).node);
                }
                if (!top) {
                    head.append(h("span.sb-grow"), iconBtn("dots", "Group", (e) => menu(e.currentTarget, [
                        { label: group.neg ? "Keep the cells it describes" : "Leave out the cells it describes", icon: "swap",
                            onSelect: () => { group.neg = !group.neg; changed(); paint(); } },
                        { label: "Remove the group", icon: "trash", danger: true, onSelect: () => removeItem(group) }])));
                }
                box.append(head);
            }
            const list = h("div.sb-rows");
            group.items.forEach((item, i) => {
                if (i > 0) list.append(h("div.sb-join", null, group.op === "any" ? "or" : "and"));
                list.append(item.kind === "group" ? groupNode(item, false) : rowNode(item, group));
            });
            box.append(list);
            const adds = h("div.sb-adds",
                null,
                h("button.sb-link", { type: "button", onclick: (e) => addRow(group, e.currentTarget) }, icon("plus", "xs"),
                    h("span", null, group.items.length ? "Condition" : "Add a condition")),
                group.items.length && top ? h("button.sb-link", { type: "button", onclick: () => {
                    group.items.push({ kind: "group", op: group.op === "all" ? "any" : "all", neg: false, items: [] });
                    paint(); } }, icon("plus", "xs"), h("span", null, "Group")) : null);
            box.append(adds);
            return box;
        }

        function iconBtn(name, label, onclick) {
            return h("button.sb-icon", { type: "button", "aria-label": label, "data-tooltip": label, onclick }, icon(name, "xs"));
        }

        function menu(anchor, items) {
            const node = h("div.sb-menu", { role: "menu" });
            items.forEach((it) => {
                if (it.sep) { node.append(h("div.sb-menu-sep")); return; }
                node.append(h("button.sb-menu-item" + (it.danger ? ".is-danger" : "") + (it.current ? ".is-current" : ""),
                    { type: "button", role: "menuitem", disabled: it.disabled || null,
                        onclick: () => { UI().close(); it.onSelect(); } },
                    it.icon ? icon(it.icon, "xs") : h("span.sb-menu-gap"), h("span", null, it.label),
                    it.hint ? h("span.sb-menu-hint", null, it.hint) : null));
            });
            UI().float(anchor, node, floatOptions(240));
        }

        function removeItem(item) {
            const walk = (g) => {
                const i = g.items.indexOf(item);
                if (i >= 0) { g.items.splice(i, 1); return true; }
                return g.items.some((x) => x.kind === "group" && walk(x));
            };
            walk(root);
            // A group left with nothing in it goes too.
            const prune = (g) => { g.items = g.items.filter((x) => x.kind !== "group" || (prune(x), x.items.length)); };
            prune(root);
            changed();
            paint();
        }

        function addRow(group, anchor) {
            ctx.pickVariable(anchor, (variable) => {
                const row = { kind: "row", neg: false, leaf: leafFor(variable, ctx.gated()), _new: true };
                group.items.push(row);
                if (variable.type === "polygon") { ctx.drawOnMap(row, () => { changed(); paint(); }); }
                changed();
                paint();
                requestAnimationFrame(() => {
                    const added = host.querySelector(".sb-row.is-new .sb-value button, .sb-row.is-new input");
                    if (added && variable.type === "obs" && columnKind(fields(), variable.name) === "category") added.click();
                    else if (added) added.focus();
                });
            });
        }

        function rowNode(row, group) {
            const gated = ctx.gated();
            const variable = variableOf(row.leaf, gated);
            const op = operatorOf(row, fields(), gated);
            const ops = operators(variable, fields());
            const name = variable.type === "polygon" ? "Drawn on the map" : variable.name;
            const tag = variable.type === "marker" ? (variable.layer ? "marker · " + variable.layer : "marker")
                : variable.type === "gate" ? "gate" : null;
            const node = h("div.sb-row" + (row._new ? ".is-new" : "") + (row.neg && variable.type !== "gate" ? ".is-not" : ""));
            row._new = false;
            const head = h("div.sb-row-head",
                null,
                row.neg && variable.type !== "gate" ? h("span.sb-not-tag", null, "Not") : null,
                h("button.sb-var", { type: "button", "data-tooltip": "Change what this reads",
                    onclick: (e) => ctx.pickVariable(e.currentTarget, (v) => {
                        row.leaf = leafFor(v, gated);
                        if (v.type === "polygon") ctx.drawOnMap(row, () => { changed(); paint(); });
                        changed(); paint(); }) },
                h("span.sb-var-name", null, name), tag ? h("span.sb-var-tag", null, tag) : null),
                ops.length > 1 ? h("button.sb-op", { type: "button", onclick: (e) => menu(e.currentTarget, ops.map((o) => ({
                    label: o.label, current: o.id === op, onSelect: () => { applyOperator(row, o.id); changed(); paint(); } }))) },
                h("span", null, (ops.find((o) => o.id === op) || ops[0]).label), icon("chevD", "xs"))
                    : h("span.sb-op.is-static", null, ops[0].label),
                h("span.sb-grow"),
                iconBtn("dots", "Condition", (e) => menu(e.currentTarget, [
                    variable.type === "gate" ? null : { label: row.neg ? "Keep the cells it describes" : "Leave out the cells it describes",
                        icon: "swap", onSelect: () => { row.neg = !row.neg; changed(); paint(); } },
                    { label: "Duplicate", icon: "copy", onSelect: () => {
                        group.items.splice(group.items.indexOf(row) + 1, 0, JSON.parse(JSON.stringify(row))); changed(); paint(); } },
                    { label: "Remove", icon: "trash", danger: true, onSelect: () => removeItem(row) }].filter(Boolean))));
            node.append(head);
            const body = valueNode(row, variable, op);
            if (body) node.append(body);
            return node;
        }

        function summaryFor(variable) {
            const key = variable.type === "obs" ? "obs:" + variable.name
                : variable.type === "marker" ? "marker:" + (variable.layer || "X") + ":" + variable.name : null;
            return key ? summaries.get(key) || null : null;
        }

        function valueNode(row, variable, op) {
            const leaf = row.leaf;
            if (variable.type === "gate") return null;
            if (op === "has" || op === "hasNot") return null;
            if (variable.type === "polygon") {
                const n = (leaf.polygon || []).length;
                return h("div.sb-value.sb-shape", null,
                    h("span", null, n ? (leaf.image !== undefined && leaf.image !== null ? "On " + leaf.image + ", " : "") + n + " points" : "Draw a shape on the map"),
                    h("button.sb-link", { type: "button", onclick: () => ctx.drawOnMap(row, () => { changed(); paint(); }) },
                        icon("lasso", "xs"), h("span", null, n ? "Draw again" : "Draw")));
            }
            if (op === "contains") {
                const input = h("input.sb-input", { type: "text", value: leaf.contains || "", placeholder: "Text", spellcheck: "false",
                    onchange: () => { leaf.contains = input.value.trim(); changed(); },
                    onkeydown: (e) => { if (e.key === "Enter") input.blur(); } });
                return h("div.sb-value", null, input);
            }
            if (op === "oneOf") {
                const input = h("input.sb-input", { type: "text", value: (leaf.in || []).join(", "), placeholder: "Values, separated by commas",
                    onchange: () => { leaf.in = input.value.split(",").map((s) => s.trim()).filter(Boolean); changed(); },
                    onkeydown: (e) => { if (e.key === "Enter") input.blur(); } });
                return h("div.sb-value", null, input);
            }
            if (op === "any" || op === "none") return categoryNode(row, variable, op);
            return rangeNode(row, variable, op);
        }

        function categoryNode(row, variable, op) {
            const leaf = row.leaf;
            const key = op === "none" ? "not" : "in";
            const picked = (leaf[key] || []).map(String);
            const column = (fields().columns || []).find((c) => c.name === variable.name) || {};
            const colors = column.colors || {};
            const shown = picked.slice(0, 4);
            const chips = shown.map((v) => h("span.sb-chip", null,
                colors[v] ? h("i.sb-swatch", { style: { background: colors[v] } }) : null, h("span", null, v),
                h("button.sb-chip-x", { type: "button", "aria-label": "Remove " + v,
                    onclick: (e) => { e.stopPropagation(); leaf[key] = picked.filter((x) => x !== v); changed(); paint(); } }, icon("x", "xs"))));
            const more = picked.length > shown.length ? h("span.sb-chip.is-more", null, "+" + (picked.length - shown.length)) : null;
            const open = h("button.sb-pick", { type: "button", onclick: (e) => pickValues(e.currentTarget, row, variable, key) },
                picked.length ? icon("plus", "xs") : null, h("span", null, picked.length ? "" : "Choose values"));
            return h("div.sb-value.sb-chips", { onclick: (e) => { if (e.target === e.currentTarget) open.click(); } }, ...chips, more, open);
        }

        function pickValues(anchor, row, variable, key) {
            const leaf = row.leaf;
            const column = (fields().columns || []).find((c) => c.name === variable.name) || {};
            let counted = null, known = [], byValue = new Map(), max = 1;
            const read = () => {
                const summary = summaryFor(variable);
                counted = summary && summary.kind === "category" ? summary.values : null;
                known = counted ? counted.map((v) => v.value) : [];
                (column.categories || []).forEach((v) => { if (!known.includes(String(v))) known.push(String(v)); });
                byValue = new Map((counted || []).map((v) => [v.value, v]));
                max = Math.max(1, ...(counted || []).map((v) => v.kept));
            };
            read();
            const picked = new Set((leaf[key] || []).map(String));
            let query = "";
            const list = h("div.sb-vlist", { role: "listbox", "aria-multiselectable": "true" });
            const search = h("input.sb-input.sb-vsearch", { type: "search", placeholder: "Search " + variable.name, spellcheck: "false",
                oninput: () => { query = search.value.toLowerCase(); paintList(); } });
            const colors = column.colors || {};
            function paintList() {
                list.textContent = "";
                const shown = known.filter((v) => !query || v.toLowerCase().includes(query));
                if (!shown.length) list.append(h("div.sb-vempty", null, "No value matches."));
                shown.forEach((v) => {
                    const c = byValue.get(v);
                    const on = picked.has(v);
                    list.append(h("button.sb-vrow" + (on ? ".is-on" : ""), { type: "button", role: "option", "aria-selected": on ? "true" : "false",
                        onclick: () => { if (picked.has(v)) picked.delete(v); else picked.add(v); leaf[key] = known.filter((x) => picked.has(x)); changed(); paintList(); held = true; } },
                    h("span.sb-check", null, on ? icon("check", "xs") : null),
                    colors[v] ? h("i.sb-swatch", { style: { background: colors[v] } }) : null,
                    h("span.sb-vname", null, v),
                    c ? h("span.sb-vbar", null, h("i", { style: { width: Math.round(100 * c.kept / max) + "%" } })) : null,
                    h("span.sb-vcount", null, c ? c.kept.toLocaleString() : "")));
                });
            }
            paintList();
            const note = h("span.sb-vnote", null, counted ? "cells in " + ctx.parentName() : "Counting…");
            const node = h("div.sb-vpick", null,
                h("div.sb-vhead", null, h("strong", null, variable.name), note),
                known.length > 7 ? search : null, list,
                h("div.sb-vfoot", null,
                    h("button.sb-link", { type: "button", onclick: () => { known.forEach((v) => picked.add(v)); leaf[key] = known.slice(); changed(); paintList(); held = true; } }, "All"),
                    h("button.sb-link", { type: "button", onclick: () => { picked.clear(); leaf[key] = []; changed(); paintList(); held = true; } }, "None")));
            UI().float(anchor, node, floatOptions(300, () => { read(); note.textContent = counted ? "cells in " + ctx.parentName() : ""; paintList(); }));
            if (known.length > 7) requestAnimationFrame(() => search.focus());
        }

        function rangeNode(row, variable, op) {
            const leaf = row.leaf;
            const summary = summaryFor(variable);
            const lo = op === "atMost" ? null : leaf.min, hi = op === "atLeast" ? null : leaf.max;
            const field = (which, value) => {
                const input = h("input.sb-input.sb-num", { type: "text", inputmode: "decimal", value: value === null || value === undefined ? "" : num(value),
                    placeholder: which === "min" ? "from" : "to", "aria-label": which === "min" ? "Lowest value kept" : "Highest value kept",
                    onchange: () => {
                        const v = input.value.trim() === "" ? null : Number(input.value);
                        if (v !== null && !Number.isFinite(v)) { input.value = leaf[which] ?? ""; return; }
                        leaf[which] = v; changed(); paint(); },
                    onkeydown: (e) => { if (e.key === "Enter") input.blur(); } });
                return input;
            };
            const inputs = h("div.sb-range-in", null,
                op !== "atMost" ? field("min", lo) : null,
                op === "between" ? h("span.sb-dash", null, "–") : null,
                op !== "atLeast" ? field("max", hi) : null);
            const chart = histogram(summary, lo, hi, (a, b) => {
                if (op !== "atMost") leaf.min = a;
                if (op !== "atLeast") leaf.max = b;
                changed(); paint();
            }, op);
            return h("div.sb-value.sb-range", null, chart, inputs);
        }

        /** The variable's histogram within the parent (dark) over every cell (light); a drag sets the range. */
        function histogram(summary, lo, hi, onRange, op) {
            const W = 300, H = 46;
            const svgNS = "http://www.w3.org/2000/svg";
            const svg = document.createElementNS(svgNS, "svg");
            svg.setAttribute("class", "sb-hist");
            svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
            svg.setAttribute("preserveAspectRatio", "none");
            if (!summary || summary.kind !== "number" || !summary.edges || !summary.edges.length) {
                const wrap = h("div.sb-hist-wrap.is-empty", null, summary === null ? "Counting…" : "No values to draw");
                return wrap;
            }
            const edges = summary.edges, n = summary.total.length;
            const x0 = edges[0], x1 = edges[edges.length - 1], span = (x1 - x0) || 1;
            const peak = Math.max(1, ...summary.total);
            const peakIn = Math.max(1, ...summary.kept);
            const px = (v) => ((v - x0) / span) * W;
            const sel = document.createElementNS(svgNS, "rect");
            sel.setAttribute("class", "sb-hist-sel");
            const a = lo === null || lo === undefined ? x0 : Math.max(x0, Math.min(x1, lo));
            const b = hi === null || hi === undefined ? x1 : Math.max(x0, Math.min(x1, hi));
            sel.setAttribute("x", px(a));
            sel.setAttribute("width", Math.max(0, px(b) - px(a)));
            sel.setAttribute("y", 0);
            sel.setAttribute("height", H);
            if (lo !== null && lo !== undefined || hi !== null && hi !== undefined) svg.append(sel);
            for (let i = 0; i < n; i += 1) {
                const bw = W / n;
                const all = document.createElementNS(svgNS, "rect");
                all.setAttribute("class", "sb-hist-all");
                const ha = (Math.sqrt(summary.total[i] / peak)) * (H - 2);
                all.setAttribute("x", i * bw + 0.5); all.setAttribute("width", Math.max(0.5, bw - 1));
                all.setAttribute("y", H - ha); all.setAttribute("height", ha);
                const mid = (edges[i] + edges[i + 1]) / 2;
                const inRange = mid >= a && mid <= b;
                const part = document.createElementNS(svgNS, "rect");
                part.setAttribute("class", "sb-hist-in" + (inRange ? " is-kept" : ""));
                const hp = (Math.sqrt(summary.kept[i] / peakIn)) * (H - 2) * (summary.kept[i] ? 1 : 0);
                part.setAttribute("x", i * bw + 0.5); part.setAttribute("width", Math.max(0.5, bw - 1));
                part.setAttribute("y", H - hp); part.setAttribute("height", hp);
                svg.append(all, part);
            }
            const short = (v) => String(+Number(v).toPrecision(3));
            const ticks = h("div.sb-hist-ticks", null, h("span", null, short(x0)), h("span", null, short(x1)));
            const wrap = h("div.sb-hist-wrap", { "data-tooltip": "Drag across to set the range" }, svg, ticks);
            // Drag across the chart to set the range.
            svg.addEventListener("pointerdown", (e) => {
                const box = svg.getBoundingClientRect();
                const at = (ev) => x0 + Math.max(0, Math.min(1, (ev.clientX - box.left) / box.width)) * span;
                const start = at(e);
                svg.setPointerCapture(e.pointerId);
                let last = start;
                const round = (v) => +v.toPrecision(4);
                const move = (ev) => {
                    last = at(ev);
                    const p = Math.min(start, last), q = Math.max(start, last);
                    if (!svg.contains(sel)) svg.prepend(sel);
                    const pp = op === "atMost" ? x0 : p, qq = op === "atLeast" ? x1 : q;
                    sel.setAttribute("x", px(pp)); sel.setAttribute("width", Math.max(1, px(qq) - px(pp)));
                };
                const up = () => {
                    svg.removeEventListener("pointermove", move);
                    svg.removeEventListener("pointerup", up);
                    const p = Math.min(start, last), q = Math.max(start, last);
                    if (Math.abs(q - p) < span / 400) {
                        // A click: the side nearest the click moves there.
                        if (op === "atLeast") onRange(round(start), null);
                        else if (op === "atMost") onRange(null, round(start));
                        else onRange(lo !== null && lo !== undefined && Math.abs(start - lo) < Math.abs(start - (hi ?? x1)) ? round(start) : (lo ?? null),
                            lo !== null && lo !== undefined && Math.abs(start - lo) < Math.abs(start - (hi ?? x1)) ? (hi ?? null) : round(start));
                        return;
                    }
                    onRange(op === "atMost" ? null : round(p), op === "atLeast" ? null : round(q));
                };
                svg.addEventListener("pointermove", move);
                svg.addEventListener("pointerup", up);
                move(e);
            });
            return wrap;
        }

        return {
            set(group) { root = group; paint(); },
            get() { return root; },
            refresh(next) {
                summaries = next || summaries;
                if (live && live.update) live.update();
                if (live || floatOpen()) { held = true; return; }
                paint();
            },
            /** A picker the sheet opened over the editor (its variable picker) closed: what waited is drawn. */
            settle() { if (held && !floatOpen()) { held = false; paint(); } },
            /** The variables the rows read, for the counts within the parent. */
            variables() {
                const out = [];
                const walk = (g) => g.items.forEach((x) => {
                    if (x.kind === "group") { walk(x); return; }
                    const v = variableOf(x.leaf, ctx.gated());
                    if (v.type === "obs" && v.name) out.push({ obs: v.name, key: "obs:" + v.name });
                    else if (v.type === "marker") out.push(Object.assign({ marker: v.name, key: "marker:" + (v.layer || "X") + ":" + v.name },
                        v.layer ? { layer: v.layer } : {}));
                });
                walk(root);
                const seen = new Set();
                return out.filter((v) => !seen.has(v.key) && seen.add(v.key));
            },
        };
    }

    return { fromExpr, toExpr, asExpression, isExpression, leafKind, words, editor,
        __test: { operators, operatorOf, applyOperator, leafFor, variableOf, complete } };
})();
