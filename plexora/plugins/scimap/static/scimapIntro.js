// A guided step's introduction: what it does, why it matters, what to do.
//
// Shown once per notebook and person, the first time a step of the guided
// analysis is opened, and again from the step's menu ("Guide", or "About this step" where no video covers it).
// The words are the guide's own (each module's `intro:` block in
// guides/modules/*.yaml, filled for the data on the server), so the notebook
// and the coach card never disagree about what a step is for. Which intros
// were read is kept with the notebook on the server (`view.workflow.
// intros_seen`, `POST .../intros`), so a reopen, a second tab or another
// browser does not show one again. Lists an earlier version kept in this
// browser's localStorage are sent up once and then removed.
window.ScimapIntro = (function () {
    "use strict";
    const { h, icon, button, iconButton } = window.ScimapDom;

    function legacyKey(ws) {
        return "plexora.scimap.intro." + (ws && ws.notebookId ? ws.notebookId : "");
    }

    /** Stages marked here and not yet in a view from the server. */
    const pending = new Set();

    function listed(ws) {
        const wf = (ws && ws.view && ws.view.workflow) || {};
        return Array.isArray(wf.intros_seen) ? wf.intros_seen : [];
    }

    function send(ws, stages) {
        if (!ws || !ws.notebookId || !stages.length) return Promise.resolve(null);
        return window.ScimapApi.introsSeen(ws.notebookId, stages).then((answer) => {
            const wf = ws.view && ws.view.workflow;
            if (wf && answer && Array.isArray(answer.seen)) wf.intros_seen = answer.seen;
            return answer;
        }).catch(() => null); // shown again next time; never an error
    }

    /** An earlier version's per-browser list, moved to the notebook once. */
    function migrate(ws) {
        let list = [];
        try {
            const raw = window.localStorage.getItem(legacyKey(ws));
            list = raw ? JSON.parse(raw) : [];
        } catch (err) { return; }
        if (!Array.isArray(list) || !list.length) return;
        list.forEach((s) => pending.add(ws.notebookId + ":" + s));
        send(ws, list.filter((s) => typeof s === "string")).then((answer) => {
            if (!answer) return;
            try { window.localStorage.removeItem(legacyKey(ws)); } catch (err) { /* kept; sent again */ }
        });
    }

    function seen(ws, stageId) {
        migrate(ws);
        return listed(ws).includes(stageId) || pending.has((ws && ws.notebookId) + ":" + stageId);
    }

    function markSeen(ws, stageId) {
        if (seen(ws, stageId)) return;
        pending.add((ws && ws.notebookId) + ":" + stageId);
        send(ws, [stageId]);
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
                    h("span.sm-foot-note", null, o.reopened ? "" : "Read it again any time: step menu, "
                        + (window.ScimapGuide && window.ScimapGuide.covered(stage.tool) ? "Guide." : "About this step.")),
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
