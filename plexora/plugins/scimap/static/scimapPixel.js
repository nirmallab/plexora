// A spatial step's "Set pixel size", in place (owner, 2026-12-06): a small popover under the note's button, in
// the notebook's one floating layer (ScimapUi.float), instead of a trip to Prepare's Columns step.
//
// One µm-per-pixel field applies to every image the step asked about; "Set per image" lists each one, its
// field blank until typed (a blank one uses the value above). Save goes through the same server path as
// the Columns step (`API.editProject`: the same check of the number, the same project record), so the ask
// goes and each done step that measured a length says Data changed. Enter saves; Escape closes (the layer's).
window.ScimapPixel = (function () {
    "use strict";

    const { h, icon, button } = window.ScimapDom;
    const API = window.ScimapApi;
    const HINT = "Often 0.325 at 20×, 0.65 at 10×.";

    /** A positive number from a field's text ("0,325" too), or null. */
    function parse(text) {
        const v = Number(String(text == null ? "" : text).trim().replace(",", "."));
        return String(text || "").trim() && Number.isFinite(v) && v > 0 ? v : null;
    }

    /** "0.325" as typed, never "0.32499999". */
    function shown(v) { return String(Number(v.toPrecision(6))); }

    /** What the step's cell carries (server/units.py `ask_projects`), or null when it carries nothing to set. */
    function asked(cell) {
        const set = (cell && cell.pixel_set) || {};
        const projects = (set.projects || []).filter((p) => p && p.project);
        if (!projects.length) return null;
        const images = projects.reduce((n, p) => n + Math.max(1, (p.images || []).length), 0);
        return { projects, images, known: set.known || null };
    }

    /** `{value: [project, ...]}` from the fields, or a reason. */
    function plan(main, rows, perImage) {
        const all = parse(main.value);
        const out = new Map();
        for (const r of rows) {
            const own = perImage ? r.input.value.trim() : "";
            const v = own ? parse(own) : all;
            if (own && v === null) return { error: "A number of µm per pixel.", focus: r.input };
            if (v === null) continue;
            const key = shown(v);
            if (!out.has(key)) out.set(key, []);
            out.get(key).push(r.project);
        }
        if (!out.size) return { error: "A number of µm per pixel.", focus: main };
        return { groups: out };
    }

    /** Open the popover under `anchor`; a second press closes it. */
    function open(anchor, cell, ctx) {
        const ask = asked(cell);
        const ui = window.ScimapUi;
        const Kit = window.ScimapKit;
        const ws = ctx && ctx.ws;
        if (!ask || !ui || !Kit || !ws) { if (ws && ws.openSetup) ws.openSetup("columns"); return null; }

        const main = Kit.input({ value: ask.known ? shown(ask.known) : "", placeholder: "0.325",
            label: "Pixel size, µm per pixel", className: "is-num" });
        main.input.inputMode = "decimal";
        const many = ask.projects.length > 1;
        const rows = ask.projects.map((p) => {
            const f = Kit.input({ placeholder: main.input.value || "", label: "Pixel size of " + p.project, className: "is-num" });
            f.input.inputMode = "decimal";
            const imgs = p.images || [];
            const said = imgs.length > 1 || (imgs[0] && imgs[0] !== p.project) ? imgs.join(", ") : null;
            const node = h("div.sm-px-row", null,
                h("span.sm-px-name", { "data-tooltip": said }, p.project), f.node, h("span.sm-px-unit", null, "µm"));
            return { project: p.project, input: f.input, node };
        });
        // The rows' placeholders follow the field above: a blank row uses that value.
        main.input.addEventListener("input", () => rows.forEach((r) => { r.input.placeholder = main.input.value.trim(); }));

        let perImage = false;
        const list = h("div.sm-px-list", { hidden: true }, rows.map((r) => r.node));
        const chev = h("span.sm-px-chev", null, icon("chevR", "xs"));
        const expand = many ? h("button.sm-ui-link.is-quiet.sm-px-expand", { type: "button", "aria-expanded": "false",
            onclick: () => {
                perImage = !perImage;
                list.hidden = !perImage;
                expand.setAttribute("aria-expanded", String(perImage));
                expand.classList.toggle("is-open", perImage);
                scope.textContent = perImage ? "Blank rows use the value above" : allWords;
                if (opened) opened.place();
                if (perImage && rows[0]) rows[0].input.focus({ preventScroll: true });
            } }, chev, h("span", null, "Set per image")) : null;
        const allWords = many ? "Apply to all " + ask.images + " images" : "For " + ask.projects[0].project;
        const scope = h("span.sm-px-scope", null, allWords);
        const error = h("div.sm-px-error", { role: "alert", hidden: true });
        const save = button("Save", { kind: "primary", class: "sm-btn-sm" });
        const cancel = button("Cancel", { class: "sm-btn-sm", onclick: () => ui.close(true) });
        const more = h("button.sm-ui-link.is-quiet.sm-px-more", { type: "button",
            onclick: () => { ui.close(); ws.openSetup("columns"); } }, "More in data settings");

        const say = (text, focus) => {
            error.textContent = text || "";
            error.hidden = !text;
            if (focus) focus.focus({ preventScroll: true });
            if (opened) opened.place();
        };
        let busy = false;
        async function commit() {
            if (busy) return;
            const p = plan(main.input, rows, perImage);
            if (p.error) { say(p.error, p.focus); return; }
            busy = true;
            say("");
            save.disabled = true;
            save.querySelector("span").textContent = "Saving…";
            node.classList.add("is-busy");
            try {
                const id = ws.notebookId || (ctx.nb && ctx.nb.id);
                let answer = null;
                for (const [value, projects] of p.groups) {
                    answer = await API.editProject(id, projects[0], { pixel_size: value, projects });
                }
                ui.close();
                if (answer && answer.view) ws.apply(answer.view);
                const values = [...p.groups.keys()];
                const images = [...p.groups.values()].flat()
                    .reduce((n, name) => n + Math.max(1, ((ask.projects.find((x) => x.project === name) || {}).images || []).length), 0);
                ws.toast(values.length === 1 ? "Pixel size set: " + values[0] + " µm/px" : "Pixel sizes set for " + images + " images");
            } catch (err) {
                busy = false;
                save.disabled = false;
                save.querySelector("span").textContent = "Save";
                node.classList.remove("is-busy");
                say((err && err.message) || String(err));
            }
        }
        save.addEventListener("click", commit);

        const node = h("div.sm-px-pop", { role: "dialog", "aria-label": "Pixel size",
            onkeydown: (e) => {
                if (e.key !== "Enter" || e.isComposing) return;
                if (e.target && e.target.tagName === "BUTTON") return; // a focused button presses itself
                e.preventDefault();
                commit();
            } },
        h("div.sm-px-head", null, h("strong", null, "Pixel size")),
        h("div.sm-px-main", null, main.node, h("span.sm-px-unit", null, "µm per pixel")),
        h("div.sm-px-hint", null, HINT),
        h("div.sm-px-scope-row", null, scope, expand),
        list, error,
        h("div.sm-px-foot", null, more, h("span.sm-spacer"), cancel, save));

        const opened = ui.float(anchor, node, { width: 320, align: "end", maxHeight: 440 });
        if (!opened) return null;
        setTimeout(() => { main.input.focus({ preventScroll: true }); main.input.select(); }, 0);
        return opened;
    }

    return { open, parse, plan, asked };
})();
