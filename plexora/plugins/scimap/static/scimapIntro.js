// A guided step's introduction: what it does, why it matters, what to do.
//
// Shown once per notebook and person, the first time a step of the guided
// analysis is opened, and again from the step's menu ("About this step").
// The words are the guide's own (each module's `intro:` block in
// guides/modules/*.yaml, filled for the data on the server), so the notebook
// and the coach card never disagree about what a step is for. Which intros
// were seen is a convenience of this browser: kept in localStorage, and a
// private window simply shows them again.
window.ScimapIntro = (function () {
    "use strict";
    const { h, icon, button, iconButton } = window.ScimapDom;

    function key(ws) {
        return "plexora.scimap.intro." + (ws && ws.notebookId ? ws.notebookId : "");
    }

    function read(ws) {
        try {
            const raw = window.localStorage.getItem(key(ws));
            const list = raw ? JSON.parse(raw) : [];
            return new Set(Array.isArray(list) ? list : []);
        } catch (err) {
            return new Set();
        }
    }

    function seen(ws, stageId) {
        return read(ws).has(stageId);
    }

    function markSeen(ws, stageId) {
        try {
            const set = read(ws);
            set.add(stageId);
            window.localStorage.setItem(key(ws), JSON.stringify(Array.from(set)));
        } catch (err) { /* a private window shows it again next time */ }
    }

    /** The intro's three parts, falling back to the stage's own summary. */
    function parts(stage) {
        const intro = stage.intro || {};
        return [
            ["What it does", "info", intro.what || stage.summary || ""],
            ["Why it matters", "compass", intro.why || ""],
            ["What to do", "arrowR", intro.how || ""],
        ].filter(([, , text]) => text);
    }

    /**
     * The intro dialog for `stage` (a workflow stage from the view). Resolves
     * true when the person goes on to the step, false when they close it.
     */
    function open(ws, stage, options) {
        const o = options || {};
        const wf = (ws.view && ws.view.workflow) || {};
        const total = (wf.stages || []).length;
        markSeen(ws, stage.id);
        return new Promise((resolve) => {
            let settled = false;
            const finish = (value) => { if (!settled) { settled = true; resolve(value); } };
            ws.dialog((close) => {
                const go = o.reopened ? button("Close", { kind: "primary", onclick: () => { finish(false); close(); } })
                    : button(o.cta || "Start this step", { kind: "primary", icon: "arrowR",
                        onclick: () => { finish(true); close(); } });
                go.setAttribute("data-autofocus", "");
                return [
                h("div.sm-dialog-head.sm-intro-head", null,
                    h("div", null,
                        h("span.sm-intro-kicker", null, "Step " + stage.index + (total ? " of " + total : "") +
                            (stage.optional ? " · optional" : "")),
                        h("h1", null, stage.title)),
                    iconButton("x", "Close", () => { finish(false); close(); })),
                h("div.sm-dialog-body.sm-intro-body", null,
                    parts(stage).map(([title, glyph, text]) => h("section.sm-intro-part", null,
                        h("span.sm-intro-glyph", { "aria-hidden": "true" }, icon(glyph, "sm")),
                        h("div", null, h("strong", null, title), h("p", null, text))))),
                h("div.sm-dialog-foot.sm-intro-foot", null,
                    h("span.sm-foot-note", null, o.reopened ? "" : "Read it again any time: step menu, About this step."),
                    go),
                ];
            }, { width: 520, onClose: () => finish(false) });
        });
    }

    /** Open the intro when it was never seen here; resolves whether to go on. */
    function maybe(ws, stage, options) {
        if (!stage || seen(ws, stage.id) || (!stage.intro && !stage.summary)) return Promise.resolve(true);
        return open(ws, stage, options).then((go) => go);
    }

    return { open, maybe, seen, markSeen };
})();
