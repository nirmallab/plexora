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
//   * A finished guided step ends on the Next block (C3, mock-up M3): the
//     next step, why, and a check line computed from the result. Nothing
//     opens by itself; clicking grows the next step from the button. A Cell
//     types stage shows its route cards there (M4, D6).
//   * The Next after a step is the next one in the guide's order, optional
//     or not (UMAP, Name the neighborhoods), said as optional with Skip.
//   * Once every required step is resolved the analysis is ready: the last
//     step's Next and the step list offer Finish analysis, which completes it
//     (the "finish" op); nothing completes by itself.
//   * The last card sums up what the steps computed (BEGINNER-13).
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

    /** Every required step is resolved and the analysis is not finished yet: Finish analysis is offered. */
    function finishable(ws) {
        return active(ws) && Boolean(wf(ws).ready);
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

    /** The stage a step belongs to: the one listing it (the server tells apart stages that share a tool by
     *  the role of the column the step reads), else the first of its tool that reads no particular role. */
    function stageOf(ws, cell) {
        if (!cell || !guiding(ws)) return null;
        const list = stages(ws);
        const ofTool = list.filter((s) => toolsOf(s).includes(cell.tool));
        return list.find((s) => (s.cells || []).includes(cell.id)) ||
            ofTool.find((s) => !s.source_role && !s.source_role_not) || ofTool[0] || null;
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

    /** Finish analysis: the guided analysis is complete. The answer's view opens the summary (`ws.apply`). */
    async function finish(ws) {
        try {
            await send(ws, [{ op: "finish" }]);
        } catch (err) {
            ws.refusal(err);
        }
    }

    function finishButton(ws, opts) {
        return button("Finish analysis", Object.assign({ kind: "primary", icon: "check", onclick: () => finish(ws) }, opts || {}));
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
            ws.toast("Custom analysis: add steps in any order. Your steps and results are kept.");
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
                h("p", null, "Switch from guided to custom any time; nothing is lost."))),
            h("div.sm-dialog-body", null, h("div.sm-mode-cards", null,
                card("guided", "compass", "Guided analysis", "Recommended for beginners",
                    "One step at a time, in a sensible order.",
                    ["Each step says what it does and why", "The next step opens when you are ready", "Skip a step you do not need"]),
                card("custom", "grid", "Custom analysis", null,
                    "Choose the tools yourself.",
                    ["Add the steps you want, in any order", "For people who know the analysis", "The coach card is still there if you want it"]))),
            h("div.sm-mode-foot", null, icon("info", "xs"), h("span", null, "Prepare the data is the first step either way.")),
        ], { width: 640, dismissable: false, onClose: () => { ws._chooserOpen = false; } });
    }

    // -- opening a stage -----------------------------------------------------------

    function pointerStage(ws) {
        return stage(ws, wf(ws).current);
    }

    /** Add or focus the step of `stageId`, after its intro the first time. */
    /** Open a stage, once: a second click while it is opening (Open next step pressed twice) waits for the
     *  first and then only shows the step it made, never a second copy (owner, 2026-12-11). */
    async function open(ws, stageId, options) {
        ws._wfOpening = ws._wfOpening || new Map();
        const busy = ws._wfOpening.get(stageId);
        if (busy) {
            await busy.catch(() => {});
            return openOnce(ws, stageId, { ...(options || {}), option: null, again: true });
        }
        const running = openOnce(ws, stageId, options);
        ws._wfOpening.set(stageId, running);
        try {
            return await running;
        } finally {
            // Held a moment longer: the view that lists the new step can land just after.
            setTimeout(() => { if (ws._wfOpening.get(stageId) === running) ws._wfOpening.delete(stageId); }, 1500);
        }
    }

    async function openOnce(ws, stageId, options) {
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
        // A route stage's lasting card is where it is opened again: its routes are there (owner, 2026-12-22).
        if (!o.option && !o.route && lasting(ws, st) && focusCard(ws, st.id)) return;
        const existing = (st.cells || []).map((id) => ws.view.notebook.cells.find((c) => c.id === id)).filter(Boolean);
        // OWNER-02/03: nothing opens over the page. The Next block announced
        // the step and holds "What it does"; the step menu's About this step
        // shows it again.
        window.ScimapIntro.markSeen(ws, st.id);
        const from = o.from && o.from.getBoundingClientRect ? o.from.getBoundingClientRect() : null;
        if (o.again && !existing.length) return;   // the first click is still adding it
        if (existing.length) {
            const cell = existing[existing.length - 1];
            if (cell.collapsed) await ws.op({ op: "set_collapsed", id: cell.id, collapsed: false });
            ws.select(cell.id);
            ws.focusCell(cell.id, true);
            if (st.id === "prepare" && cell.state !== "done" && !ws.setupOpen) ws.openSetup();
            return;
        }
        if (st.choose && !st.choose.chosen) {
            let option = o.option ? st.choose.options.find((x) => x.id === o.option) : null;
            if (option) {
                if (option.id === "viewer") await rememberRoute(ws, st);
                try {
                    await send(ws, [{ op: "choose", stage: st.id, option: option.id }]);
                } catch (err) {
                    notice(ws, st.id, err);
                    return;
                }
            } else {
                option = await chooseOption(ws, st);
            }
            if (!option) return;
            const fresh = stage(ws, st.id);
            const tool = (fresh && fresh.tool) || option.tool;
            if (fresh && fresh.status === "done" && ["gating", "gate"].includes(tool)) {
                // Gates were already set (the server counts the gating done, workflow.py _gates_already_set):
                // on to the step that names cell types from them, not back to gating (owner, 2026-12-17).
                gatedAlready(ws, fresh);
                return;
            }
            if (tool) addFrom(ws, tool, from);
            return;
        }
        // A gating route already done with the gates in Plexora (chosen from the step list's Choose how, or
        // its row pressed again): on to Cell types, never back to gating (owner, 2026-12-17).
        if (st.choose && st.status === "done" && ["gating", "gate"].includes(st.tool)) {
            gatedAlready(ws, st);
            return;
        }
        // A stage that reads one kind of column (Name the neighborhoods, Neighborhoods by image) adds its own
        // step on that column, never the step of another stage of the same tool.
        if (st.tool) addFrom(ws, st.tool, from, st.prefill);
    }

    /** The gating route of `st` is done with the gates already set: say so, with the viewer a click away,
     *  and open the stage that comes next (Cell types from gates). */
    function gatedAlready(ws, st) {
        const viewer = ((st.choose && st.choose.options) || []).find((o) => o.id === "viewer" && o.progress);
        const said = (viewer && viewer.progress && viewer.progress.text) || (st.found && st.found.text) || "";
        const counted = said ? " (" + said.replace(/^Gates set\s*·\s*/i, "") + ")" : "";
        const next = stages(ws).find((s) => s.index > st.index && (s.requires || []).includes(st.id)
            && !["locked", "blocked", "skipped", "done"].includes(s.status))
            || stages(ws).find((s) => s.index > st.index && !["locked", "blocked", "skipped", "done"].includes(s.status));
        const canView = ws.view && ws.view.notebook && typeof ws.openViewer === "function";
        ws.toast("Using the gates already set" + counted + ".",
            canView ? { label: "Gate more in the viewer", run: () => ws.openViewer({ tool: "gating" }) } : null);
        if (next) open(ws, next.id);
    }

    /** Add the step of `tool`, with `params` when the stage names them; it grows from `from` (the clicked
     *  button's box). */
    async function addFrom(ws, tool, from, params) {
        const a = (ws.view.availability || {})[tool] || {};
        const given = params && Object.keys(params).length ? params : null;
        if ((!from && !given) || !a.enabled || ["gating", "gate", "prepare"].includes(tool)) {
            ws.pickTool(tool);
            return;
        }
        const id = await ws.addTool(tool, given || {}, null, { stage: true });
        if (id && from) grow(ws, id, from);
    }

    function reduced() {
        return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    }

    /** OWNER-03 (M3, frame 2): the new step grows out of the box that was clicked. */
    function grow(ws, id, from) {
        if (!from || reduced()) return;
        const node = ws.cellNodes && ws.cellNodes.get(id);
        if (!node || !node.isConnected) return;
        const to = node.getBoundingClientRect();
        if (!to.width || !to.height) return;
        node.style.transformOrigin = "0 0";
        node.style.transform = "translate(" + Math.round(from.left - to.left) + "px, " + Math.round(from.top - to.top) + "px) scale(" +
            Math.max(0.05, from.width / to.width).toFixed(3) + ", " + Math.max(0.02, from.height / to.height).toFixed(3) + ")";
        node.style.opacity = "0.35";
        void node.offsetWidth;
        node.style.transition = "transform 300ms cubic-bezier(0.2, 0, 0, 1), opacity 220ms ease-out";
        node.style.transform = "";
        node.style.opacity = "";
        setTimeout(() => { node.style.transition = ""; node.style.transformOrigin = ""; }, 380);
    }

    /** C3 (M4, OWNER-REQ-01, D6, BEGINNER-R4-11): the Cell types routes as
     *  cards, each with what you do, its cost and what follows. On a
     *  table-only project the gating routes are locked, with the reason and
     *  "Link an image and mask". `onPick(option, card)`. */
    function routeCards(ws, st, onPick) {
        const options = st.choose.options.filter((o) => o.route).slice().sort((a, b) => a.route.order - b.route.order);
        const missing = wf(ws).images_missing || [];
        // A card only selects (owner, 2026-12-06): the step opens on Continue, never on the pick itself.
        // The suggested route starts selected, so Continue alone takes it.
        const suggestedOpt = options.find((o) => o.recommended && !o.route.locked) || null;
        let chosen = suggestedOpt;
        let chosenCard = null;
        const go = button("Continue", { kind: "primary", onclick: () => { if (chosen) onPick(chosen, chosenCard || go); } });
        go.disabled = !chosen;
        const select = (o, card) => {
            chosen = o;
            chosenCard = card;
            cards.querySelectorAll(".sm-wf-route").forEach((c) => {
                const on = c === card;
                c.classList.toggle("is-selected", on);
                c.setAttribute("aria-checked", String(on));
            });
            go.disabled = false;
        };
        const cards = h("div.sm-wf-routes", { role: "radiogroup", "aria-label": st.title || "Choose a route" }, options.map((o) => {
            const r = o.route;
            const pre = o === suggestedOpt;
            const card = h("button.sm-wf-route" + (o.recommended && !r.locked ? ".is-suggested" : "") + (pre ? ".is-selected" : "") +
                (r.locked ? ".is-locked" : "") + (o.done ? ".is-done" : ""), {
                type: "button", role: "radio", "aria-checked": String(pre), "data-route": o.id, "aria-disabled": r.locked ? "true" : null,
                title: r.locked ? r.reason : null,
                onclick: (e) => { if (!r.locked) select(o, e.currentTarget); } },
            h("span.sm-wf-route-tag.is-" + r.tone, null, r.locked ? icon("lock", "xs") : null, r.tag),
            h("span.sm-wf-route-title", null, r.card_title),
            h("span.sm-wf-route-what", null, r.what),
            h("span.sm-wf-route-next", null, r.next),
            // The viewer route's count of gated markers, done only when every one is (WP18a).
            o.progress ? h("span.sm-wf-route-progress" + (o.progress.done ? ".is-done" : ""), null, o.progress.text) : null);
            if (pre) chosenCard = card;
            return card;
        }));
        const note = missing.length && options.some((o) => o.route.locked)
            ? h("div.sm-wf-route-note", null, icon("image", "xs"),
                h("span", null, "Gating in the image viewer needs the tissue image. "),
                h("button.sm-ui-link", { type: "button", onclick: () => linkImage(ws, missing[0]) }, "Link an image and mask"))
            : null;
        return h("div.sm-wf-routebox", null,
            // UX-R5-02: gates the data already holds are said; their card is the suggested one.
            st.found ? h("div.sm-wf-route-found", null, icon("check", "xs"),
                h("span", null, st.found.note)) : null,
            cards,
            note,
            h("div.sm-wf-route-go", null,
                suggestedOpt ? h("span.sm-wf-route-hint", null, "Not sure? Use " + suggestedOpt.route.card_title + ".") : h("span"),
                go));
    }

    /** The branch of a choose stage, picked from cards. Resolves the option, or null. */
    function chooseOption(ws, st) {
        if (st.choose.options.some((o) => o.route)) {
            return new Promise((resolve) => {
                let picked = null;
                ws.dialog((close) => [
                    h("div.sm-dialog-head", null, h("div", null,
                        h("span.sm-intro-kicker", null, "Step " + st.index),
                        h("h1", null, st.title),
                        h("p", null, st.choose.prompt || "Choose how to do this step.")),
                    iconButton("x", "Close", close)),
                    h("div.sm-dialog-body", null, routeCards(ws, st, async (opt) => {
                        if (opt.id === "viewer") await rememberRoute(ws, st);
                        try {
                            await send(ws, [{ op: "choose", stage: st.id, option: opt.id }]);
                            picked = opt;
                        } catch (err) {
                            ws.refusal(err);
                        }
                        close();
                    })),
                    h("div.sm-dialog-foot", null, h("span.sm-foot-note", null, "You can change this later from the step list."),
                        button("Cancel", { onclick: close })),
                ], { width: 720, onClose: () => resolve(picked) });
            });
        }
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
                h("p", null, blocks.length === 1 ? "This step needs what this one makes, so it will be unavailable:"
                    : "These steps need what this one makes, so they will be unavailable:")),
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
        // UX-R5-02, BEGINNER-R5-03: a route is chosen, not "Done"; what the data
        // already holds is said ("Gates set · 13 of 13 markers") until one is.
        if (st.choose && st.status === "done") {
            const chosen = st.choose.options.find((o) => o.id === st.choose.chosen);
            return chosen ? "Chosen: " + chosen.title : STATUS.done;
        }
        if (st.found && ["current", "available"].includes(st.status)) return st.found.text;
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
        // A step with a choice of tools has the chosen one's guide, or before a choice the suggested one's.
        const routes = (st.choose && st.choose.options) || [];
        const route = routes.find((o) => o.id === st.choose.chosen) || routes.find((o) => o.recommended) || routes[0];
        const tool = st.tool || (route && route.tool);
        const guide = tool ? ws.compass(tool, { title: st.title, stage: st }) : null;
        rowNode.append(main);
        if (guide) rowNode.append(guide);
        const said = ws.wfNotices && ws.wfNotices[st.id];
        if (said) {
            // "Switch to Custom analysis" once: as the quiet second way only when
            // the refusal's own button is not that already.
            const switches = said.action && said.action.kind === "workflow";
            rowNode.append(ws.noticeNode(said, () => { delete ws.wfNotices[st.id]; ws.paintSidebar(); },
                switches ? [] : [h("button.sm-ui-link", { type: "button", onclick: () => chooseMode(ws, "custom") }, "Switch to Custom analysis")]));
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
        // UX-R5-01: done, out of date and skipped count; blocked and locked are still to do.
        const said = [p.outdated ? p.outdated + " out of date" : null, p.blocked ? p.blocked + " not possible here" : null,
            optional ? optional + " optional" : null].filter(Boolean);
        return h("div.sm-wf-progress", null, ring.node,
            h("span", null, h("strong", null, p.done + " of " + p.total), " required steps done",
                said.length ? h("span.sm-wf-optional", null, " · " + said.join(" · ")) : null),
            (w.status === "completed" || w.complete) && !p.outdated ? h("span.sm-wf-complete", null, "Complete") : null);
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
        // Element.append writes a null as the text "null": the parts left out are dropped first.
        side.append(...[
            h("div.sm-side-head", null, h("span.sm-side-title", null, "Guided analysis"),
                ws.compass("notebook"),
                iconButton("panelClose", "Collapse the step list", () => ws.toggleSidebar())),
            progress(ws),
            // Every required step resolved: finish here, whether or not the optional steps after it are done.
            finishable(ws) ? h("div.sm-wf-finish", null,
                h("span.sm-wf-finish-text", null, "Every required step is done. Do the optional ones, or finish now."),
                finishButton(ws)) : null,
            list,
            h("div.sm-side-foot.sm-wf-foot", null,
                h("button.sm-wf-switch", { type: "button", onclick: () => chooseMode(ws, "custom") },
                    icon("swap", "sm"), h("span", null, "Switch to Custom analysis")),
                h("div.sm-brand", null, h("span.sm-brand-by", null, "Powered by"), window.ScimapIcons.mark(),
                    h("span.sm-brand-name", null, "SCIMAP Pro")))].filter(Boolean));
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
        const outdated = (wf(ws).progress || {}).outdated || 0;
        const body = h("div.sm-wf-fold-body", { hidden: !on }, stages(ws).map((st) => row(ws, st)));
        const head = h("button.sm-wf-fold", { type: "button", "aria-expanded": String(on), onclick: () => {
            const now = body.hidden;
            body.hidden = !now;
            head.setAttribute("aria-expanded", String(now));
            setFold(now);
        } }, icon("chevR", "xs"), icon("compass", "sm"), h("span", null, "Guided analysis"),
        outdated ? h("span.sm-wf-complete.is-outdated", null, outdated + " out of date")
            : h("span.sm-wf-complete", null, icon("check", "xs"), "Complete"));
        return h("div.sm-wf-folded", null, head, body);
    }

    /** The collapsed rail: one numbered dot per step. */
    function rail(ws, side) {
        stages(ws).forEach((st) => side.append(h("button.sm-rail-btn.sm-wf-rail", { type: "button",
            "aria-label": "Step " + st.index + ": " + st.title, title: st.index + ". " + st.title + " — " + statusLine(ws, st),
            onclick: () => open(ws, st.id) }, mark(st))));
    }

    // -- a guided step's footer ------------------------------------------------------

    /** The next stage in the guide's order still to do, optional or not (UMAP, Name the neighborhoods). */
    function nextAfter(ws, st) {
        const list = stages(ws);
        const i = list.indexOf(st);
        return list.slice(i + 1).find((s) => !["done", "skipped", "blocked"].includes(s.status)) || null;
    }

    /** Whether `cell` is the last of its stage's steps on the page: the Next
     *  block goes there once, under Check quality's leave-out Subset when
     *  there is one (UX-R5-12: the server counts it in that stage). */
    function lastOfStage(ws, st, cell) {
        const ids = st.cells || [];
        const order = ((ws.view.notebook && ws.view.notebook.cells) || []).map((c) => c.id).filter((id) => ids.includes(id));
        return !order.length || order[order.length - 1] === cell.id;
    }

    /** The stage after a finished step, when the guide points on from it; `{st, finish: true}` after the last
     *  step to do when the analysis is ready to finish; else null. */
    function nextFrom(ws, cell) {
        if (!guiding(ws)) return null;
        const st = stageOf(ws, cell);
        if (!st || !["done", "outdated", "skipped"].includes(st.status) || !lastOfStage(ws, st, cell)) return null;
        const next = nextAfter(ws, st);
        // A stage between this one and the next already on the page carries the Next: under Name the cell types
        // it pointed past the Cell types step just below it, to UMAP, a second time (2026-12-11).
        const list = stages(ws);
        if (next && list.slice(list.indexOf(st) + 1, list.indexOf(next)).some((s) => (s.cells || []).length)) return null;
        if (!next && finishable(ws)) return { st, finish: true };
        // Once the guide is complete its last card is the end: no Next to an optional step.
        if (!next || !active(ws)) return null;
        // Opened already (owner 2026-12-16): its step is on the page, so the Next goes until that step is done
        // (the Next then sits under it) or deleted (back here). A viewer-gating route has no step: it stays.
        if ((next.cells || []).length) return null;
        return { st, next };
    }

    /** UX-R5-07 (M3): the compact Next under a finished step's headline, so
     *  it is on screen when the step finishes. The full block stays under
     *  the result; a stage still to choose scrolls to its route cards. */
    function nextLine(ws, cell) {
        const found = nextFrom(ws, cell);
        if (!found) return null;
        if (found.finish) {
            return h("p.sm-wf-nextline.is-finish", { "data-next": "finish" },
                h("span.sm-wf-nextline-lab", null, "Next"),
                h("span.sm-wf-nextline-ttl", null, "Finish the analysis"),
                finishButton(ws, { class: "sm-btn-sm" }));
        }
        const { next } = found;
        if (reviewFirst(ws, cell)) {
            return h("p.sm-wf-nextline", { "data-next": "review" },
                h("span.sm-wf-nextline-lab", null, "First"),
                h("span.sm-wf-nextline-ttl", null, "Review the findings"),
                h("button.sm-ui-link.sm-wf-nextline-go", { type: "button",
                    onclick: (e) => window.ScimapQc.open(ws, cell.id, { origin: e.currentTarget }) }, "Review", icon("chevR", "xs")));
        }
        const choosing = next.choose && !next.choose.chosen && next.choose.options.some((o) => o.route) &&
            !["locked", "blocked"].includes(next.status);
        const go = h("button.sm-ui-link.sm-wf-nextline-go", { type: "button", onclick: (e) => {
            if (choosing) {
                const section = e.currentTarget.closest(".sm-cell");
                const block = section && section.querySelector(".sm-wf-nextblock");
                if (block && block.scrollIntoView) block.scrollIntoView({ block: "center", behavior: reduced() ? "auto" : "smooth" });
                return;
            }
            open(ws, next.id, { from: e.currentTarget });
        } }, choosing ? "Choose how" : "Open", icon("chevR", "xs"));
        return h("p.sm-wf-nextline", { "data-next": next.id },
            h("span.sm-wf-nextline-lab", null, "Next"),
            h("span.sm-wf-nextline-ttl", null, "Step " + next.index + " · " + next.title + (next.optional ? " · optional" : "")), go);
    }

    /** Under a finished guided step, outside its card: the Next block (C3, M3). While the step is not done,
     *  where it stands, what follows and Skip are its own footer's (`stepInfo`). */
    function stepFoot(ws, cell) {
        if (!guiding(ws)) return null;
        const st = stageOf(ws, cell);
        if (!st || !["done", "outdated", "skipped"].includes(st.status)) return null;
        const here = nextFrom(ws, cell);
        if (!here) return null;
        return here.finish ? finishBlock(ws, st, cell) : nextBlock(ws, st, here.next, cell);
    }

    /** What a guided step's footer says on its left (owner, 2026-12-06): step N of M, the share of required
     *  steps done, and, until the step is resolved, the step after it and Skip (reversible from the step
     *  list: "Do this step after all"). Null outside a guided analysis. */
    function stepInfo(ws, cell) {
        if (!active(ws)) return null; // a finished guide leaves its steps plain
        const st = stageOf(ws, cell);
        if (!st) return null;
        const list = stages(ws);
        const resolved = ["done", "outdated", "skipped"].includes(st.status);
        const next = resolved ? null : nextAfter(ws, st);
        const p = wf(ws).progress || {};
        const canSkip = st.id !== "prepare" && !resolved && st.status !== "running";
        return { index: st.index, total: list.length, done: p.done || 0, of: p.total || list.length,
                 next: next ? next.title + (next.optional ? " · optional" : "") : null,
                 // The last step to do: its finished footer offers Finish analysis instead of a Next.
                 last: !resolved && !next && active(ws),
                 skip: canSkip ? () => skip(ws, st.id) : null };
    }

    /** The post-run check line (BEGINNER-R2-05), worded by the server (workflow.check_line). */
    function checkNode(found) {
        const node = h("div.sm-wf-check", { role: "status", hidden: true });
        const paint = (c) => {
            node.innerHTML = "";
            node.hidden = !c;
            if (!c) return;
            node.className = "sm-wf-check is-" + (c.tone === "warn" ? "warn" : "ok");
            node.append(icon(c.tone === "warn" ? "warning" : "check", "xs"), h("span", null, c.text));
        };
        paint(found);
        return { node, paint };
    }

    /** M3 (OWNER-02/03): what comes next, why, and anything to check first,
     *  under a finished step's result. Nothing opens until it is clicked;
     *  the step then grows from the button. A Cell types stage still to
     *  choose shows its route cards here instead of a button (M4). */
    function stepCheck(ws, st, cell) {
        const check = checkNode(st.check);
        if (!st.check && cell && ws.result && window.ScimapCells && window.ScimapCells.shownRun) {
            // The check line comes with the step's result summary.
            const run = window.ScimapCells.shownRun(cell);
            if (run) Promise.resolve(ws.result(cell.id, run.run_id)).then((r) => { if (r && r.check) check.paint(r.check); }).catch(() => {});
        }
        return check;
    }

    /** Check quality's findings not looked at yet (ScimapQc.needsReview): the Next waits on Review findings. */
    function reviewFirst(ws, cell) {
        return Boolean(cell && window.ScimapQc && window.ScimapQc.needsReview && window.ScimapQc.needsReview(ws, cell));
    }

    function nextBlock(ws, st, next, cell) {
        const check = stepCheck(ws, st, cell);
        if (reviewFirst(ws, cell)) {
            // The one thing to do here is the review: Open next step comes once it has been opened.
            const review = button("Review findings", { kind: "primary", icon: "shield",
                onclick: (e) => window.ScimapQc.open(ws, cell.id, { origin: e.currentTarget }) });
            const first = h("div.sm-wf-nextblock", { "data-next": "review" },
                h("span.sm-wf-nextblock-lab", null, "First"),
                h("span.sm-wf-nextblock-ttl", null, "Review the findings"),
                review,
                h("span.sm-wf-nextblock-why", null, "Decide which flagged cells to leave out before going on. "
                    + "Next: step " + next.index + " · " + next.title + (next.optional ? " · optional" : "") + "."),
                check.node);
            return h("div.sm-wf-stepfoot.is-next", null, first);
        }
        if (gatingRoute(next)) return h("div.sm-wf-stepfoot.is-next", null, gatingBlock(ws, next, check));
        const choosing = next.choose && !next.choose.chosen && next.choose.options.some((o) => o.route) &&
            !["locked", "blocked"].includes(next.status);
        const go = choosing ? null : button(next.status === "blocked" ? "Why not" : "Open next step", {
            kind: "primary", onclick: (e) => {
                // Pressed once: off until the step is open (a double click opened it twice).
                const b = e.currentTarget;
                b.disabled = true;
                Promise.resolve(open(ws, next.id, { from: b })).finally(() => { if (b.isConnected) b.disabled = false; });
            } });
        const intro = next.intro || {};
        const about = [["What it does", intro.what || next.summary], ["Why it matters", intro.why], ["What to do", intro.how]]
            .filter(([, text]) => text);
        // An optional step says so, and Skip moves the Next on to the step after it.
        const skipIt = next.optional && go && !["blocked", "locked"].includes(next.status)
            ? button("Skip", { kind: "quiet", class: "sm-wf-nextblock-skip", onclick: () => skip(ws, next.id) }) : null;
        const block = h("div.sm-wf-nextblock" + (next.optional ? ".is-optional" : ""), { "data-next": next.id },
            h("span.sm-wf-nextblock-lab", null, "Next · step " + next.index + " of " + stages(ws).length + (next.optional ? " · optional" : "")),
            h("span.sm-wf-nextblock-ttl", null, next.title),
            skipIt ? h("span.sm-wf-nextblock-go", null, skipIt, go) : go,
            h("span.sm-wf-nextblock-why", null, next.status === "blocked" ? (next.reason || "") : (next.summary || "")),
            check.node,
            about.length ? h("details.sm-wf-about", null, h("summary", null, "What it does"),
                h("dl", null, about.map(([k, text]) => [h("dt", null, k), h("dd", null, text)]))) : null,
            choosing ? routeCards(ws, next, (opt, card) => open(ws, next.id, { option: opt.id, from: card })) : null);
        return h("div.sm-wf-stepfoot.is-next", null, block);
    }

    /** A stage on a route that gates in the viewer (Gate in the image viewer): no step of this notebook runs it,
     *  so opening it only goes to the viewer. Its Next says how far the gates are and offers Done gating. */
    function gatingRoute(next) {
        return Boolean(next && next.tool === "gating" && next.choose && next.choose.chosen) &&
            !["locked", "blocked", "done"].includes(next.status);
    }

    function gatingBlock(ws, next, check) {
        const opt = (next.choose.options || []).find((o) => o.id === next.choose.chosen) || {};
        const made = opt.progress || null;
        // Started: any gate set, on any image (finished on one image of two is started).
        const started = Boolean(made && (made.gated || made.started));
        const gate = button(started ? "Back to the viewer" : "Gate in the viewer", {
            kind: started ? null : "primary", icon: "image", onclick: () => ws.pickTool("gating") });
        const done = button("Done gating", {
            kind: started ? "primary" : "quiet", onclick: async (e) => {
                const b = e.currentTarget;
                b.disabled = true;
                try {
                    await send(ws, [{ op: "done", stage: next.id }]);
                } catch (err) {
                    ws.refusal(err);
                } finally {
                    if (b.isConnected) b.disabled = false;
                }
            } });
        const said = (made && made.text ? made.text + ". " : "") +
            "Set the gates you need in the viewer, then press Done gating. Markers left without a gate can take " +
            "GMM gates at the next step.";
        return h("div.sm-wf-nextblock", { "data-next": next.id, "data-gating": "" },
            h("span.sm-wf-nextblock-lab", null, "Next · step " + next.index + " of " + stages(ws).length),
            h("span.sm-wf-nextblock-ttl", null, opt.title || next.title),
            h("span.sm-wf-nextblock-go", null, done, gate),
            h("span.sm-wf-nextblock-why", null, said),
            check.node);
    }

    // -- a route stage's lasting card ---------------------------------------------------

    /** Whether `st` keeps a card in the notebook: a stage of routes (Name the cell types) once one is chosen.
     *  The routes stay open there, to gate again in the image or on the data, or mix the two (owner,
     *  2026-12-22): choosing one never closes the others. While the viewer's gating is under way its Next
     *  block says the same, so the card waits until it is done. */
    function lasting(ws, st) {
        // The viewer's gating still under way has its own block (gatingBlock) where the guide stands. Outdated or
        // failed, the stage is resolved and that block is not drawn: the card stays, with its ways to gate again
        // (the review of 2026-12-22: gating again in the viewer made the stage outdated and took the card away).
        const under = gatingRoute(st) && !["outdated", "failed"].includes(st.status);
        return Boolean(st && st.choose && st.choose.chosen && st.choose.options.some((o) => o.route)) &&
            !["locked", "blocked"].includes(st.status) && !under;
    }

    /** The cards to draw, each with the step it stands before (null: after the last step): at its own place
     *  in the guide's order, so above its first step, or the first step of a later stage. */
    function stageCards(ws) {
        if (!guiding(ws)) return [];
        const cells = (ws.view.notebook && ws.view.notebook.cells) || [];
        return stages(ws).filter((st) => lasting(ws, st)).map((st) => {
            const at = cells.find((c) => {
                const of = stageOf(ws, c);
                return of && (of.id === st.id || of.index > st.index);
            });
            return { id: st.id, before: at ? at.id : null,
                key: JSON.stringify([st.status, st.index, st.choose, st.found || null, (wf(ws).images_missing || []).length]) };
        });
    }

    /** Go by route `o` of `st`: the viewer's gating, the Gate step (the one there is, else a new one), or the
     *  route's own step. A route other than the one chosen becomes the chosen one first. */
    /** Before the viewer route is chosen on the way to the viewer: what the stage had, and the gates as they
     *  are, so Back to analysis with no gate changed puts the stage back (scimapViewerReturn `undoRoute`;
     *  2026-12-22: a look in the viewer and back left "Gate in the image viewer" as the route in use). */
    const ROUTE_UNDO = "plexora:scimap-route-undo";
    async function rememberRoute(ws, st) {
        let gates = null;
        try {
            const r = await fetch(ws.base + "/api/stamp?notebook=" + encodeURIComponent(ws.notebookId));
            gates = (await r.json()).gates;
        } catch (err) { return; }
        if (gates === undefined || gates === null) return;
        try {
            window.sessionStorage.setItem(ROUTE_UNDO, JSON.stringify({ notebook: ws.notebookId, stage: st.id,
                was: (st.choose && st.choose.chosen) || null, done: st.status === "done", gates, at: Date.now() }));
        } catch (err) { /* the route stays chosen, as before */ }
    }

    async function useRoute(ws, st, o, from) {
        if (!o.route.locked) ws.routesOpen = null;
        if (o.route.locked) {
            const missing = wf(ws).images_missing || [];
            if (missing.length) linkImage(ws, missing[0]);
            return;
        }
        if (o.id === "viewer" && st.choose.chosen !== "viewer") await rememberRoute(ws, st);
        if (st.choose.chosen !== o.id) {
            try {
                await send(ws, [{ op: "choose", stage: st.id, option: o.id }]);
            } catch (err) {
                ws.refusal(err);
                return;
            }
        }
        if (o.id === "viewer") { ws.pickTool("gating"); return; }
        if (o.id === "gating") { ws.pickTool("gate"); return; }
        open(ws, st.id, { from, route: true });
    }

    function focusCard(ws, stageId) {
        const node = ws.stageCardNodes && ws.stageCardNodes.get(stageId);
        if (!node || !node.node || !node.node.isConnected) return false;
        const el = node.node;
        if (el.classList.contains("is-folded")) {
            el.classList.remove("is-folded");
            ws.routesOpen = stageId;
            const more = el.querySelector(".sm-wf-stagecard-more");
            if (more) more.setAttribute("aria-expanded", "true");
        }
        if (el.scrollIntoView) el.scrollIntoView({ block: "center", behavior: reduced() ? "auto" : "smooth" });
        el.classList.remove("is-flash");
        void el.offsetWidth;
        el.classList.add("is-flash");
        setTimeout(() => el.classList.remove("is-flash"), 1400);
        const first = el.querySelector(".sm-wf-stage-route.is-selected") || el.querySelector(".sm-wf-stage-route");
        if (first && first.focus) first.focus({ preventScroll: true });
        return true;
    }

    function stageCard(ws, stageId) {
        const st = stage(ws, stageId);
        if (!st) return null;
        const options = st.choose.options.filter((o) => o.route).slice().sort((a, b) => a.route.order - b.route.order);
        const chosen = options.find((o) => o.id === st.choose.chosen) || null;
        const tiles = options.map((o) => {
            const r = o.route;
            const on = chosen === o;
            return h("button.sm-wf-route.sm-wf-stage-route" + (on ? ".is-selected" : "") + (r.locked ? ".is-locked" : ""), {
                type: "button", "data-route": o.id, "aria-disabled": r.locked ? "true" : null, title: r.locked ? r.reason : null,
                onclick: (e) => useRoute(ws, st, o, e.currentTarget) },
            h("span.sm-wf-route-tag.is-" + r.tone, null, r.locked ? icon("lock", "xs") : null, on ? "In use" : r.tag),
            h("span.sm-wf-route-title", null, r.card_title || o.title),
            h("span.sm-wf-route-what", null, r.what),
            o.progress ? h("span.sm-wf-route-progress" + (o.progress.done ? ".is-done" : ""), null, o.progress.text) : null);
        });
        // The way chosen is one line; the ways are a click away (owner 2026-12-29, "declutter the UI").
        const open = !chosen || ws.routesOpen === st.id;
        const more = chosen ? h("button.sm-btn.sm-btn-sm.sm-wf-stagecard-more", { type: "button", "aria-expanded": String(open),
            onclick: (e) => {
                const card = e.currentTarget.closest(".sm-wf-stagecard");
                const now = card.classList.toggle("is-folded");
                ws.routesOpen = now ? null : st.id;
                e.currentTarget.setAttribute("aria-expanded", String(!now));
            } }, h("span", null, ["viewer", "gating"].includes(chosen.id) ? "Gate again or change" : "Change"), icon("chevD", "xs")) : null;
        return h("section.sm-wf-stagecard" + (open ? "" : ".is-folded"), { "data-stage": st.id, "aria-label": st.title },
            h("div.sm-wf-stagecard-head", null,
                mark(st),
                h("span.sm-wf-stagecard-text", null,
                    h("span.sm-wf-stagecard-title", null, st.title),
                    h("span.sm-wf-stagecard-sub", null, chosen ? chosen.route.card_title || chosen.title : statusLine(ws, st))),
                more),
            // Gates from either route land in the one store Cell types reads (gatestep.py, gates.py).
            chosen && ["viewer", "gating"].includes(chosen.id)
                ? h("p.sm-wf-stagecard-note", null, "Gate again or add gates any time: in the image, on the data, or both. "
                    + "Cell types use every gate set.") : null,
            h("div.sm-wf-routes.sm-wf-stagecard-routes", null, tiles));
    }

    /** Under the last step to do, once every required step is resolved: Finish analysis, in place of Next. */
    function finishBlock(ws, st, cell) {
        const check = stepCheck(ws, st, cell);
        const block = h("div.sm-wf-nextblock.is-finish", { "data-next": "finish" },
            h("span.sm-wf-nextblock-lab", null, "Last step"),
            h("span.sm-wf-nextblock-ttl", null, "Finish the analysis"),
            finishButton(ws),
            h("span.sm-wf-nextblock-why", null, "The summary lists what each step found. You can still change or add steps after."),
            check.node);
        return h("div.sm-wf-stepfoot.is-next", null, block);
    }

    // -- the end of the guide ----------------------------------------------------------

    /** The final card's chip for a line's kind: what the line may claim. */
    const FINAL_CHIP = { computed: "Computed", check: "To check", hypothesis: "Interpretation" };

    /** `{cell, entry}`: the first of `cells` (in the card's order) whose shown run drew a plot, its first
     *  plot as the entry `ws.figureMenu` takes (what a plot's own download button passes); null when none
     *  did; `{refused: true}` when a step's figures could not be read (said by `ws.refusal`).
     *  `ws.figures` answers the figures route's body, `{run_id, catalogue: {views}, figures: [...]}`. */
    async function figureOf(ws, cells) {
        const seen = new Set();
        for (const cell of cells) {
            if (!cell || seen.has(cell.id)) continue;
            seen.add(cell.id);
            const run = window.ScimapCells.shownRun(cell);
            if (!run || !run.run_id) continue;
            let body;
            try {
                body = await ws.figures(cell.id, run.run_id);
            } catch (err) {
                ws.refusal(err, { cell: cell.id });
                return { refused: true };
            }
            const listed = Array.isArray(body) ? body : ((body && body.figures) || []);
            const fig = listed.find((x) => x && x.name && !x.error);
            if (!fig) continue;
            const view = (((body && body.catalogue) || {}).views || []).find((v) => v && v.id === fig.view);
            return { cell, entry: { name: fig.name, view: fig.view, opts: fig.opts, title: (view && view.name) || fig.title || "Figure" } };
        }
        return null;
    }

    /** BEGINNER-13: the guided analysis's last card, under the last step: one
     *  heading, the replicate caveat as one line under it, the findings
     *  (Computed, each with its check, then Interpretation; BIOLOGIST-12),
     *  each linked to its step, Look next, and Export report / Compare groups. */
    function finalCard(ws) {
        const w = wf(ws);
        const f = w.final;
        if (w.mode !== "guided" || !f) return null;
        const cells = (ws.view.notebook && ws.view.notebook.cells) || [];
        const cellOf = (id) => cells.find((c) => c.id === id) || null;
        // The step a line came from: its guided stage's title, else its tool's name.
        const stepLink = (id) => {
            const cell = cellOf(id);
            if (!cell) return null;
            const st = stageOf(ws, cell);
            const name = (st && st.title) || ((ws.tools || {})[cell.tool] || {}).name;
            if (!name) return null;
            const label = st ? "Go to step " + st.index + ": " + name : "Go to " + name;
            return h("button.sm-wf-final-step", { type: "button", title: label, "aria-label": label,
                onclick: () => { ws.select(cell.id); ws.focusCell(cell.id, true); } },
            h("span", null, name), icon("chevR", "xs"));
        };
        const act = {
            // The figure menu of the first finding whose step drew a plot: its PNG, PDF, SVG and Send to
            // Figure Builder, as a plot's own download button offers them.
            figure: async (anchor) => {
                if (anchor.getAttribute("aria-busy") === "true") return;
                anchor.setAttribute("aria-busy", "true");
                let found;
                try {
                    found = await figureOf(ws, f.sentences.filter((s) => s.kind === "computed").map((s) => cellOf(s.cell)));
                } finally {
                    anchor.removeAttribute("aria-busy");
                }
                if (found && found.refused) return;
                if (found) ws.figureMenu(anchor, found.cell, found.entry);
                else ws.toast("No step here has drawn a plot yet, so there is no figure to make.");
            },
            export: () => ws.exportDialog(),
            compare: (anchor, a) => {
                if (a.cell) { ws.select(a.cell); ws.focusCell(a.cell, true); return; }
                // BEGINNER-R5-05: when Compare cannot run, the click says why (as the tool list does).
                if (a.reason) { why.hidden = false; why.scrollIntoView({ block: "nearest", behavior: "smooth" }); return; }
                ws.pickTool("compare");
            },
        };
        const compare = (f.actions || []).find((a) => a.id === "compare" && !a.cell && a.reason);
        const why = h("p.sm-wf-final-why", { id: "sm-wf-final-why", role: "status", hidden: true },
            icon("info", "xs"), h("span", null, compare ? compare.reason + (compare.instead ? " " + compare.instead : "") : ""));
        // Each finding in plain words, as the sidebar's Found so far says it; the full line is on hover and in its step.
        const said = new Map();
        (f.sentences || []).forEach((s) => {
            const short = s.kind === "computed" && (w.found || []).find((x) => x.cell === s.cell && x.full);
            if (short && short.text !== s.text) said.set(s.text, short.text);
        });
        // A check stands under its finding and shares its step link.
        const finding = (s) => h("li.sm-wf-final-item.is-" + s.kind, null,
            h("span.sm-wf-final-chip.is-" + s.kind, null, FINAL_CHIP[s.kind] || "Computed"),
            h("span.sm-wf-final-text", said.has(s.text) ? { "data-tooltip": s.text } : null, said.get(s.text) || s.text),
            s.kind === "check" ? null : stepLink(s.cell));
        const nextItem = (s) => h("li.sm-wf-final-item.is-next", null, h("span.sm-wf-final-text", null, s.text));
        // BIOLOGIST-12: what was computed, then what it could mean (one list), then what to look at next.
        const sections = (f.sections || [{ id: "computed", title: "Computed", items: f.sentences || [] }])
            .filter((s) => s.items && s.items.length);
        // What was computed stands open; what it could mean, and what to look at next, wait folded.
        const findings = sections.filter((s) => s.id === "computed").flatMap((s) => s.items);
        const could = sections.find((s) => s.id === "could_mean");
        const later = sections.find((s) => s.id === "look_next");
        const ICONS = { figure: "figure", export: "download", compare: "compare" };
        // Steps rerun since are said, with Rerun, instead of a finished mark. Rerun runs what can run again;
        // a step that must first choose its input (Keep or Switch) is brought into view instead.
        const stale = (f.outdated || []).length;
        const rerun = async () => {
            await ws.runAll();
            const ids = f.outdated.flatMap((s) => s.cells);
            const waiting = ((ws.view.notebook && ws.view.notebook.cells) || []).find((c) => ids.includes(c.id) && c.state === "outdated");
            if (waiting) { ws.select(waiting.id); ws.stage(waiting.id); }
        };
        const status = stale ? h("p.sm-wf-final-status", { role: "status" },
            h("span", null, stale + (stale === 1 ? " step" : " steps") + " out of date"),
            h("span.sm-wf-final-dot", { "aria-hidden": "true" }, "·"),
            h("button.sm-ui-link.sm-wf-final-rerun", { type: "button",
                title: f.outdated.map((s) => s.title).filter(Boolean).join(", "),
                onclick: rerun }, "Rerun")) : null;
        return h("section.sm-wf-final" + (stale ? ".is-outdated" : ""), { "aria-labelledby": "sm-wf-final-ttl" },
            h("header.sm-wf-final-head", null,
                h("span.sm-wf-final-mark", { "aria-hidden": "true" }, icon(stale ? "refresh" : "check", "xs")),
                h("h2", { id: "sm-wf-final-ttl" }, f.title),
                status,
                f.caveat ? h("p.sm-wf-final-caveat", null, f.caveat) : null),
            findings.length ? h("ul.sm-wf-final-list", { "aria-label": "Findings" }, findings.map(finding))
                : h("p.sm-wf-final-empty", null, "No step has a result to report yet."),
            could ? h("details.sm-wf-final-later", null, h("summary.sm-wf-final-sec-ttl", null, icon("chevR", "xs"), "What it could mean"),
                h("ul.sm-wf-final-list", null, could.items.map(finding))) : null,
            later ? h("details.sm-wf-final-later", null, h("summary.sm-wf-final-sec-ttl", null, icon("chevR", "xs"), later.title),
                h("ul.sm-wf-final-list.is-next", null, later.items.map(nextItem))) : null,
            h("div.sm-wf-final-actions", null, (f.actions || []).map((a, i) => {
                const btn = button(a.label, { kind: i === 0 ? "primary" : null, icon: ICONS[a.id],
                    onclick: (e) => act[a.id] && act[a.id](e.currentTarget, a) });
                if (a === compare) btn.setAttribute("aria-describedby", "sm-wf-final-why");
                return btn;
            })),
            compare ? why : null);
    }

    // -- D6: a table-only project gets its image ----------------------------------------

    /** Ask for the tissue image (Browse) and an optional segmentation mask,
     *  then link them to `project` through the core's sample re-import. The
     *  one way to give a table-only project its image: the route cards, View in
     *  tissue (ws.askImageFirst) and every map's Image choice
     *  (ScimapTissue.imageChoice) open it. Once linked, every open map reads its
     *  image again (ScimapTissue.linked), no reload. */
    function linkImage(ws, project) {
        const projects = (ws.view.notebook && ws.view.notebook.context && ws.view.notebook.context.projects) || [];
        const target = project || (wf(ws).images_missing || ws.view.images_missing || projects)[0];
        const field = (label, hint, accept) => {
            const input = h("input.sm-input", { type: "text", spellcheck: "false", placeholder: hint, "aria-label": label });
            const browse = button("Browse…", { kind: "quiet", onclick: async () => {
                const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
                if (!picker || typeof picker.pick !== "function") return;
                const chosen = await picker.pick({ mode: "file", title: label, accept });
                const path = chosen ? (typeof chosen === "string" ? chosen : chosen.path || chosen[0]) : null;
                if (path) input.value = path;
            } });
            return { input, node: h("label.sm-wf-link-field", null, h("span.sm-wf-link-label", null, label),
                h("span.sm-wf-link-row", null, input, browse)) };
        };
        const image = field("Image", "/path/to/image.ome.tif", [".tif", ".tiff", ".ome.tif", ".ome.tiff", ".zarr", ".svs", ".ndpi"]);
        const mask = field("Segmentation mask (optional)", "/path/to/mask.tif", [".tif", ".tiff", ".zarr"]);
        const said = h("div.sm-wf-link-said", { role: "alert", hidden: true });
        ws.dialog((close) => {
            const go = button("Link to " + target, { kind: "primary", onclick: async (e) => {
                const btn = e.currentTarget;
                btn.disabled = true;
                said.hidden = true;
                try {
                    const answer = await API().linkImage(ws.notebookId, target, image.input.value, mask.input.value);
                    if (answer && answer.view) ws.apply(answer.view);
                    close();
                    if (window.ScimapTissue && window.ScimapTissue.linked) window.ScimapTissue.linked(target);
                    ws.toast("Image linked to " + target + ".");
                } catch (err) {
                    said.hidden = false;
                    said.textContent = (window.ScimapError.normalize(err).message || window.ScimapError.normalize(err).title || "The image could not be linked.");
                    btn.disabled = false;
                }
            } });
            return [
                h("div.sm-dialog-head", null, h("div", null, h("h1", null, "Link an image"),
                    h("p", null, target + " has a cell table and no image. With its image, every tissue map can show the cells "
                        + "over the tissue, View in tissue opens it in the viewer, and gating can read the markers from it.")),
                iconButton("x", "Close", close)),
                h("div.sm-dialog-body.sm-wf-link", null, image.node, mask.node, said),
                h("div.sm-dialog-foot", null, h("span.sm-foot-note", null, "The image's cells must line up with the table's."),
                    button("Cancel", { onclick: close }), go),
            ];
        }, { width: 560 });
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

    return { guiding, active, finishable, finish, chooser, chooseMode, sidebar, folded, rail, open, skip, unskip, stageOf, stepFoot, stepInfo, nextLine,
        about, locked, refused, stage, stages, finalCard, figureOf, linkImage, routeCards, stageCards, stageCard };
})();
