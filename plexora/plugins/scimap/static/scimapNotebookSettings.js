// The notebook's settings, from its cog menu: what stands out on the page, and how BioCognia Intelligence works in it.
// The first are the ones Settings > General holds ("Notebook focus"), for every notebook; the limits and instructions
// are this notebook's own (scimapAssistant.js settingsForm). One Save writes both.
window.ScimapNotebookSettings = (function () {
    "use strict";
    const { h, button, iconButton } = window.ScimapDom;

    //: As Settings > General says them (templates/settings.html); the picture is which parts are lit: the tools, the
    //: three steps, the plot sidebar.
    const FOCUS = [
        ["spotlight", "Step spotlight", "The step you are in stands out. The default.", "00100"],
        ["quiet", "Quiet sidebars", "Both sidebars recede. Every step stays clear.", "01110"],
        ["follow", "Follow me", "The part you are using stands out.", "10000"],
        ["fold", "Folded sidebars", "Sidebars start as thin strips, so plots are larger.", "01110"],
        ["even", "Everything", "Nothing is dimmed.", "11111"],
    ];

    function picture(id, lit) {
        const part = (tag, k) => h(tag + (lit[k] === "1" ? ".is-lit" : ""));
        return h("span.sm-nbs-thumb" + (id === "fold" ? ".is-fold" : ""), { "aria-hidden": "true" },
            part("i", 0), h("b", null, part("u", 1), part("u", 2), part("u", 3)), part("i", 4));
    }

    async function save(patch) {
        const path = "/viewer_prefs";
        const answer = await fetch(typeof window.plexoraUrl === "function" ? window.plexoraUrl(path) : path,
            { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ notebook: patch }) });
        const said = await answer.json().catch(() => null);
        if (!answer.ok || !said || !said.success) throw new Error((said && said.error) || "The settings could not be saved.");
        return said.prefs.notebook;
    }

    /** `tab`: "focus" (the default) or "assistant". */
    function open(ws, tab) {
        const now = ws.focus.prefs;
        const a = ws.assistant;
        const form = a && !a.held && a.state && a.state.settings ? a.settingsForm() : null;

        const radios = FOCUS.map(([id, title, sub, lit]) => {
            const input = h("input", { type: "radio", name: "sm-nbs-focus", value: id, checked: now.focus === id || null });
            return { id, input, node: h("label.sm-nbs-card", null, picture(id, lit), h("span.sm-nbs-card-text", null, input,
                h("span", null, h("strong", null, title), h("small", null, sub)))) };
        });
        // What each switch does is on hover: no second line under it.
        const check = (on, title, tip) => {
            const input = h("input", { type: "checkbox", checked: on || null });
            return { input, node: h("label.sm-as-online", { "data-tooltip": tip }, input, h("span", null, h("strong", null, title))) };
        };
        const fold = check(now.ai_fold, "Fold both sidebars", "When you use it, in any mode. Open either one again anytime.");
        const message = check(now.ai_message, "Show the investigation message", "A short message in the center of the notebook when it starts.");

        const panes = { focus: h("section.sm-nbs-pane", { "aria-label": "Focus" },
            h("p.sm-nbs-scope", null, "What stands out while you work. For every notebook."),
            h("div.sm-nbs-cards", { role: "radiogroup", "aria-label": "Notebook focus" }, ...radios.map((r) => r.node))) };
        if (form) {
            panes.assistant = h("section.sm-nbs-pane", { "aria-label": "BioCognia Intelligence" },
                h("strong.sm-as-set-title", { "data-tooltip": "For every notebook" }, "While it works"), fold.node, message.node,
                h("div.sm-nbs-rule"), ...form.nodes);
        }
        // Both stand in one place, so the dialog keeps its height from tab to tab.
        const show = (id) => Object.entries(panes).forEach(([k, pane]) => {
            pane.classList.toggle("is-on", k === id);
            pane.toggleAttribute("inert", k !== id);
        });
        const first = panes[tab] ? tab : "focus";
        show(first);

        return ws.dialog((close) => {
            const said = h("span.sm-foot-note", { role: "status" });
            const keep = button("Save", { kind: "primary", onclick: async () => {
                const next = { focus: (radios.find((r) => r.input.checked) || radios[0]).id, ai_fold: fold.input.checked, ai_message: message.input.checked };
                keep.disabled = true;
                try {
                    if (Object.keys(next).some((k) => next[k] !== now[k])) ws.focus.set(await save(next));
                } catch (err) {
                    said.textContent = err.message;
                    keep.disabled = false;
                    return;
                }
                close();
                if (form) await a.configure(form.read());
            } });
            return [
                h("div.sm-dialog-head", null, h("h1", null, "Notebook settings"), iconButton("x", "Close", close)),
                form ? h("div.sm-nbs-tabs", null, window.ScimapUi.segmented({ label: "Settings", fit: true, value: first, onChange: show,
                    choices: [{ value: "focus", label: "Focus" }, { value: "assistant", label: "BioCognia Intelligence" }] }).node) : null,
                h("div.sm-dialog-body.sm-nbs-body", null, ...Object.values(panes)),
                h("div.sm-dialog-foot", null, said, button("Cancel", { onclick: close }), keep),
            ].filter(Boolean);
        }, { width: 640 });
    }

    return { open, FOCUS };
})();
