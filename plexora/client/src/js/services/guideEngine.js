/**
 * guideEngine.js -- the state machine behind a guided analysis. No DOM.
 *
 * A guide is data (stages of steps, a stage may offer a choice of routes);
 * the server says, for every step, whether its predicate holds right now
 * (`state.steps[id].met`) and on which cell (`basis`). This file turns that
 * stream of states, plus what the user presses, into the one thing the card
 * shows: the current step, what is done, and what to save.
 *
 *   const engine = PlexoraGuideEngine.create(guide, progress, {defer, at});
 *   engine.apply(state, now)          -> effects   (a new server state)
 *   engine.event(kind, payload, now)  -> effects   (click/open/input {stepId},
 *                                                   signal {name}, surface {host},
 *                                                   next, prev, goto {stepId|stage},
 *                                                   skip, choose {stage, option})
 *   engine.tick(now)                  -> effects   (a pending auto-advance)
 *
 * Effects: {type:"complete", step, by} {type:"release", step, why}
 * {type:"advance", from, to, why} {type:"save", ops} {type:"outdated", stages}
 * {type:"finished"}. The clock is passed in, so every rule runs in node
 * (tests/js/guide_engine_probe.mjs).
 *
 * The rules, and why:
 *
 * - BASELINE. The first apply() latches every step whose predicate already
 *   holds `by: "baseline"`: the notebook had it before the guide started.
 *   Next walks past those, and the current step is the first one not done
 *   (or the saved one, if it is still on the path and not done).
 * - LATCH, DON'T MIRROR. A step that became true is marked done and stays
 *   done while its result is rerun (done -> queued -> running -> done would
 *   otherwise flicker the tick). It is released only when the cell it was
 *   done on is gone, that cell is out of date, or the predicate has been
 *   false for three server states in a row.
 * - ADVANCE GENTLY. Done on the current step by the user's own action moves
 *   on after ADVANCE_MS, through tick(), unless `opts.defer()` says the user
 *   is busy with the card or a menu; a step with `advance: "manual"` (a step
 *   that asks the user to read something) never moves on by itself.
 * - EVENT STEPS. A step with no predicate (`complete.has_when: false`) is done
 *   by its client event (`complete.on`), by Next, or when the server says its
 *   skip condition holds.
 * - CHOICES. A choose-stage walks one option. An option the notebook has
 *   already done is chosen for the user; switching keeps the other's marks.
 * - DETOURS. On a blocked stage whose server state names a `link_stage`, a
 *   goto into that stage remembers where to come back to (`stack`); leaving
 *   the end of the detour stage comes back.
 *
 * Classic script: `window.PlexoraGuideEngine` (and globalThis, for node).
 */
(function (global) {
    "use strict";

    //: How long a tick mark is shown before the card moves on.
    const ADVANCE_MS = 900;
    //: Consecutive server states with the predicate false before a latched
    //: step is released.
    const RELEASE_AFTER = 3;

    function clone(value) {
        return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
    }

    function sameBasis(a, b) {
        if (!a || !b) return !a && !b;
        return String(a.cell_id) === String(b.cell_id) && String(a.run_id) === String(b.run_id);
    }

    /** `stage/module/step` -> `stage/module`: a module is one tool's tutorial. */
    function moduleOf(id) {
        return String(id).split("/").slice(0, 2).join("/");
    }

    function create(guide, progress, opts = {}) {
        const gid = guide && guide.id;
        const stages = Array.isArray(guide && guide.stages) ? guide.stages : [];
        const saved = (progress && progress.guides && progress.guides[gid]) || {};
        const gp = {
            status: saved.status || "active",
            current: saved.current || null,
            choices: { ...(saved.choices || {}) },
            bindings: { ...(saved.bindings || {}) },
            steps: clone(saved.steps || {}),
            stack: Array.isArray(saved.stack) ? saved.stack.slice() : [],
        };

        // stepId -> {step, stage, option}
        const index = new Map();
        const stageById = new Map();
        for (const stage of stages) {
            stageById.set(stage.id, stage);
            for (const step of stage.steps || []) index.set(step.id, { step, stage, option: null });
            for (const option of (stage.choose && stage.choose.options) || []) {
                for (const step of option.steps || []) index.set(step.id, { step, stage, option: option.id });
            }
        }

        let state = null;
        let applied = false;
        let pending = null;            // {step, at}: an auto-advance waiting for tick()
        const falses = {};             // stepId -> consecutive false applies while latched
        let outdatedBefore = new Set();
        const detourFor = {};          // return stepId -> the stage it detoured into

        // -- what the server says -------------------------------------------------

        const stageState = (id) => (state && state.stages && state.stages[id]) || {};
        const stepState = (id) => (state && state.steps && state.steps[id]) || null;

        function cellValid(cellId) {
            if (cellId === null || cellId === undefined) return true;
            if (!state || !state.cells) return true;
            const cell = state.cells[cellId];
            return Boolean(cell) && cell.state !== "outdated";
        }

        function basisValid(basis) {
            return !basis || cellValid(basis.cell_id);
        }

        // -- the path ---------------------------------------------------------------

        function provisionalOption(stage) {
            const options = (stage.choose && stage.choose.options) || [];
            const known = stageState(stage.id).options || {};
            const recommended = options.find((o) => known[o.id] && known[o.id].recommended);
            return (recommended || options[0] || {}).id || null;
        }

        function optionOf(stage) {
            if (!stage.choose) return null;
            const chosen = gp.choices[stage.id];
            const options = stage.choose.options || [];
            if (chosen && options.some((o) => o.id === chosen)) return chosen;
            return provisionalOption(stage);
        }

        function stageStepIds(stage) {
            const ids = (stage.steps || []).map((s) => s.id);
            if (stage.choose) {
                const id = optionOf(stage);
                const option = (stage.choose.options || []).find((o) => o.id === id);
                if (option) ids.push(...(option.steps || []).map((s) => s.id));
            }
            return ids;
        }

        function walked(stage) {
            if (stageState(stage.id).available !== false) return true;
            // A blocked stage stays in the outline and is not walked -- unless
            // the user is standing in it (a goto from the outline), where the
            // card says why and offers the stage that unblocks it.
            return Boolean(gp.current) && stageStepIds(stage).includes(gp.current);
        }

        function pathIds() {
            const out = [];
            for (const stage of stages) if (walked(stage)) out.push(...stageStepIds(stage));
            return out;
        }

        function stageIdOf(stepId) {
            const entry = index.get(stepId);
            return entry ? entry.stage.id : null;
        }

        // -- marks ------------------------------------------------------------------

        function isDone(id) {
            const mark = gp.steps[id];
            if (mark && mark.s === "done") return true;
            const st = stepState(id);
            return Boolean(st && st.skip);
        }

        function isSkipped(id) {
            const mark = gp.steps[id];
            return Boolean(mark && mark.s === "skipped") && !isDone(id);
        }

        function isBaseline(id) {
            const mark = gp.steps[id];
            if (mark && mark.s === "done") return mark.by === "baseline";
            const st = stepState(id);
            return Boolean(st && st.skip);
        }

        function firstOpen() {
            const path = pathIds();
            return path.find((id) => !isDone(id) && !isSkipped(id))
                || path.find((id) => !isDone(id))
                || path[path.length - 1]
                || null;
        }

        /** Entering at `at` (a per-cell tutorial): the first step of its module
         *  not done yet, or `at` itself when the whole module is. */
        function firstOpenFrom(at) {
            const path = pathIds();
            const start = path.indexOf(at);
            if (start < 0) return null;
            for (let i = start; i < path.length && moduleOf(path[i]) === moduleOf(at); i += 1) {
                if (!isDone(path[i])) return path[i];
            }
            return at;
        }

        // -- one call's effects -----------------------------------------------------

        function batch(now) {
            const fx = [];
            const ops = [];
            return {
                fx,
                ops,
                mark(id, s, by, basis) {
                    const entry = { s, by, at: now, basis: basis ? clone(basis) : null };
                    gp.steps[id] = entry;
                    ops.push({ op: "mark", guide: gid, step: id, s, by, basis: entry.basis });
                },
                unmark(id) {
                    delete gp.steps[id];
                    ops.push({ op: "unmark", guide: gid, step: id });
                },
                current(to, why) {
                    if (to === gp.current) return;
                    const from = gp.current;
                    gp.current = to;
                    if (pending && pending.step !== to) pending = null;
                    ops.push({ op: "set_current", guide: gid, step: to });
                    fx.push({ type: "advance", from, to, why });
                },
                choose(stage, option) {
                    gp.choices[stage] = option;
                    ops.push({ op: "choose", guide: gid, stage, option });
                },
                done() {
                    if (ops.length) fx.push({ type: "save", ops });
                    return fx;
                },
            };
        }

        function scheduleAdvance(id, now) {
            const entry = index.get(id);
            if (!entry || entry.step.advance === "manual") return;
            pending = { step: id, at: now + ADVANCE_MS };
        }

        /** Move past the current step: back from a detour when its stage ends,
         *  otherwise to the next step `skip` does not pass over. */
        function forward(b, why, skip) {
            const path = pathIds();
            const at = path.indexOf(gp.current);
            let next = at + 1;
            while (next < path.length && skip(path[next])) next += 1;
            const back = gp.stack.length ? gp.stack[gp.stack.length - 1] : null;
            if (back) {
                const detour = detourFor[back] || stageState(stageIdOf(back)).link_stage || null;
                const here = stageIdOf(gp.current);
                if (detour && here === detour
                        && (next >= path.length || stageIdOf(path[next]) !== detour)) {
                    gp.stack.pop();
                    delete detourFor[back];
                    b.ops.push({ op: "pop", guide: gid });
                    b.current(back, "return");
                    return;
                }
            }
            if (next >= path.length) {
                pending = null;
                b.fx.push({ type: "finished" });
                return;
            }
            b.current(path[next], why);
        }

        function completeByEvent(b, id, kind, now) {
            const entry = index.get(id);
            if (!entry || id !== gp.current || isDone(id)) return;
            const complete = entry.step.complete || {};
            // A step with a predicate is the server's to judge: the event only
            // makes the page ask again (the facade refetches).
            if (complete.has_when) return;
            const on = complete.on || null;
            const hit = (kind === "click" && (on === "click" || on === "open"))
                || (kind === "open" && on === "open")
                || (kind === "input" && on === "input");
            if (!hit) return;
            b.mark(id, "done", "action", null);
            b.fx.push({ type: "complete", step: id, by: "action" });
            // The user's own press: on at once, with no pause to show a tick.
            // A press that leaves the page (to the viewer) must find the
            // session already on the next step when the page goes.
            if (entry.step.advance === "manual") return;
            pending = null;
            forward(b, "auto", isDone);
        }

        function completeByName(b, prefix, name, now) {
            const id = gp.current;
            const entry = id && index.get(id);
            if (!entry || isDone(id)) return;
            const complete = entry.step.complete || {};
            if (complete.has_when || complete.on !== `${prefix}:${name}`) return;
            b.mark(id, "done", "action", null);
            b.fx.push({ type: "complete", step: id, by: "action" });
            scheduleAdvance(id, now);
        }

        function firstStepOf(stageId) {
            const stage = stageById.get(stageId);
            if (!stage) return null;
            const ids = stageStepIds(stage);
            return ids.find((id) => !isDone(id)) || ids[0] || null;
        }

        // -- public -----------------------------------------------------------------

        function apply(next, now) {
            const first = !applied;
            applied = true;
            state = next || {};
            const b = batch(now);

            // A route the notebook has already taken is the one walked.
            for (const stage of stages) {
                if (!stage.choose || gp.choices[stage.id]) continue;
                const known = stageState(stage.id).options || {};
                const done = (stage.choose.options || []).find((o) => known[o.id] && known[o.id].done);
                if (done) b.choose(stage.id, done.id);
            }

            // A binding to a cell that is gone is dropped.
            const unbound = new Set();
            if (state.cells) {
                for (const [stepId, cellId] of Object.entries(gp.bindings)) {
                    if (cellId === null || cellId === undefined || state.cells[cellId]) continue;
                    delete gp.bindings[stepId];
                    unbound.add(stepId);
                    b.ops.push({ op: "bind", guide: gid, step: stepId, cell: null });
                }
            }

            // Latch and release.
            for (const [id, entry] of index) {
                const complete = entry.step.complete || {};
                if (!complete.has_when) continue;
                const st = stepState(id);
                if (!st) continue;
                const mark = gp.steps[id];
                if (mark && mark.s === "done") {
                    let why = null;
                    const basis = mark.basis;
                    if (basis && basis.cell_id !== null && basis.cell_id !== undefined && state.cells) {
                        const cell = state.cells[basis.cell_id];
                        if (!cell) why = "gone";
                        else if (cell.state === "outdated") why = "outdated";
                    }
                    if (!why) {
                        if (st.met) falses[id] = 0;
                        else {
                            falses[id] = (falses[id] || 0) + 1;
                            if (falses[id] >= RELEASE_AFTER) why = "unmet";
                        }
                    }
                    if (!why) continue;
                    falses[id] = 0;
                    // Done on another cell now (the old one deleted, a second
                    // one still standing): the same mark, rebased, no release.
                    if (why !== "unmet" && st.met && st.basis && basisValid(st.basis)
                            && !sameBasis(st.basis, basis)) {
                        b.mark(id, "done", mark.by, st.basis);
                        continue;
                    }
                    b.unmark(id);
                    b.fx.push({ type: "release", step: id, why });
                    if (pending && pending.step === id) pending = null;
                } else if (st.met && basisValid(st.basis)) {
                    falses[id] = 0;
                    if (first) {
                        b.mark(id, "done", "baseline", st.basis);
                    } else if (id === gp.current) {
                        b.mark(id, "done", "action", st.basis);
                        b.fx.push({ type: "complete", step: id, by: "action" });
                        scheduleAdvance(id, now);
                    } else {
                        b.mark(id, "done", "state", st.basis);
                        b.fx.push({ type: "complete", step: id, by: "state" });
                    }
                }
            }

            // Stages newly out of date.
            const outdated = new Set(Object.entries(state.stages || {})
                .filter(([, s]) => s && s.outdated).map(([id]) => id));
            const fresh = [...outdated].filter((id) => !outdatedBefore.has(id));
            outdatedBefore = outdated;
            if (fresh.length) b.fx.push({ type: "outdated", stages: fresh });

            // Where the user stands.
            const lostBinding = gp.current && unbound.has(gp.current);
            if (first) {
                let to = null;
                let why = "baseline";
                if (opts.at && index.has(opts.at)) {
                    to = firstOpenFrom(opts.at) || opts.at;
                    why = "start";
                    // Coming back to a page (the session note's step), not a
                    // chosen entry: a step finished meanwhile -- on the page the
                    // user just left -- is walked past, to the next one open.
                    if (opts.resume && isDone(to)) {
                        const path = pathIds();
                        const from = path.indexOf(to);
                        to = path.slice(from + 1).find((id) => !isDone(id) && !isSkipped(id)) || firstOpen();
                        why = "resume";
                    }
                } else if (gp.current && !lostBinding && pathIds().includes(gp.current)
                           && !isDone(gp.current)) {
                    to = gp.current;
                } else {
                    to = firstOpen();
                    if (lostBinding) why = "binding";
                }
                if (to) b.current(to, why);
            } else if (lostBinding) {
                b.current(firstOpen(), "binding");
            } else if (!gp.current || !pathIds().includes(gp.current)) {
                const to = firstOpen();
                if (to) b.current(to, "path");
            }
            return b.done();
        }

        function event(kind, payload, now) {
            const p = payload || {};
            const b = batch(now);
            if (!applied && kind !== "choose") return b.done();
            switch (kind) {
            case "click":
            case "open":
            case "input":
                completeByEvent(b, p.stepId || gp.current, kind, now);
                break;
            case "signal":
                completeByName(b, "signal", p.name, now);
                break;
            case "surface":
                completeByName(b, "surface", p.host, now);
                break;
            case "next": {
                const id = gp.current;
                const entry = id && index.get(id);
                if (entry && !isDone(id)) {
                    if (!(entry.step.complete || {}).has_when) {
                        b.mark(id, "done", "user", null);
                        b.fx.push({ type: "complete", step: id, by: "user" });
                    } else {
                        b.mark(id, "skipped", "user", null);
                    }
                }
                pending = null;
                forward(b, "next", isBaseline);
                break;
            }
            case "skip": {
                const id = gp.current;
                if (id && index.has(id) && !isDone(id)) b.mark(id, "skipped", "user", null);
                pending = null;
                forward(b, "skip", isBaseline);
                break;
            }
            case "prev": {
                const path = pathIds();
                const at = path.indexOf(gp.current);
                pending = null;
                if (at > 0) b.current(path[at - 1], "prev");
                break;
            }
            case "goto": {
                const id = p.stepId || (p.stage ? firstStepOf(p.stage) : null);
                const entry = id && index.get(id);
                if (!entry) break;
                if (entry.option && optionOf(entry.stage) !== entry.option) {
                    b.choose(entry.stage.id, entry.option);
                } else if (entry.option && !gp.choices[entry.stage.id]) {
                    b.choose(entry.stage.id, entry.option);
                }
                const here = stageIdOf(gp.current);
                const hereState = here ? stageState(here) : {};
                let why = "goto";
                if (gp.current && here !== entry.stage.id && hereState.available === false
                        && hereState.link_stage === entry.stage.id) {
                    gp.stack.push(gp.current);
                    detourFor[gp.current] = entry.stage.id;
                    b.ops.push({ op: "push", guide: gid, step: gp.current });
                    why = "detour";
                }
                pending = null;
                b.current(id, why);
                break;
            }
            case "choose": {
                const stage = stageById.get(p.stage);
                const options = (stage && stage.choose && stage.choose.options) || [];
                if (!options.some((o) => o.id === p.option)) break;
                const before = stageStepIds(stage);
                if (gp.choices[stage.id] !== p.option) b.choose(stage.id, p.option);
                if (applied && gp.current && before.includes(gp.current)) {
                    const entry = index.get(gp.current);
                    if (entry && entry.option && entry.option !== p.option) {
                        const option = options.find((o) => o.id === p.option);
                        const ids = (option.steps || []).map((s) => s.id);
                        const to = ids.find((id) => !isDone(id)) || ids[0];
                        if (to) {
                            pending = null;
                            b.current(to, "choose");
                        }
                    }
                }
                break;
            }
            default:
                break;
            }
            return b.done();
        }

        function tick(now) {
            const b = batch(now);
            if (!pending) return b.done();
            if (pending.step !== gp.current || !isDone(pending.step)) {
                pending = null;
                return b.done();
            }
            if (now < pending.at) return b.done();
            if (typeof opts.defer === "function" && opts.defer()) return b.done();
            pending = null;
            forward(b, "auto", isDone);
            return b.done();
        }

        // -- reading ----------------------------------------------------------------

        function stepView(id) {
            const entry = id && index.get(id);
            if (!entry) return null;
            return { ...entry.step, stage: entry.stage.id, option: entry.option };
        }

        function statusOf(id) {
            if (isDone(id)) return "done";
            if (isSkipped(id)) return "skipped";
            return "todo";
        }

        function outline() {
            return stages.map((stage) => {
                const ids = stageStepIds(stage);
                const ss = stageState(stage.id);
                const done = ids.filter(isDone).length;
                const skipped = ids.filter(isSkipped).length;
                const current = Boolean(gp.current) && ids.includes(gp.current);
                let status = "available";
                if (current) status = "current";
                else if (ss.outdated) status = "outdated";
                else if (ss.available === false) status = "blocked";
                else if (ss.done || (ids.length && done === ids.length)) status = "done";
                else if (ids.length && skipped && done + skipped === ids.length) status = "skipped";
                const known = ss.options || {};
                const chosen = stage.choose ? optionOf(stage) : null;
                return {
                    id: stage.id,
                    title: stage.title || "",
                    summary: stage.summary || "",
                    optional: Boolean(stage.optional),
                    requires: (stage.requires || []).slice(),
                    status,
                    current,
                    available: ss.available !== false,
                    reason: ss.reason || "",
                    link_stage: ss.link_stage || null,
                    outdated: Boolean(ss.outdated),
                    outdated_reason: ss.outdated_reason || "",
                    done: status === "done",
                    steps: { done, total: ids.length },
                    stepIds: ids,
                    choose: stage.choose ? {
                        prompt: stage.choose.prompt || "",
                        chosen,
                        provisional: !gp.choices[stage.id],
                        options: (stage.choose.options || []).map((o) => ({
                            id: o.id,
                            title: o.title || "",
                            summary: o.summary || "",
                            chosen: o.id === chosen,
                            done: Boolean(known[o.id] && known[o.id].done),
                            recommended: Boolean(known[o.id] && known[o.id].recommended),
                        })),
                    } : null,
                };
            });
        }

        function progressOf() {
            const path = pathIds();
            return { done: path.filter(isDone).length, total: path.length };
        }

        /** `{@<stepId>.label}` slots, from the server's `state.live`. A slot
         *  with no value yet reads as nothing, and the spaces close up. */
        function fill(text) {
            if (!text) return "";
            const live = (state && state.live) || {};
            return String(text)
                .replace(/\{@([^{}\s]+)\}/g, (_, key) => (live[key] !== undefined && live[key] !== null
                    ? String(live[key]) : ""))
                .replace(/[ \t]{2,}/g, " ")
                .replace(/ ([,.;:])/g, "$1");
        }

        return {
            id: gid,
            guide,
            apply,
            event,
            tick,
            path: pathIds,
            current: () => stepView(gp.current),
            currentId: () => gp.current,
            step: stepView,
            stage: (id) => stageById.get(id) || null,
            stageOf: stageIdOf,
            stageSteps: (id) => (stageById.get(id) ? stageStepIds(stageById.get(id)) : []),
            firstStepOf,
            outline,
            progressOf,
            statusOf,
            isDone,
            isBaseline,
            markOf: (id) => (gp.steps[id] ? { ...gp.steps[id] } : null),
            bindings: () => ({ ...gp.bindings, ...((state && state.bindings) || {}) }),
            choices: () => ({ ...gp.choices }),
            stack: () => gp.stack.slice(),
            pendingAt: () => (pending ? pending.at : null),
            state: () => state,
            progress: () => clone(gp),
            fill,
        };
    }

    const api = { create, ADVANCE_MS, RELEASE_AFTER };
    global.PlexoraGuideEngine = api;
    if (typeof globalThis !== "undefined" && globalThis !== global) {
        globalThis.PlexoraGuideEngine = api;
    }
})(typeof window !== "undefined" ? window : globalThis);
