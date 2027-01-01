// SCIMAP notebook: Check quality's QC review, a full-screen sheet (ScimapSheet) over the notebook.
//
// Check quality's findings, one at a time: what each is, how big, where, the cells themselves, and a decision.
// The review opens on the first check with something to decide, under a stepper of the checks (one step per check,
// its findings dots inside it; Prepare's stepper, .sm-setup-steps), and ends on the Summary, then Apply. The
// tissue pieces are asked about before, in Prepare data (ScimapPieces); their fragments are a finding here.
// Decisions are a draft kept on the step (the `set_review` op, a moment after each change, undoable); nothing
// leaves the data until Apply, which makes or updates the one "Passed quality" Subset step (server: qcreview.py).
// Every count follows the draft at once: ScimapQcModel recounts the ledger's rows, overlap counted once.
//
// ScimapQc.open(ws, cellId, { origin, route, switch })   ScimapQc.restore(ws)   ScimapQc.card(cell, ctx, body, plots)
window.ScimapQc = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const M = () => window.ScimapQcModel;
    const API = () => window.ScimapApi;
    const KEY = (nbId) => "scimap.qcreview.open." + nbId;
    // The last page; any route that names no finding (an "overview" kept from before the stepper) opens the first check.
    const SUMMARY = "summary";

    let open_ = null;

    // Where each review was left (page, image picked per finding, the map's channels, layers and view per image,
    // what was folded, how far down the page was), so closing it (Esc, Done) or reloading the page comes back to
    // the same place. Kept for the tab's life.
    const LAST = (nbId) => "scimap.qcreview.last." + nbId;
    function lastOf(nbId, cellId) {
        try { return (JSON.parse(sessionStorage.getItem(LAST(nbId)) || "{}") || {})[cellId] || null; } catch (err) { return null; }
    }
    function keepLast(nbId, cellId, state) {
        try {
            const all = JSON.parse(sessionStorage.getItem(LAST(nbId)) || "{}") || {};
            all[cellId] = state;
            sessionStorage.setItem(LAST(nbId), JSON.stringify(all));
        } catch (err) { /* not kept */ }
    }

    // Whether this run's QC review has been opened: a guided analysis offers Review findings before Open next step
    // until it has (owner, 2026-12-11: the review was easy to miss). Kept in this browser, per notebook, by run.
    const SEEN = (nbId) => "scimap.qcSeen." + nbId;
    function seenRun(nbId, cellId) {
        try { return (JSON.parse(localStorage.getItem(SEEN(nbId)) || "{}") || {})[cellId] || null; } catch (err) { return null; }
    }
    function markSeen(nbId, cellId, runId) {
        if (!runId) return;
        try {
            const all = JSON.parse(localStorage.getItem(SEEN(nbId)) || "{}") || {};
            all[cellId] = runId;
            localStorage.setItem(SEEN(nbId), JSON.stringify(all));
        } catch (err) { /* not kept */ }
    }
    /** Whether a Check quality step's findings still wait to be looked at: flagged cells, nothing decided or
     *  applied for this run (or ran again since), flags not ignored, and the review never opened on this run. */
    function needsReview(ws, cell) {
        if (!cell || cell.tool !== "quality" || cell.flags_ignored === true) return false;
        const status = cell.review_status;
        if (!status || !["open", "stale"].includes(status.state) || status.flagged === 0) return false;
        const run = cell.run || {};
        const id = run.status === "done" ? run.run_id : (run.previous || {}).run_id;
        return !id || seenRun(ws.notebookId, cell.id) !== id;
    }

    /** A share of all cells in words: "0.35%", never "0.0%" above zero. */
    function share(part, of) {
        if (!of) return "0%";
        const v = 100 * part / of;
        if (v > 0 && v < 0.01) return "<0.01%";
        return (v >= 10 ? v.toFixed(1) : v >= 1 ? v.toFixed(1) : v.toFixed(2)) + "%";
    }

    function keep(nbId, state) {
        try {
            if (state) sessionStorage.setItem(KEY(nbId), JSON.stringify(state));
            else sessionStorage.removeItem(KEY(nbId));
        } catch (err) { /* not kept */ }
    }

    /** The page was reloaded with the review open: it opens again where it was. */
    function restore(ws) {
        let state = null;
        try { state = JSON.parse(sessionStorage.getItem(KEY(ws.notebookId)) || "null"); } catch (err) { state = null; }
        if (!state || open_) return;
        const cell = ((ws.view && ws.view.notebook && ws.view.notebook.cells) || []).find((c) => c.id === state.cell);
        if (!cell || cell.tool !== "quality" || !cell.review_status) { keep(ws.notebookId, null); return; }
        open(ws, state.cell, { route: state.route || null, instant: true });
    }

    // -- the step's card -------------------------------------------------------------------------------------

    /** Check quality's card after a run: the count, where the review stands and the one way into it. The plots
     *  (By image, Tissue map, Table) stay one click away, folded. */
    function card(cell, ctx, body, plots) {
        const status = cell.review_status || { state: "open" };
        const total = body.n_cells || 0;
        const flagged = body.flagged || 0;
        // Once a review is applied the head counts what it leaves out of the next steps and what goes on: the
        // flags alone read as "4.8%" over a step that had left 79% of the cells out (2027-01-01).
        const gone = status.state === "applied" && status.excluded ? status : null;
        const why = gone ? (gone.reasons || []).map((r) => r[0] + " " + n(r[1])).join(", ") : "";
        const on = gone ? n(gone.kept) + " cells" + (gone.images > 1 ? " in " + n(gone.images_kept) + " of " + n(gone.images) + " images" : "") + " go on" : "";
        const head = gone
            ? h("p.sm-qr-card-count", null, h("strong", null, n(gone.excluded) + " of " + n(gone.n) + " cells left out"),
                h("span.sm-muted", null, (why ? " · " + why : "") + " · " + on + " · nothing deleted"))
            : h("p.sm-qr-card-count", null, h("strong", null, n(flagged) + " of " + n(total) + " cells flagged"),
                h("span.sm-muted", null, " · " + share(flagged, total) + " · nothing deleted"));
        let line, label, kind = "primary";
        if (status.state === "applied") {
            const out = status.out || 0, kept = status.kept_findings || 0;
            line = status.subset
                ? h("span.sm-qr-card-said", null, icon("filter", "xs"), h("strong", null, "Passed quality"),
                    " · " + n(status.kept) + " cells · " + out + " finding" + (out === 1 ? "" : "s") + " excluded, " + kept + " kept")
                : h("span.sm-qr-card-said", null, icon("check", "xs"), "Reviewed: every finding kept, every cell stays");
            label = "Review again";
            kind = null;
        } else if (status.state === "stale") {
            line = h("span.sm-qr-card-said.is-warn", null, icon("warning", "xs"),
                "Ran again: your decisions carry over; check what changed.");
            label = "Review findings";
        } else if (status.state === "draft") {
            line = h("span.sm-qr-card-said", null, status.reviewed + " finding" + (status.reviewed === 1 ? "" : "s")
                + " reviewed · nothing applied yet");
            label = "Continue review";
        } else {
            line = h("span.sm-qr-card-said", null, flagged ? "Decide what to leave out, check by check." : "No cell was flagged.");
            const found = (status.checks || []).filter((c) => c.flagged).length;
            label = found ? "Review " + found + " result" + (found === 1 ? "" : "s") : "Review findings";
        }
        // Each check the run made, with what it found (from the review's ledger, kept when the run ended).
        // The ones that found nothing share one line.
        const made = status.checks || [], hits = made.filter((c) => c.flagged), clear = made.filter((c) => !c.flagged);
        const checks = hits.length ? checkRows(hits.map((c) => ({ title: c.title, state: "flagged",
            said: n(c.flagged) + (c.through ? " lost by cycle " + c.through : " cells") + " · " + share(c.flagged, total) }))) : null;
        const quiet = clear.length ? h("p.sm-qr-card-line", null, "Nothing found: " + clear.map((c) => c.title).join(", ")) : null;
        const go = button(label, { kind, icon: "shield", class: "sm-qr-card-go", onclick: (e) => open(ctx.ws, cell.id, { origin: e.currentTarget }) });
        go.setAttribute("data-guide", "quality.review");
        const local = ctx.local(cell.id);
        const fold = plots ? h("details.sm-qr-card-plots", { open: local.qrPlots ? true : null,
            ontoggle: (e) => {
                local.qrPlots = e.currentTarget.open;
                if (e.currentTarget.open && !e.currentTarget.dataset.drawn) {
                    e.currentTarget.dataset.drawn = "1";
                    const drawn = plots();
                    if (drawn) e.currentTarget.append(drawn);
                }
            } }, h("summary", null, icon("chevR", "xs"), h("span", null, "Plots: by image, on the tissue, as a table"))) : null;
        if (fold && local.qrPlots) {
            fold.dataset.drawn = "1";
            const drawn = plots();
            if (drawn) fold.append(drawn);
        }
        return h("div.sm-qr-card", null, head, checks, quiet, h("div.sm-qr-card-row", null, line, h("span.sm-spacer"), go), fold);
    }

    /** The step's checks on one line, commas between, before and during the run: `rows` of `{title, text, state}`,
     *  state one of planned, waiting (muted), current (bold) and done (a tick). `text` shows on hover. */
    function checkLine(rows, label) {
        return h("p.sm-qr-card-line", { "aria-label": label || "Checks" }, rows.map((r, i) => [i ? ", " : null,
            h("span.is-" + (r.state || "planned"), { "aria-current": r.state === "current" ? "step" : null, "data-tooltip": r.text || null },
                r.state === "done" ? icon("check", "xs") : null, r.title)]));
    }

    /** The checks that found something, one a line: `rows` of `{title, text, state, said}`, state one of planned (a
     *  ring), waiting (a ring), current (the spinner), done (a tick), flagged (a dot: it found cells) and none (a
     *  tick: it found nothing). `text` follows the name, muted; `said` sits at the right. */
    function checkRows(rows, label) {
        const mark = (state) => state === "current" ? h("span.sm-spin")
            : state === "flagged" ? h("span.sm-qr-card-check-dot")
                : state === "done" || state === "none" ? icon("check", "xs") : h("span.sm-qr-card-check-ring");
        return h("ul.sm-qr-card-checks", { "aria-label": label || "Checks" }, rows.map((r) =>
            h("li.sm-qr-card-check.is-" + (r.state || "planned"), { "aria-current": r.state === "current" ? "step" : null },
                h("span.sm-qr-card-check-mark", { "aria-hidden": "true" }, mark(r.state)),
                h("span.sm-qr-card-check-name", { "data-tooltip": r.text && (r.title + ": " + r.text).length > 60 ? r.text : null },
                    r.title, r.text ? h("span.sm-qr-card-check-text", null, " · " + r.text) : null),
                r.said ? h("span.sm-qr-card-check-n", null, r.said) : h("span"))));
    }

    // -- the sheet -------------------------------------------------------------------------------------------

    async function open(ws, cellId, options) {
        const o = options || {};
        if (open_ && open_.cellId === cellId) { open_.go(o.route || open_.route); return open_; }
        if (open_) open_.close();
        const nbId = ws.notebookId;
        const shown = ws.view && (ws.view.cells || []).find((c) => c.id === cellId);
        const run = (shown && shown.run) || {};
        markSeen(nbId, cellId, run.status === "done" ? run.run_id : (run.previous || {}).run_id);
        const last = lastOf(nbId, cellId) || {};
        const S = {
            ws, nbId, cellId, data: null, ledger: null, decisions: {}, undo: [], redo: [], route: o.route || last.route || null,
            images: Object.assign({}, last.images || {}), cache: new Map(), folds: Object.assign({}, last.folds || {}), closed: false, switch: (o.switch || []).slice(), imp: null, sug: null,
        };
        const title = window.ScimapSheet.title(icon("shield"), "QC review", "Reading the findings…");
        const undoBtn = h("button.sm-qr-head-btn", { type: "button", "aria-label": "Undo", "data-tooltip": "Undo (⌘Z)", onclick: () => undo() }, icon("undo", "xs"));
        const redoBtn = h("button.sm-qr-head-btn", { type: "button", "aria-label": "Redo", "data-tooltip": "Redo (⇧⌘Z)", onclick: () => redo() }, icon("redo", "xs"));
        // Decisions save as they are made: a standing tag says so, so no one looks for a Save button.
        const saving = h("span.sm-qr-saving", { "aria-live": "polite",
            "data-tooltip": "Your decisions save as you make them. Nothing changes in the data until Apply." });
        const said = (state, text) => {
            saving.dataset.state = state;
            saving.textContent = "";
            saving.append(...[state === "saved" ? icon("check", "xs") : null, h("span", null, text)].filter(Boolean));
        };
        said("saved", "Auto-saved");
        const done = button("Done", { kind: "primary", class: "sm-qr-done", onclick: () => api.close() });
        const head = [title, h("span.sm-spacer"), saving, undoBtn, redoBtn, h("span.sm-qr-head-rule"), done];
        const rail = h("nav.sm-qr-stepbar", { "aria-label": "Checks" });
        const main = h("main.sm-qr-main", { tabindex: "-1" });
        // A pan or a scroll settles many times a second: kept once it rests. (Here, before the first await: the first
        // page drawn already keeps its folds.)
        let keepTimer = 0;
        function keepSoon() { clearTimeout(keepTimer); keepTimer = setTimeout(() => { if (!S.closed) keepRoute(); }, 250); }
        main.addEventListener("scroll", () => { if (S.ledger && S.page) { S.folds["scroll:" + S.route] = main.scrollTop; keepSoon(); } }, { passive: true });
        const foot = h("footer.sm-qr-foot", { "aria-live": "polite" });
        const body = h("div.sm-qr.is-stepped", null, rail, h("div.sm-qr-page", null, main, foot));
        main.append(h("div.sm-qr-loading", null, h("span.sm-qr-spin", { "aria-hidden": "true" }), "Reading every cell's flags…"));

        const sheet = window.ScimapSheet.open(ws, {
            label: "QC review", cls: "sm-qr-sheet", origin: o.origin, head, body, instant: o.instant,
            onEscape: () => {
                const focused = document.activeElement;
                return !!(focused && typeof focused.qrCancel === "function" && focused.qrCancel());
            },
            closeTo: () => { const node = ws.cellNodes && ws.cellNodes.get(cellId); return node || null; },
            onClose: () => { flush(); S.closed = true; unlinked(); if (S.page && S.page.destroy) S.page.destroy(); keep(nbId, null); document.removeEventListener("keydown", onKey, true); },
            onClosed: () => { open_ = null; ws.apply(ws.view); },
        });

        // An image linked from anywhere on the page (ScimapWorkflow.linkImage): the frames and crops read before are
        // dropped and the page is drawn again, so its map shows the image.
        const unlinked = window.ScimapTissue && window.ScimapTissue.onLinked ? window.ScimapTissue.onLinked(() => {
            for (const key of Array.from(S.cache.keys())) if (key.startsWith("i:") || key.startsWith("e:")) S.cache.delete(key);
            if (S.ledger && !S.closed) go(S.route);
        }) : () => {};
        const api = {
            S, ws, cellId, nbId, share,
            close: () => sheet.close(),
            go: (route) => go(route),
            decide: (fid, patch) => decide(fid, patch),
            impact: () => S.imp,
            suggested: () => S.sug,
            finding: (fid) => (S.ledger.findings || []).find((f) => f.id === fid) || null,
            title: (fid) => { const f = api.finding(fid); return f ? f.title : fid; },
            neighbors: (fid) => {
                const list = order();
                const i = list.indexOf(fid);
                return { prev: i > 0 ? list[i - 1] : null, next: i >= 0 && i < list.length - 1 ? list[i + 1] : SUMMARY };
            },
            checks: () => steps(),
            imageOf: (fid) => S.images[fid] || null,
            setImage: (fid, image) => { S.images[fid] = image; keepRoute(); },
            mapUrl: (fid, image, size) => API().reviewMapUrl(nbId, cellId, fid, image, size, S.data.run_id,
                fid === M().CYCLES ? M().throughOf(S.ledger, S.decisions) : null),
            cached: (key, make) => {
                if (!S.cache.has(key)) S.cache.set(key, make().catch((err) => { S.cache.delete(key); throw err; }));
                return S.cache.get(key);
            },
            points: (image) => api.cached("p:" + image,
                () => API().reviewPoints(nbId, cellId, image, S.data.run_id).then((b) => new Float32Array(b))),
            flags: (fid, image, through) => api.cached("f:" + fid + ":" + image + ":" + (through === null || through === undefined ? "" : through),
                () => API().reviewFlags(nbId, cellId, fid, image, S.data.run_id, through).then((b) => new Uint8Array(b))),
            values: (fid, image) => api.cached("v:" + fid + ":" + image,
                () => API().reviewValues(nbId, cellId, fid, image, S.data.run_id).then((b) => new Float32Array(b))),
            frame: (image) => api.cached("i:" + image, () => API().tissueFrame(nbId, image, cellId).then((a) => a.frame)),
            tileUrl: (frame, level, x, y, channel) => API().tissueTileUrl(nbId, frame, level, x, y, channel),
            labelUrl: (frame, level, x, y) => API().tissueLabelUrl(nbId, frame, level, x, y),
            distribution: (fid, image) => api.cached("d:" + fid + ":" + (image || ""),
                () => API().reviewDistribution(nbId, cellId, fid, image).then((a) => a.distribution)),
            examples: (body) => api.cached("e:" + JSON.stringify(body),
                () => API().reviewExamples(nbId, cellId, body).then((a) => a.examples)),
            byType: (decisions) => api.cached("t:" + JSON.stringify(decisions),
                () => API().reviewByType(nbId, cellId, decisions).then((a) => a.by_type)),
            viewInTissue: (fid, image) => viewInTissue(fid, image),
            moveCutoff: (fid, value) => moveCutoff(fid, value),
            apply: () => apply(),
            // The Tissue fragments finding's size: under how many cells a part of the tissue is a fragment.
            under: () => ({ value: (S.data && S.data.under) || 200, limits: (S.data && S.data.under_limits) || [1, 1000000] }),
            setUnder: (value) => setUnder(value),
            useSuggestions: () => {
                const next = M().withSuggestions(S.ledger, S.decisions);
                commit(next);
            },
            fold: (key, fallback) => (key in S.folds ? S.folds[key] : fallback),
            setFold: (key, on) => { S.folds[key] = on; keepSoon(); },
            toast: (text) => ws.toast(text),
            ctx: () => ws.ctx(),
            cell: () => (ws.view.notebook.cells || []).find((c) => c.id === cellId) || null,
        };
        open_ = { cellId, close: () => sheet.close(), go: (r) => go(r), get route() { return S.route; } };
        // The draft's saving: declared before the first await, so a close while the review loads finds them.
        let saveTimer = 0, saveRun = Promise.resolve(), dirty = false;

        const onKey = (e) => {
            if (S.closed || !S.ledger) return;
            const mod = e.metaKey || e.ctrlKey;
            if (mod && (e.key === "z" || e.key === "Z")) {
                if (e.target && /input|textarea/i.test(e.target.tagName)) return;
                e.preventDefault();
                if (e.shiftKey) redo(); else undo();
            }
        };
        document.addEventListener("keydown", onKey, true);

        // -- data ------------------------------------------------------------------------------------------
        try {
            const answer = await API().review(nbId, cellId);
            S.data = answer.review;
        } catch (err) {
            main.textContent = "";
            main.append(h("div.sm-qr-error", { role: "alert" }, icon("warning"), h("p", null, (err && err.message) || "The review could not be read.")));
            return api;
        }
        if (S.closed) return api;
        load(S.data, true);
        return api;

        /** The review as the server gives it: on opening, and again after Check quality reran. */
        function load(review, first) {
            S.data = review;
            S.ledger = review.ledger;
            S.empty = M().empty(S.ledger);
            S.decisions = JSON.parse(JSON.stringify(review.decisions || {}));
            if (!first) { S.undo = []; S.redo = []; S.cache.clear(); }
            if (S.route !== SUMMARY && !api.finding(S.route)) S.route = firstRoute();
            recount();
            paintHead();
            paintRail();
            paintFoot();
            const top = main.scrollTop;
            go(S.route, first);
            if (!first) main.scrollTop = top;
        }

        // -- a cut-off moved: the step's setting, then the step again ---------------------------------------

        async function moveCutoff(fid, value) {
            if (S.rerun) return;
            await flush();
            const title = api.title(fid);
            const was = S.data.run_id;
            S.rerun = true;
            try {
                const answer = await API().reviewCutoff(nbId, cellId, { finding: fid, value });
                if (answer.view) ws.apply(answer.view);
            } catch (err) {
                S.rerun = false;
                ws.toast((err && err.message) || "The cut-off could not be changed.");
                return;
            }
            await rerunVeil(was, value === null ? title + " back on the step's strictness." : "With the new cut-off for " + title.toLowerCase() + ".",
                () => title + ": " + n(((S.imp.findings || {})[fid] || {}).flagged || 0) + " cells flagged "
                    + (value === null ? "on the step's strictness." : "with the new cut-off."));
        }

        // -- routing ---------------------------------------------------------------------------------------

        /** The review's steps: one per check (server: qcfindings.checks), each with the findings this ledger has. An
         *  older answer without checks: one step per finding. */
        function steps() {
            const have = new Set((S.ledger.findings || []).map((f) => f.id));
            const given = (S.data.checks || []).map((c) => Object.assign({}, c, { findings: (c.findings || []).filter((id) => have.has(id)) }))
                .filter((c) => c.findings.length);
            const placed = new Set(given.flatMap((c) => c.findings));
            (S.ledger.findings || []).forEach((f) => { if (!placed.has(f.id)) given.push({ key: f.id, title: f.title, text: f.short || "", findings: [f.id] }); });
            return given;
        }

        /** Every finding in step order: the way Previous and Next walk. */
        function order() { return steps().flatMap((st) => st.findings); }

        /** Where the review opens when it has no page to go back to: the first finding with something to decide, in
         *  step order; when all are decided, the Summary. */
        function firstRoute() {
            const open = new Set(M().undecided(S.ledger, S.decisions));
            return order().find((id) => open.has(id)) || (open.size ? order()[0] : SUMMARY) || SUMMARY;
        }

        function keepRoute() {
            keep(nbId, { cell: cellId, route: S.route });
            keepLast(nbId, cellId, { route: S.route, images: S.images, run_id: S.data && S.data.run_id, folds: S.folds });
        }


        function go(route, first) {
            if (!S.ledger) return;
            S.route = route === SUMMARY || api.finding(route) ? route : firstRoute();
            keepRoute();
            paintRail();
            paintFoot();
            if (S.page && S.page.destroy) S.page.destroy();
            main.textContent = "";
            let page;
            if (S.route === SUMMARY) page = window.ScimapQcSummary.summary(api);
            else page = window.ScimapQcFinding.render(api, api.finding(S.route));
            S.page = page;
            main.append(page.node);
            // Opening the review (a reload, or coming back to it) returns to where the page was read to; moving to
            // another page starts at its top.
            const was = first ? S.folds["scroll:" + S.route] : 0;
            main.scrollTop = was || 0;
            if (first && was) requestAnimationFrame(() => { main.scrollTop = was; });
            S.folds["scroll:" + S.route] = main.scrollTop;
            if (!first) main.focus({ preventScroll: true });
        }

        // -- the draft -------------------------------------------------------------------------------------

        function recount() {
            S.imp = M().impact(S.ledger, S.decisions, false);
            S.sug = M().impact(S.ledger, S.decisions, true);
        }

        function snapshot() { return JSON.stringify(S.decisions); }

        function decide(fid, patch) {
            const next = JSON.parse(snapshot());
            const entry = Object.assign({}, next[fid] || {}, patch);
            // A decision the person made is theirs, no longer the suggestion taken on trust.
            if (patch.choice) entry.by = "you";
            Object.keys(entry).forEach((k) => { if (entry[k] === null || entry[k] === undefined) delete entry[k]; });
            if (Object.keys(entry).length) next[fid] = entry; else delete next[fid];
            commit(next);
        }

        function commit(next) {
            S.undo.push(snapshot());
            if (S.undo.length > 100) S.undo.shift();
            S.redo = [];
            S.decisions = next;
            changed();
        }

        function undo() {
            if (!S.undo.length) return;
            window.PlexoraTelemetry?.friction("notebook.qc.review", "undo");
            S.redo.push(snapshot());
            S.decisions = JSON.parse(S.undo.pop());
            changed();
        }

        function redo() {
            if (!S.redo.length) return;
            S.undo.push(snapshot());
            S.decisions = JSON.parse(S.redo.pop());
            changed();
        }

        function changed() {
            recount();
            paintHead();
            paintRail();
            paintFoot();
            if (S.page && S.page.update) S.page.update();
            persistSoon();
        }

        function persistSoon() {
            dirty = true;
            clearTimeout(saveTimer);
            said("saving", "Saving…");
            saveTimer = setTimeout(persist, 500);
        }
        function persist() {
            clearTimeout(saveTimer);
            if (!dirty) return saveRun;
            dirty = false;
            const seen = {};
            Object.entries(M().impact(S.ledger, {}, false).findings).forEach(([fid, s]) => { seen[fid] = s.flagged; });
            const op = { op: "set_review", id: cellId, run_id: S.data.run_id, decisions: S.decisions, seen };
            saveRun = saveRun.then(async () => {
                const answer = await ws.op(op, { quiet: true });
                if (S.closed) return;
                if (answer) said("saved", "Auto-saved"); else said("failed", "Not saved");
            });
            return saveRun;
        }
        function flush() { if (dirty) persist(); return saveRun; }

        // -- painting --------------------------------------------------------------------------------------

        function paintHead() {
            const list = S.ledger.findings || [];
            const decidable = list.length - S.empty.size;
            const reviewed = decidable - M().undecided(S.ledger, S.decisions).length;
            const version = S.data.version ? "Check quality v" + S.data.version + " · " : "";
            const k = steps().length;
            title.setSub(version + k + " check" + (k === 1 ? "" : "s") + " · " + list.length + " finding" + (list.length === 1 ? "" : "s")
                + " · " + reviewed + " of " + decidable + " decided");
            undoBtn.disabled = !S.undo.length;
            redoBtn.disabled = !S.redo.length;
        }

        /** The stepper: Prepare's (.sm-setup-steps), one step per check and the Summary last. A step is done when
         *  each of its findings is decided or found nothing; its findings are dots under its name, each a page. */
        function paintRail() {
            rail.textContent = "";
            const list = steps();
            const changedIds = new Set(S.data.changed || []);
            const at = S.route === SUMMARY ? list.length : Math.max(0, list.findIndex((st) => st.findings.includes(S.route)));
            const ol = h("ol.sm-setup-steps.sm-qr-stepper", { style: { "--n": String(list.length + 1),
                "--done": String(list.length ? at / list.length : 0) } });
            list.forEach((st, i) => {
                const decidable = st.findings.filter((id) => !S.empty.has(id));
                const open = decidable.filter((id) => M().choice(S.decisions, { id }) === null);
                const changed = st.findings.some((id) => changedIds.has(id) && M().choice(S.decisions, { id }) === null);
                const current = i === at && S.route !== SUMMARY;
                const flagged = st.findings.reduce((sum, id) => sum + ((S.imp.findings[id] || {}).flagged || 0), 0);
                const state = !decidable.length ? "none" : open.length ? "open" : "done";
                const cls = (current ? ".is-current" : "") + (state === "done" || state === "none" ? ".is-done" : "")
                    + (state === "none" ? ".is-none" : "") + (changed ? ".is-warn" : "");
                const words = st.title + " · " + (state === "none" ? "nothing found" : n(flagged) + " cells flagged"
                    + (open.length ? " · " + open.length + " to decide" : " · decided")) + (changed ? " · changed since the rerun" : "");
                const go_ = () => go(open.length ? open[0] : st.findings[0]);
                const dots = st.findings.length > 1 ? h("span.sm-qr-step-dots", null, st.findings.map((id) => {
                    const f = api.finding(id);
                    const c = M().choice(S.decisions, f);
                    const mark = S.empty.has(id) ? "is-none" : c === "exclude" ? "is-out" : c === "keep" ? "is-kept" : "is-open";
                    return h("button.sm-qr-step-dot." + mark + (S.route === id ? ".is-on" : ""), { type: "button",
                        "aria-label": f.title + ": " + (S.empty.has(id) ? "nothing flagged" : c === "exclude" ? "excluded" : c === "keep" ? "kept" : "not reviewed"),
                        "aria-current": S.route === id ? "page" : null, "data-tooltip": f.title, onclick: () => go(id) });
                })) : null;
                ol.append(h("li.sm-setup-steps-item" + cls, null,
                    h("button", { type: "button", "aria-current": current ? "step" : null, "aria-label": "Step " + (i + 1) + ": " + words,
                        "data-tooltip": words, onclick: go_ },
                    h("span.sm-setup-dot", { "aria-hidden": "true" }, state === "done" ? icon("check", "xs") : String(i + 1)),
                    h("span.sm-setup-steps-label", null, st.title)), dots));
            });
            const left = M().undecided(S.ledger, S.decisions).length;
            const onSummary = S.route === SUMMARY;
            ol.append(h("li.sm-setup-steps-item" + (onSummary ? ".is-current" : "") + (!left ? ".is-done" : ""), null,
                h("button", { type: "button", "aria-current": onSummary ? "step" : null,
                    "aria-label": "Summary: " + (left ? left + " findings not reviewed" : "ready to apply"),
                    "data-tooltip": left ? left + " not reviewed" : "Ready to apply", onclick: () => go(SUMMARY) },
                h("span.sm-setup-dot", { "aria-hidden": "true" }, icon(left ? "list" : "check", "xs")),
                h("span.sm-setup-steps-label", null, "Summary"))));
            rail.append(ol);
        }

        function paintFoot() {
            foot.textContent = "";
            const imp = S.imp;
            const parts = [h("strong", null, "Excluding " + n(imp.excluded) + " of " + n(imp.n) + " cells"),
                h("span.sm-qr-foot-pct", null, share(imp.excluded, imp.n))];
            const bits = [];
            if (imp.images_gone) bits.push(imp.images_gone + " image" + (imp.images_gone === 1 ? "" : "s") + " left with no cells");
            if (imp.markers.dropped.length) bits.push(imp.markers.dropped.length + " marker" + (imp.markers.dropped.length === 1 ? "" : "s") + " dropped");
            const left = M().undecided(S.ledger, S.decisions).length;
            if (left) bits.push(left + " not reviewed (kept until decided)");
            const bar = h("span.sm-qr-foot-bar", { "aria-hidden": "true" },
                h("span", { style: { width: Math.min(100, 100 * imp.excluded / Math.max(1, imp.n)).toFixed(2) + "%" } }));
            // Apply is where the review ends: from every page, one clear way there.
            const action = S.route === SUMMARY ? null
                : button("Review and apply", { kind: "primary", class: "sm-qr-foot-apply", icon: "chevR", onclick: () => go(SUMMARY) });
            foot.append(...[h("div.sm-qr-foot-said", null, ...parts, bits.length ? h("span.sm-qr-foot-bits", null, " · " + bits.join(" · ")) : null),
                bar, h("span.sm-spacer"), action].filter(Boolean));
        }

        /** The size under which a part of the tissue is a fragment: kept on the review, the flags counted again. */
        async function setUnder(value) {
            await flush();
            const answer = await ws.op({ op: "set_review", id: cellId, run_id: S.data.run_id, decisions: S.decisions,
                fragments_under: value }, { quiet: true });
            if (!answer || S.closed) return;
            try {
                const fresh = await API().review(nbId, cellId);
                if (!S.closed) load(fresh.review, false);
            } catch (err) {
                ws.toast((err && err.message) || "The fragments could not be counted again.");
            }
        }

        /** The veil while Check quality runs again, then the review read again (as after a cut-off moves). */
        function rerunVeil(was, why, said) {
            return new Promise((resolve) => {
                const veil = h("div.sm-qr-rerun", { role: "status" }, h("span.sm-qr-spin", { "aria-hidden": "true" }),
                    h("div", null, h("strong", null, "Check quality is running again"), h("p", null, why + " Your decisions carry over.")));
                S.rerun = true;
                main.parentNode.append(veil);
                const done = (text) => { S.rerun = false; veil.remove(); if (text) ws.toast(text); resolve(); };
                const started = Date.now();
                const tick = async () => {
                    if (S.closed) { S.rerun = false; resolve(); return; }
                    const step = (ws.view.notebook.cells || []).find((c) => c.id === cellId);
                    const status = step && step.run && step.run.status;
                    if (status === "failed" || status === "cancelled") {
                        done("Check quality did not finish" + (step.run.error && step.run.error.message ? ": " + step.run.error.message : ".")
                            + " The review shows the run before.");
                        return;
                    }
                    try {
                        const answer = await API().review(nbId, cellId);
                        if (answer.review && answer.review.run_id !== was) {
                            load(answer.review, false);
                            done(typeof said === "function" ? said() : said);
                            return;
                        }
                    } catch (err) { /* still running: try again */ }
                    if (Date.now() - started > 15 * 60 * 1000) { done("Check quality is still running. Open the review again when it is done."); return; }
                    setTimeout(tick, 1500);
                };
                setTimeout(tick, 1200);
            });
        }

        // -- outward -------------------------------------------------------------------------------------

        async function viewInTissue(fid, image) {
            await flush();
            try {
                const answer = await API().reviewView(nbId, cellId, fid, image || null);
                if (ws.askImageFirst && ws.askImageFirst(answer.project)) return;
                keep(nbId, { cell: cellId, route: S.route });
                sheet.close({ leaving: true });
                // The review opens again when the page comes back (restore).
                setTimeout(() => keep(nbId, { cell: cellId, route: fid }), 0);
                ws.leaveReturn();
                ws.go(ws.viewerHref(answer.project, answer.annotation ? "tool=cell_explorer" : ""));
            } catch (err) {
                ws.toast((err && err.message) || "The viewer could not open on these cells.");
            }
        }

        async function apply() {
            await flush();
            const left = M().undecided(S.ledger, S.decisions);
            if (left.length) {
                ws.toast(left.length + " finding" + (left.length === 1 ? " is" : "s are") + " not reviewed. Decide each, or use the suggestions for them.");
                return false;
            }
            try {
                const answer = await API().reviewApply(nbId, cellId, { decisions: S.decisions, switch: S.switch });
                const imp = answer.impact || S.imp;
                sheet.close();
                if (answer.view) ws.apply(answer.view);
                // The top bar names the selected step's data: Check quality, still selected from opening the
                // review, read "All cells" after Apply (2026-12-22, once closing a sheet stopped remounting the
                // page). Passed quality selected names its cells as soon as it is made, as the Subset sheet's use().
                if (answer.subset && typeof ws.select === "function") ws.select(answer.subset);
                ws.toast(answer.subset
                    ? "Passed quality: " + n(imp.kept) + " cells. The next steps use them."
                    : "Every cell kept. The flags stay in the data for Color by.");
                return true;
            } catch (err) {
                ws.toast((err && err.message) || "The review could not be applied.");
                return false;
            }
        }
    }

    return { open, restore, card, checkRows, checkLine, share, needsReview, current: () => open_ };
})();
