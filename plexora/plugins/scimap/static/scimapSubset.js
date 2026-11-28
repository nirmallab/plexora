// Subset: keep the cells that meet a set of conditions, as data of their own.
//
// One row per condition: a category column keeps the values ticked, a number
// column a range. Every row must hold. The count beside the name is Scimap
// Pro's own (tl.subset(countOnly=True)), asked again as the rows change.
// The run makes a data object the notebook's steps can be switched onto
// (the chip in each step's head), and Save data offers to keep it.
window.ScimapSubset = (function () {
    "use strict";

    const { h, icon, button, iconButton, n } = window.ScimapDom;
    const UI = () => window.ScimapUi;

    function base() {
        const r = document.getElementById("sm_workspace");
        return ((r && r.dataset.base) || "/plugins/scimap").replace(/\/$/, "");
    }

    async function post(path, body) {
        const response = await fetch(base() + path, { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body || {}) });
        let answer = null;
        try { answer = await response.json(); } catch (err) { answer = null; }
        if (!response.ok || !answer || answer.success === false) {
            throw new Error((answer && answer.message) || ("The server answered " + response.status));
        }
        return answer;
    }

    function nbPath(ctx, rest) {
        return "/api/notebooks/" + encodeURIComponent(ctx.nb.id) + rest;
    }

    /** `{count, of}` the conditions keep, from the server. */
    function count(ctx, cellId, where) {
        return post(nbPath(ctx, "/subset/count"), { cell: cellId, where });
    }

    function columns(ctx) {
        const skip = new Set([ctx.work.x_column, ctx.work.y_column].filter(Boolean));
        return (ctx.work.columns || []).filter((c) => !skip.has(c.name) && (c.kind === "category" || c.kind === "number"));
    }

    function rowsOf(where) {
        return Object.entries(where || {}).map(([column, rule]) => ({ column, rule }));
    }

    function whereOf(rows) {
        const out = {};
        rows.forEach((r) => { if (r.column) out[r.column] = r.rule; });
        return out;
    }

    function form(cell, ctx) {
        const params = cell.params || {};
        const local = ctx.local(cell.id);
        if (!local.rows) local.rows = rowsOf(params.where);
        if (!local.rows.length) local.rows.push({ column: null, rule: [] });
        const kinds = Object.fromEntries(columns(ctx).map((c) => [c.name, c.kind]));
        const wrap = h("div.sm-subset", { "data-guide": "subset.form" });
        const list = h("div.sm-subset-rows", { role: "group", "aria-label": "Conditions" });
        const tally = h("span.sm-subset-count", { role: "status" }, "");
        let timer = null;

        function save() {
            const where = whereOf(local.rows);
            ctx.setParams(cell.id, { where });
            clearTimeout(timer);
            if (!Object.keys(where).length) { tally.textContent = ""; return; }
            tally.textContent = "Counting…";
            timer = setTimeout(() => {
                count(ctx, cell.id, where).then((a) => {
                    tally.textContent = n(a.count) + " of " + n(a.of) + " cells";
                    tally.classList.toggle("is-empty", !a.count);
                }).catch((err) => { tally.textContent = err.message; });
            }, 350);
        }

        function valuesButton(row) {
            const chosen = Array.isArray(row.rule) ? row.rule : (row.rule && row.rule.not) || [];
            const exclude = row.rule && !Array.isArray(row.rule) && row.rule.not;
            const text = chosen.length ? (exclude ? "Not " : "") + chosen.slice(0, 3).join(", ") +
                (chosen.length > 3 ? " and " + (chosen.length - 3) + " more" : "") : "Choose values";
            return h("button.sm-ui-field", { type: "button", "aria-label": "Values to keep",
                onclick: (e) => {
                    const anchor = e.currentTarget;
                    ctx.column(row.column).then((summary) => {
                        const items = (summary.groups || []).map((g) => ({ value: String(g.id), label: String(g.id) + " · " + n(g.count) }));
                        UI().pickList(anchor, { title: row.column, noun: "values", multiple: true, allowEmpty: true,
                            items, value: chosen.map(String),
                            onChange: (value) => { row.rule = exclude ? { not: value } : value; paint(); save(); } });
                    }).catch((err) => ctx.toast(err.message));
                } }, h("span.sm-ui-field-text", null, text), h("span.sm-ui-field-chev", null, icon("chevD", "xs")));
        }

        function rangeInputs(row) {
            const rule = (row.rule && !Array.isArray(row.rule)) ? row.rule : {};
            const input = (key, placeholder) => h("input.sm-input.sm-subset-num", { type: "number", step: "any",
                value: rule[key] !== undefined ? rule[key] : "", placeholder, "aria-label": placeholder,
                onchange: (e) => {
                    const next = Object.assign({}, rule);
                    if (e.target.value === "") delete next[key]; else next[key] = Number(e.target.value);
                    row.rule = next;
                    save();
                } });
            return h("span.sm-subset-range", null, input("min", "From"), h("span", null, "to"), input("max", "To"));
        }

        function paint() {
            list.innerHTML = "";
            local.rows.forEach((row, i) => {
                const picker = h("select.sm-select", { "aria-label": "Column", onchange: (e) => {
                    row.column = e.target.value || null;
                    row.rule = kinds[row.column] === "number" ? {} : [];
                    paint(); save();
                } }, h("option", { value: "" }, "Choose a column"),
                columns(ctx).map((c) => h("option", { value: c.name, selected: c.name === row.column || null }, c.name)));
                const mode = row.column && kinds[row.column] === "category" ? UI().segmented({ label: "Keep or leave out",
                    choices: [{ value: "keep", label: "Keep" }, { value: "drop", label: "Leave out" }],
                    value: row.rule && !Array.isArray(row.rule) && row.rule.not ? "drop" : "keep",
                    onChange: (v) => {
                        const values = Array.isArray(row.rule) ? row.rule : (row.rule && row.rule.not) || [];
                        row.rule = v === "drop" ? { not: values } : values;
                        paint(); save();
                    } }).node : null;
                const what = !row.column ? null : kinds[row.column] === "number" ? rangeInputs(row) : valuesButton(row);
                list.append(h("div.sm-subset-row", null, h("span.sm-subset-and", null, i ? "and" : "Where"),
                    picker, mode, what,
                    iconButton("x", "Remove this condition", () => {
                        local.rows.splice(i, 1);
                        if (!local.rows.length) local.rows.push({ column: null, rule: [] });
                        paint(); save();
                    })));
            });
        }
        paint();
        const name = h("input.sm-input", { type: "text", value: params.name || "", placeholder: "Subset",
            "aria-label": "Name of the subset", onchange: (e) => ctx.setParams(cell.id, { name: e.target.value.trim() || null }) });
        wrap.append(h("div.sm-form-label", null, "Keep the cells"), list,
            button("Add a condition", { class: "sm-btn-sm", icon: "plus",
                onclick: () => { local.rows.push({ column: null, rule: [] }); paint(); } }),
            h("div.sm-form-label", null, "Name"), h("div.sm-subset-name", null, name, tally),
            h("p.sm-form-hint", null, "The subset is new data for the steps that follow; nothing is deleted. " +
                "It stays in the notebook's folder until you save it with Save data."),
            h("div.sm-form-actions", null, button(cell.run ? "Make it again" : "Make the subset", {
                class: "sm-btn-primary", icon: "play", onclick: () => ctx.run(cell.id) })));
        if (Object.keys(whereOf(local.rows)).length) save();
        return wrap;
    }

    /** A done Subset step: what it kept, and the way onto it. */
    function done(cell, ctx) {
        const made = ((cell.run || {}).effective || {}).data || {};
        const entry = (ctx.view.data || []).find((d) => d.id === made.id) || {};
        const later = ctx.nb.cells.slice(ctx.index(cell.id)).filter((c) => c.tool !== "prepare" && c.data_id !== made.id);
        return h("div.sm-subset-done", null,
            h("div.sm-headline", null,
                h("p.sm-unit", null, h("strong", null, entry.name || made.name || "Subset"),
                    entry.n_cells !== undefined && entry.n_cells !== null ? " · " + n(entry.n_cells) + " cells" : "",
                    entry.saved ? " · saved" : " · in the notebook's folder until you save it")),
            h("div.sm-form-actions", null,
                later.length ? button("Use it in the " + later.length + " step" + (later.length === 1 ? "" : "s") + " below", {
                    class: "sm-btn-sm", icon: "swap",
                    onclick: () => Promise.all(later.map((c) => ctx.op({ op: "set_data", id: c.id, data_id: made.id }, { quiet: true })))
                        .then(() => ctx.refreshView()) }) : null,
                button("Save data…", { class: "sm-btn-sm", icon: "save", onclick: () => ctx.saveData() })));
    }

    return { form, done, count };
})();
