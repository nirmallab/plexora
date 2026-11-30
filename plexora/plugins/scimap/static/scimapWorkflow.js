// Guided or Custom analysis: the notebook's side of server/workflow.py.
//
// The server derives every stage's status from the guide's own definition on
// each view (`view.workflow`), so this file only draws it and sends what the
// person decided (`POST .../workflow`): the mode, a skip, a choice of branch.
//
//   * A new notebook asks first: a chooser in the middle of the page that only
//     a choice closes.
//   * In Guided mode the left sidebar is the numbered list of steps, with a
//     progress ring, each step's status, a picker on the stage that branches,
//     and "Switch to Custom analysis" at its foot. Once the analysis is
//     complete the list folds above the usual tool list.
//   * Each guided step ends on "Next: Step 5: Name the clusters" and Skip.
//   * A tool that opens later answers `workflow_locked`; the refusal says at
//     which step and offers Custom analysis.
//
// The coach card (scimapGuide.js) stays what it was: an optional teaching
// layer over whichever step is open.
window.ScimapWorkflow = (function () {
    "use strict";
    const { h, icon, button, iconButton } = window.ScimapDom;
    const API = () => window.ScimapApi;
    const FOLD_KEY = "plexora.scimap.workflowFold";

    function wf(ws) {
        return (ws && ws.view && ws.view.workflow) || {};
    }

    /** Guided, and not yet finished: the step list replaces the tool list. */
    function guiding(ws) {
        const w = wf(ws);
        return w.mode === "guided" && Array.isArray(w.stages) && w.stages.length > 0;
    }

    function active(ws) {
        const w = wf(ws);
        return guiding(ws) && w.status !== "completed" && !w.complete;
    }

    function stages(ws) {
        return wf(ws).stages || [];
    }

    function stage(ws, id) {
        return stages(ws).find((s) => s.id === id) || null;
    }

    function toolsOf(st) {
        if (st.choose) return st.choose.options.map((o) => o.tool).filter(Boolean);
        return st.tool ? [st.tool] : [];
    }

    /** The stage a step belongs to: the one listing it, else the one of its tool. */
    function stageOf(ws, cell) {
        if (!cell || !guiding(ws)) return null;
        const list = stages(ws);
        return list.find((s) => (s.cells || []).includes(cell.id)) ||
            list.find((s) => toolsOf(s).includes(cell.tool)) || null;
    }

    /** Whether adding `toolId` now would be refused (so a suggestion is not offered). */
    function locked(ws, toolId) {
        if (!active(ws) || ["regions", "subset", "prepare"].includes(toolId)) return false;
        const owner = stages(ws).find((s) => toolsOf(s).includes(toolId));
        if (!owner) return true;
        return owner.status === "locked";
    }

    // -- events ----------------------------------------------------------------

    async function send(ws, ops) {
        const answer = await API().workflow(ws.notebookId, ops);
        ws.apply(answer.view);
        return answer.view;
    }

    async function chooseMode(ws, mode) {
        try {
            await send(ws, [{ op: "choose_mode", mode }]);
        } catch (err) {
            // Asked from the Guided or Custom dialog: the answer is a dialog too.
            window.ScimapError.dialog(ws, err);
            return false;
        }
        if (mode === "guided") {
            const w = wf(ws);
            const cur = stage(ws, w.current) || stages(ws)[0];
            if (cur) open(ws, cur.id, { fromChooser: true });
        } else {
            ws.toast("Custom analysis: every tool is open. Your steps and results are kept.");
        }
        return true;
    }

    // -- the chooser -------------------------------------------------------------

    /** The question a new notebook opens on. Nothing but a choice closes it. */
    function chooser(ws) {
        if (ws._chooserOpen) return;
        ws._chooserOpen = true;
        const card = (mode, glyph, title, tag, text, points) => h("button.sm-mode-card" + (tag ? ".is-recommended" : ""), {
            type: "button", "data-mode": mode,
            onclick: async (e) => {
                const cards = e.currentTarget.closest(".sm-mode-cards");
                cards.querySelectorAll("button").forEach((b) => { b.disabled = true; });
                e.currentTarget.classList.add("is-busy");
                const ok = await chooseMode(ws, mode);
                if (ok) { ws._chooserOpen = false; closeIt(); } else cards.querySelectorAll("button").forEach((b) => { b.disabled = false; });
            } },
        h("span.sm-mode-glyph", { "aria-hidden": "true" }, icon(glyph)),
        h("span.sm-mode-head", null, h("strong", null, title), tag ? h("span.sm-mode-tag", null, tag) : null),
        h("span.sm-mode-text", null, text),
        h("ul.sm-mode-points", null, points.map((p) => h("li", null, icon("check", "xs"), h("span", null, p)))));
        let closeIt = () => {};
        closeIt = ws.dialog((close) => [
            h("div.sm-dialog-head.sm-mode-head-row", null, h("div", null,
                h("h1", null, "How would you like to work?"),
                h("p", null, "Choose how this notebook leads you. You can switch from guided to custom at any time; nothing is lost."))),
            h("div.sm-dialog-body", null, h("div.sm-mode-cards", null,
                card("guided", "compass", "Guided analysis", "Recommended for beginners",
                    "One step at a time, in a sensible order.",
                    ["Each step says what it does and why", "The next step opens when you are ready", "Skip a step you do not need"]),
                card("custom", "grid", "Custom analysis", null,
                    "Every tool is open from the start.",
                    ["Add the steps you want, in any order", "For people who know the analysis", "The coach card is still there if you want it"]))),
            h("div.sm-mode-foot", null, icon("info", "xs"), h("span", null, "Prepare the data is the first step either way.")),
        ], { width: 640, dismissable: false, onClose: () => { ws._chooserOpen = false; } });
    }

    // -- opening a stage -----------------------------------------------------------

    function pointerStage(ws) {
        return stage(ws, wf(ws).current);
    }

    /** Add or focus the step of `stageId`, after its intro the first time. */
    async function open(ws, stageId, options) {
        const o = options || {};
        const st = stage(ws, stageId);
        if (!st) return;
        // C8 (UX-R2-02, UX-R2-04): a locked or blocked step says so on its
        // row, and the way forward is the step that unlocks it.
        if (st.status === "locked") {
            const cur = pointerStage(ws);
            notice(ws, st.id, { code: "workflow_locked", title: "Opens after " + (cur ? "step " + cur.index : "the steps before it"),
                message: "", action: cur ? { label: "Go to step " + cur.index + ": " + cur.title, kind: "stage", target: cur.id } : null });
            return;
        }
        if (st.status === "blocked") {
            notice(ws, st.id, { code: "precondition_missing", title: "Not possible on this data",
                message: st.reason || "This step cannot run on this data." });
            return;
        }
        const existing = (st.cells || []).map((id) => ws.view.notebook.cells.find((c) => c.id === id)).filter(Boolean);
        // The intro the first time a step is opened here, then never again by itself.
        const go = await window.ScimapIntro.maybe(ws, st, { cta: existing.length ? "Go to the step" : "Start this step" });
        if (!go) return;
        if (existing.length) {
            const cell = existing[existing.length - 1];
            if (cell.collapsed) await ws.op({ op: "set_collapsed", id: cell.id, collapsed: false });
            ws.select(cell.id);
            ws.focusCell(cell.id, true);
            if (st.id === "prepare" && cell.state !== "done" && !ws.setupOpen) ws.openSetup();
            return;
        }
        if (st.choose && !st.choose.chosen) {
            const option = await chooseOption(ws, st);
            if (!option) return;
            const fresh = stage(ws, st.id);
            const tool = (fresh && fresh.tool) || option.tool;
            if (tool) ws.pickTool(tool);
            return;
        }
        if (st.tool) ws.pickTool(st.tool);
    }

    /** The branch of a choose stage, picked from cards. Resolves the option, or null. */
    function chooseOption(ws, st) {
        return new Promise((resolve) => {
            let picked = null;
            ws.dialog((close) => [
                h("div.sm-dialog-head", null, h("div", null,
                    h("span.sm-intro-kicker", null, "Step " + st.index),
                    h("h1", null, st.title),
                    h("p", null, st.choose.prompt || "Choose how to do this step.")),
                iconButton("x", "Close", close)),
                h("div.sm-dialog-body", null, h("div.sm-branch-list", null, st.choose.options.map((opt) =>
                    h("button.sm-branch" + (opt.recommended ? ".is-recommended" : ""), { type: "button",
                        onclick: async () => {
                            try {
                                await send(ws, [{ op: "choose", stage: st.id, option: opt.id }]);
                                picked = opt;
                            } catch (err) {
                                ws.refusal(err);
                            }
                            close();
                        } },
                    h("span.sm-branch-head", null, h("strong", null, opt.title),
                        opt.recommended ? h("span.sm-mode-tag", null, "Suggested for this data") : null,
                        opt.done ? h("span.sm-branch-done", null, icon("check", "xs"), "Done") : null),
                    h("span.sm-branch-text", null, opt.summary || ""))))),
                h("div.sm-dialog-foot", null, h("span.sm-foot-note", null, "You can change this later from the step list."),
                    button("Cancel", { onclick: close })),
            ], { width: 560, onClose: () => resolve(picked) });
        });
    }

    // -- skip ------------------------------------------------------------------------

    async function skip(ws, stageId) {
        const st = stage(ws, stageId);
        if (!st) return;
        let blocks = [];
        try {
            blocks = (await API().skipEffects(ws.notebookId, stageId)).blocks || [];
        } catch (err) { /* the skip still works; it just cannot name what it affects */ }
        const go = async () => {
            try {
                await send(ws, [{ op: "skip", stage: stageId }]);
                ws.toast("Skipped step " + st.index + ". You can come back to it from the list.");
            } catch (err) {
                notice(ws, stageId, err);
            }
        };
        if (!blocks.length) { go(); return; }
        ws.dialog((close) => [
            h("div.sm-dialog-head", null, h("div", null, h("h1", null, "Skip “" + st.title + "”?"),
                h("p", null, blocks.length === 1 ? "This step will not be available, because it needs what this one makes:"
                    : "These steps will not be available, because they need what this one makes:")),
            iconButton("x", "Close", close)),
            h("div.sm-dialog-body", null, h("ul.sm-skip-list", null, blocks.map((b) =>
                h("li", null, h("span.sm-skip-num", null, String(b.index)), h("span", null, b.title))))),
            h("div.sm-dialog-foot", null, h("span.sm-foot-note", null, "Nothing is deleted. Undo by opening the step again."),
                button("Cancel", { onclick: close }),
                button("Skip step " + st.index, { kind: "primary", onclick: () => { close(); go(); } })),
        ], { width: 480, alert: true });
    }

    async function unskip(ws, stageId) {
        try {
            await send(ws, [{ op: "unskip", stage: stageId }]);
        } catch (err) {
            ws.refusal(err);
        }
    }

    // -- the step list ---------------------------------------------------------------

    const STATUS = {
        // C1: the step-state words are scimapKit.js's one table.
        done: window.ScimapKit.STATES.done.word,
        outdated: window.ScimapKit.STATES.outdated.word,
        running: window.ScimapKit.STATES.running.word,
        failed: window.ScimapKit.STATES.failed.word,
        skipped: "Skipped",
        blocked: "Not possible on this data",
        current: "Current step",
        available: "Open",
        locked: "Opens later",
    };

    function mark(st) {
        if (st.status === "done") return h("span.sm-wf-num.is-done", { "aria-hidden": "true" }, icon("check", "xs"));
        if (st.status === "skipped") return h("span.sm-wf-num.is-skipped", { "aria-hidden": "true" }, String(st.index));
        return h("span.sm-wf-num.is-" + st.status, { "aria-hidden": "true" }, String(st.index));
    }

    function statusLine(ws, st) {
        if (st.status === "locked") {
            const cur = pointerStage(ws);
            return cur ? "Opens after step " + cur.index : STATUS.locked;
        }
        if (st.status === "blocked") return st.reason || STATUS.blocked;
        if (st.status === "outdated") return st.reason || STATUS.outdated;
        const text = STATUS[st.status] || "";
        return st.optional && ["available", "current"].includes(st.status) ? (text ? text + " · optional" : "Optional") : text;
    }

    function branchField(ws, st) {
        const U = window.ScimapUi;
        const chosen = st.choose.options.find((o) => o.id === st.choose.chosen);
        const field = U.field({ label: st.choose.prompt || "Choose how", onOpen: (anchor) => U.pickList(anchor, {
            title: st.choose.prompt || "Choose how", noun: "ways",
            items: st.choose.options.map((o) => ({ value: o.id, label: o.title + (o.recommended ? " · suggested" : "") })),
            value: st.choose.chosen,
            onChange: async (v) => {
                try {
                    await send(ws, [{ op: "choose", stage: st.id, option: v }]);
                    open(ws, st.id);
                } catch (err) { ws.refusal(err); }
            } }) });
        field.set(chosen ? chosen.title : "Choose how");
        field.node.classList.add("sm-wf-branch");
        field.node.addEventListener("click", (e) => e.stopPropagation());
        return field.node;
    }

    function row(ws, st) {
        const selected = ws.selectedId && (st.cells || []).includes(ws.selectedId);
        const rowNode = h("div.sm-wf-step.is-" + st.status + (selected ? ".is-selected" : "") + (st.optional ? ".is-optional" : ""),
            { role: "listitem" });
        // The coach card's "tool:<id>" anchor finds the step's row here, as it
        // finds the tool's row in the tool list in Custom analysis.
        const main = h("button.sm-wf-main", { type: "button", "data-guide": st.tool ? "tool:" + st.tool : "stage:" + st.id,
            "aria-current": st.status === "current" ? "step" : null,
            "aria-disabled": st.status === "locked" || st.status === "blocked" ? "true" : null,
            title: st.summary || st.title,
            onclick: () => open(ws, st.id) },
        mark(st),
        h("span.sm-wf-text", null, h("span.sm-wf-title", null, st.title),
            h("span.sm-wf-status", null, statusLine(ws, st))));
        rowNode.append(main);
        const said = ws.wfNotices && ws.wfNotices[st.id];
        if (said) {
            rowNode.append(ws.noticeNode(said, () => { delete ws.wfNotices[st.id]; ws.paintSidebar(); },
                [h("button.sm-ui-link", { type: "button", onclick: () => chooseMode(ws, "custom") }, "Switch to Custom analysis")]));
        }
        if (st.choose && !["locked", "blocked"].includes(st.status)) rowNode.append(h("div.sm-wf-extra", null, branchField(ws, st)));
        if (st.status === "skipped") {
            rowNode.append(h("div.sm-wf-extra", null, h("button.sm-ui-link", { type: "button", onclick: () => unskip(ws, st.id) },
                "Do this step after all")));
        }
        return rowNode;
    }

    function progress(ws) {
        const w = wf(ws);
        const p = w.progress || { done: 0, total: 0 };
        const ring = window.ScimapUi.ring(p.done, p.total);
        const optional = stages(ws).filter((s) => s.optional).length;
        return h("div.sm-wf-progress", null, ring.node,
            h("span", null, h("strong", null, p.done + " of " + p.total), " required steps done",
                optional ? h("span.sm-wf-optional", null, " · " + optional + " optional") : null),
            w.status === "completed" || w.complete ? h("span.sm-wf-complete", null, "Complete") : null);
    }

    function foldOpen() {
        try { return window.localStorage.getItem(FOLD_KEY) === "open"; } catch (err) { return false; }
    }

    function setFold(on) {
        try { window.localStorage.setItem(FOLD_KEY, on ? "open" : "closed"); } catch (err) { /* a preference */ }
    }

    /** The guided step list, drawn into the left sidebar (`side`). */
    function sidebar(ws, side) {
        const list = h("div.sm-wf-list", { role: "list", "aria-label": "Steps of the guided analysis" },
            stages(ws).map((st) => row(ws, st)));
        side.append(
            h("div.sm-side-head", null, h("span.sm-side-title", null, "Guided analysis"),
                iconButton("panelClose", "Collapse the step list", () => ws.toggleSidebar())),
            progress(ws),
            list,
            h("div.sm-side-foot.sm-wf-foot", null,
                h("button.sm-wf-switch", { type: "button", onclick: () => chooseMode(ws, "custom") },
                    icon("swap", "sm"), h("span", null, "Switch to Custom analysis")),
                h("div.sm-brand", null, window.ScimapIcons.mark(), h("span.sm-brand-name", null, "SCIMAP Pro"))));
        // The first time only: bring the current step into view.
        if (!ws._wfScrolled) {
            ws._wfScrolled = true;
            requestAnimationFrame(() => {
                const cur = list.querySelector(".sm-wf-step.is-current");
                if (cur && cur.scrollIntoView) cur.scrollIntoView({ block: "nearest" });
            });
        }
    }

    /** After completion: the step list folded, above the usual tool list. */
    function folded(ws) {
        const on = foldOpen();
        const body = h("div.sm-wf-fold-body", { hidden: !on }, stages(ws).map((st) => row(ws, st)));
        const head = h("button.sm-wf-fold", { type: "button", "aria-expanded": String(on), onclick: () => {
            const now = body.hidden;
            body.hidden = !now;
            head.setAttribute("aria-expanded", String(now));
            setFold(now);
        } }, icon("chevR", "xs"), icon("compass", "sm"), h("span", null, "Guided analysis"),
        h("span.sm-wf-complete", null, icon("check", "xs"), "Complete"));
        return h("div.sm-wf-folded", null, head, body);
    }

    /** The collapsed rail: one numbered dot per step. */
    function rail(ws, side) {
        stages(ws).forEach((st) => side.append(h("button.sm-rail-btn.sm-wf-rail", { type: "button",
            "aria-label": "Step " + st.index + ": " + st.title, title: st.index + ". " + st.title + " — " + statusLine(ws, st),
            onclick: () => open(ws, st.id) }, mark(st))));
    }

    // -- a guided step's footer ------------------------------------------------------

    function nextAfter(ws, st) {
        const list = stages(ws);
        const i = list.indexOf(st);
        const later = list.slice(i + 1);
        return later.find((s) => !s.optional && !["done", "skipped", "blocked"].includes(s.status)) ||
            later.find((s) => !["done", "skipped", "blocked"].includes(s.status)) || null;
    }

    /** "Next: Step 5: Name the clusters" and Skip, under a guided step. */
    function stepFoot(ws, cell) {
        if (!guiding(ws)) return null;
        const st = stageOf(ws, cell);
        if (!st) return null;
        const next = nextAfter(ws, st);
        const resolved = ["done", "outdated", "skipped"].includes(st.status);
        const canSkip = st.id !== "prepare" && !resolved && st.status !== "running";
        if (!next && !canSkip) return null;
        const nextLocked = next && next.status === "locked" && !resolved;
        const go = next ? h("button.sm-wf-next", { type: "button", disabled: nextLocked || null,
            "data-tooltip": nextLocked ? "Opens when this step is done, or skipped" : null,
            onclick: () => open(ws, next.id) },
        h("span.sm-wf-next-label", null, "Next:"),
        h("span", null, "Step " + next.index + ": " + next.title), icon("arrowR", "sm")) : null;
        return h("div.sm-wf-stepfoot", null,
            h("span.sm-wf-here", null, icon("compass", "xs"), "Step " + st.index + " of " + stages(ws).length),
            h("span.sm-spacer"),
            canSkip ? button("Skip this step", { kind: "quiet", onclick: () => skip(ws, st.id) }) : null,
            go);
    }

    /** "About this step" in a step's menu: the intro again. */
    function about(ws, cell) {
        const st = stageOf(ws, cell);
        if (!st) return null;
        return () => window.ScimapIntro.open(ws, st, { reopened: true });
    }

    // -- a refused add ---------------------------------------------------------------

    /** `workflow_locked`: the message, with Custom analysis as the way out. */
    /** A refusal kept on a step's row until dismissed (C8). */
    function notice(ws, stageId, err) {
        ws.wfNotices = Object.assign({}, ws.wfNotices, { [stageId]: err });
        ws.paintSidebar();
    }

    // UX-R2-04: the guide's refusal leads to the step that unlocks it, on
    // that step's row; "Switch to Custom analysis" is the quiet second way.
    function refused(ws, err) {
        const cur = pointerStage(ws);
        const e = Object.assign({}, window.ScimapError.normalize(err), {
            action: (err && err.action) || (cur ? { label: "Go to step " + cur.index + ": " + cur.title, kind: "stage", target: cur.id } : null),
        });
        if (cur) notice(ws, cur.id, e);
        else ws.refusal(e);
    }

    return { guiding, active, chooser, chooseMode, sidebar, folded, rail, open, skip, unskip, stageOf, stepFoot,
        about, locked, refused, stage, stages };
})();
