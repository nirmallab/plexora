// One way to show a refusal, wherever it surfaces.
//
// The server answers every refusal with the same shape (server/errors.py):
// `{error, title, message, detail, action?: {label, kind, target}}`, and a
// failed run stores the same fields on the step (`cell.run.error`). This file
// draws that shape for the page, a dialog or a step, and routes the action to
// the place that fixes it: `data_settings` opens Edit data settings,
// `workflow` switches to Custom analysis, `licence` the licence dialog. A kind
// this page does not know draws no button rather than a dead one.
window.ScimapError = (function () {
    "use strict";
    const { h, icon, button } = window.ScimapDom;

    //: The heading when the server sent none (an older answer, a network error).
    const TITLES = {
        invalid_input: "That setting cannot be used",
        too_few_samples: "Too few samples to test",
        precondition_missing: "Something this step needs is missing",
        not_available: "Needs a newer SCIMAP Pro",
        unknown_image: "The image names do not match the data",
        image_unresolved: "Choose which image this is",
        non_finite_values: "The values hold missing or infinite numbers",
        validation_blocked: "Prepare found a problem this step cannot work around",
        not_enough_memory: "Not enough memory",
        license_required: "Needs a SCIMAP Pro license",
        conflict: "Someone else changed it first",
        busy: "The data is busy",
        file_unavailable: "The file cannot be opened",
        workflow_locked: "Not open yet in the guided analysis",
        not_installed: "SCIMAP Pro is not installed",
        interrupted: "The run was interrupted",
        internal_error: "Something went wrong",
    };

    /** Any error (a refusal, a stored run error, a plain Error) as `{code, title, message, detail, action}`. */
    function normalize(err) {
        const e = err || {};
        const body = e.body || {};
        const code = e.code || body.error || "internal_error";
        const message = e.message || body.message || "";
        const title = e.title || body.title || TITLES[code] || (e.status ? TITLES.internal_error : "");
        return { code, title, message: message === title ? "" : message, detail: e.detail || body.detail || {}, cell: e.cell || null,
            action: e.action || body.action || null };
    }

    /** Send the person where the action points. Returns false for a kind the page does not know. */
    function act(action, ws, err) {
        if (!action || !ws) return false;
        const kind = action.kind;
        const target = action.target;
        if (kind === "data_settings" && ws.openDataSettings) { ws.openDataSettings(target); return true; }
        if (kind === "workflow" && ws.chooseMode) { ws.chooseMode(target === "guided" ? "guided" : "custom"); return true; }
        if ((kind === "licence" || kind === "license") && ws.licenceDialog) { ws.licenceDialog(); return true; }
        if ((kind === "prepare" || kind === "setup") && ws.openSetup) { ws.openSetup(target || "review"); return true; }
        if (kind === "viewer" && ws.openViewer) { ws.openViewer(); return true; }
        if ((kind === "tool" || kind === "step") && target && ws.pickTool) { ws.pickTool(target, { stage: false }); return true; }
        // BEGINNER-R5-06: "Show composition per image by condition" switches the Composition step already there to
        // its By sample column view on that column; only with none is a step added (and run).
        const by = err && err.detail && err.detail.reason === "too_few_samples" ? err.detail.by : null;
        if (kind === "add_step" && target === "composition" && by && ws.showStepView) {
            ws.showStepView(target, "grouped", { groupby: by });
            return true;
        }
        if (kind === "add_step" && target && ws.addTool) { ws.addTool(target, action.params || {}); return true; }
        if (kind === "stage" && target && window.ScimapWorkflow) { window.ScimapWorkflow.open(ws, target); return true; }
        if (kind === "link_image" && window.ScimapWorkflow) { window.ScimapWorkflow.linkImage(ws, target); return true; }
        if (kind === "url" && target) { window.open(target, "_blank", "noopener"); return true; }
        // QA-R5-09: Prepare again with the settings the refusal names ("Leave the 308 cells out").
        if (kind === "prepare_params" && ws.setParams && ws.run && ws.view) {
            const prep = (ws.view.notebook.cells || []).find((c) => c.tool === "prepare");
            if (!prep) return false;
            ws.setParams(prep.id, action.params || {}, true);
            Promise.resolve(ws.flush && ws.flush()).then(() => ws.run(prep.id));
            return true;
        }
        // The refused step again with the setting the refusal names ("Compare without pMMR, no recurrence").
        if (kind === "step_params" && err && err.cell && ws.setParams && ws.run) {
            ws.setParams(err.cell, action.params || {}, true);
            Promise.resolve(ws.flush && ws.flush()).then(() => ws.run(err.cell));
            return true;
        }
        return false;
    }

    function known(action) {
        return Boolean(action && ["data_settings", "workflow", "licence", "license", "prepare", "setup", "viewer",
            "tool", "step", "stage", "link_image", "url", "prepare_params", "step_params", "add_step"].includes(action.kind));
    }

    /**
     * The refusal, drawn. `where` is "page", "dialog" or "step" (the spacing
     * and the frame differ; the parts do not).
     *
     *   retry   a function: a Retry button (primary unless the action leads)
     *   extra   more buttons for the actions row
     *   note    a quiet line after the buttons ("Nothing was written.")
     *   onAct   called after the action button routed (a dialog closes)
     */
    function node(err, options) {
        const o = options || {};
        const e = normalize(err);
        const where = o.where || "step";
        const local = { open: false };
        const reference = e.detail && e.detail.reference;
        const trace = e.detail && (e.detail.traceback || e.detail.raised);
        const details = trace ? h("pre.sm-details.sm-err-trace", { hidden: true }, String(trace)) : null;
        const fold = trace ? h("button.sm-err-more", { type: "button", "aria-expanded": "false",
            onclick: () => {
                local.open = !local.open;
                details.hidden = !local.open;
                fold.setAttribute("aria-expanded", String(local.open));
            } }, icon("chevR", "xs"), h("span", null, "Details")) : null;
        const actions = [];
        const routed = known(e.action) && o.ws;
        if (routed) {
            // `quietAction`: the step's footer holds the primary (Retry), so this way forward is not a second one.
            actions.push(button(e.action.label || "Fix it", { kind: o.retry || o.quietAction ? null : "primary",
                icon: e.action.kind === "data_settings" ? "sliders" : e.action.kind === "workflow" ? "swap" : null,
                onclick: () => { act(e.action, o.ws, e); if (o.onAct) o.onAct(); } }));
        }
        if (o.retry) actions.unshift(button(o.retryLabel || "Retry", { kind: "primary", icon: "refresh", onclick: o.retry }));
        (o.extra || []).forEach((b) => { if (b) actions.push(b); });
        return h("div.sm-err.is-" + where, { role: where === "page" ? "alert" : "status" },
            h("span.sm-err-icon", { "aria-hidden": "true" }, icon("warning", "sm")),
            h("div.sm-err-text", null,
                e.title ? h("strong.sm-err-title", null, e.title) : null,
                e.message ? h("p.sm-err-message", null, e.message) : null,
                reference ? h("span.sm-err-ref", null, "Reference " + reference) : null,
                fold, details,
                actions.length || o.note ? h("div.sm-err-actions", null, actions,
                    o.note ? h("span.sm-err-note", null, o.note) : null) : null));
    }

    /** The refusal in a small dialog of its own, with Close. */
    function dialog(ws, err, options) {
        const o = options || {};
        if (!ws || !ws.dialog) return null;
        return ws.dialog((close) => [
            h("div.sm-dialog-body.sm-err-dialog", null, node(err, Object.assign({}, o, { ws, where: "dialog", onAct: close }))),
            h("div.sm-dialog-foot", null, button(o.closeLabel || "Close", { onclick: close })),
        ], { width: o.width || 460, alert: true });
    }

    return { normalize, act, known, node, dialog, TITLES };
})();
