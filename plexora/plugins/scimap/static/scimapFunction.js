// A SCIMAP Pro function as a step (server/functionstep.py): which function, and
// its settings in the notebook's own form.
//
// The form is the one every step has (scimapCells.js `form`). `unfold` hands
// it the function's fields as if they were the tool's, and folds what it sets
// back into the step's `arguments`.
window.ScimapFunction = (function () {
    "use strict";
    const { h } = window.ScimapDom;

    /** `{cell, ctx}` for the form: the function's fields, columns and defaults in the places a tool has them. */
    function unfold(cell, ctx) {
        const fn = cell.function || { fields: [] };
        const own = ctx.tools.function;
        const params = cell.params || {};
        const values = Object.assign({}, params.arguments || {});
        const choices = Object.assign({}, cell.choices);
        const fields = [own.fields.find((f) => f.name === "function")];
        (fn.fields || []).forEach((f) => {
            if (f.choices && (f.kind === "column" || f.kind === "columns")) choices[f.name] = f.choices;
            fields.push(Object.assign({}, f, { group: f.more ? "advanced" : f.group, optional: !f.required }));
        });
        if (fn.key) fields.push(Object.assign({}, own.fields.find((f) => f.name === "label"), { group: "advanced" }));
        return {
            cell: Object.assign({}, cell, { params: Object.assign({}, values, { function: params.function, label: params.label }), choices,
                choice_defaults: Object.assign({}, cell.choice_defaults, fn.defaults) }),
            ctx: Object.assign({}, ctx, {
                unfolded: true,
                tools: Object.assign({}, ctx.tools, { function: Object.assign({}, own, { fields: fields.filter(Boolean) }) }),
                defaultLabel: () => fn.default_label || "",
                setParams: (id, changed, immediate, auto) => {
                    const out = {};
                    let args = false;
                    Object.entries(changed).forEach(([k, v]) => {
                        if (k === "function") { out.function = v; out.arguments = {}; }
                        else if (k === "label") out.label = v;
                        else { values[k] = v; args = true; }
                    });
                    if (args) out.arguments = Object.fromEntries(Object.entries(values).filter(([, v]) => v !== null && v !== undefined && v !== ""));
                    ctx.setParams(id, out, immediate, auto);
                },
            }),
        };
    }

    /** The step's tool as the page names it: a function step goes by its function. */
    function toolOf(cell, tools) {
        const tool = tools[cell.tool] || { name: cell.tool };
        const fn = cell.function;
        if (cell.named) return Object.assign({}, tool, { name: cell.named });   // a Custom plot goes by its title
        return fn && fn.key ? Object.assign({}, tool, { name: fn.name, summary: fn.summary || tool.summary, fields: fn.fields || [] }) : tool;
    }

    let listed = null;   // {id, functions}

    async function functions(notebook) {
        if (!listed || listed.id !== notebook) listed = { id: notebook, functions: (await window.ScimapApi.otherFunctions(notebook)).functions };
        return listed.functions;
    }

    /** The function's own picker, searched by what it does as well as by name; under it, what it is for. */
    function pick(field, cell, ctx, value, choose) {
        const U = window.ScimapUi;
        const fn = cell.function || {};
        const node = U.field({ label: field.label, onOpen: async (anchor) => {
            let all;
            try {
                all = await functions(ctx.nb.id);
            } catch (err) { ctx.refusal(err, { cell: cell.id }); return; }
            U.pickList(anchor, { title: "Function", noun: "functions", search: true, value,
                items: all.map((f) => ({ value: f.key, label: f.name, find: f.find + " " + f.summary, aside: f.tests ? "tests groups" : null, tip: f.summary })),
                onChange: (v) => { U.close(); if (v && v !== value) choose(v); } });
        } });
        node.set(value ? fn.name || value : "Choose a function");
        node.node.classList.add("sm-form-pick");
        const said = fn.refused ? h("span.sm-form-help.is-bad", { role: "alert" }, fn.refused)
            : fn.summary ? h("p.sm-fn-about", null, fn.summary, h("span", null, fn.tests ? "Tests between samples." : "Describes these cells; it tests nothing between samples."))
                : null;
        return said ? [node.node, said] : node.node;
    }

    return { unfold, pick, toolOf };
})();
