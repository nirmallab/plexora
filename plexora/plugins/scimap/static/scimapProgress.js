// A running step, in one line at the height the step always had.
//
// The run's snapshot arrives with the step's job (`job.progress`, sampled by
// the runner about once a second):
//
//     {stage, step: {index, total, key}, count, total, unit, fraction,
//      elapsed, eta_seconds, stable}
//
// and reads "Reading sample 3 of 8 · 212K of 350K cells" on the left,
// "42% · 1:24 elapsed · about 2 min left" on the right. The time left is
// shown only once the runner calls the rate stable, and it never grows on
// screen: between snapshots it counts down, and a later, larger estimate is
// held at what was already shown. Without counts the bar steps through the
// stages; without even those it is indeterminate and the line says how long
// it has run. A job with no snapshot at all (an older runner) reads as before:
// the stage, and the time elapsed.
window.ScimapProgress = (function () {
    "use strict";
    const { h, button } = window.ScimapDom;
    const F = () => window.ScimapFormat;

    const live = new Map(); // cellId -> {update(job), started}

    function startedAt(job) {
        return job && job.started_at ? job.started_at * 1000 : Date.now();
    }

    function words(job) {
        const p = job.progress || {};
        let text = p.stage || job.stage || "Starting";
        if (p.step && p.step.total > 1 && p.step.index) {
            // "Reading sample" + " 3 of 8" -- unless the stage already counts.
            if (!/\d+\s+of\s+\d+/.test(text)) text += " " + p.step.index + " of " + p.step.total;
        }
        if (p.total && p.count !== null && p.count !== undefined) {
            text += " · " + F().count(p.count) + " of " + F().count(p.total) + (p.unit ? " " + p.unit : "");
        }
        return text;
    }

    function share(job) {
        const p = job.progress || {};
        if (typeof p.fraction === "number" && isFinite(p.fraction)) return Math.max(0, Math.min(1, p.fraction));
        if (p.total && typeof p.count === "number") return Math.max(0, Math.min(1, p.count / p.total));
        return null;
    }

    function stepped(job) {
        const p = job.progress || {};
        if (p.step && p.step.total > 1 && p.step.index) return Math.max(0, Math.min(1, (p.step.index - 1) / p.step.total));
        return null;
    }

    /** The running step's body: the line, the bar, and Cancel. `opts.actions === false`: no Cancel row, the
     *  step's footer holds Stop (scimapCells.js `stepBar`). `opts.onJob(job)`: called with each new snapshot, for
     *  a step that shows more of its run than the line (Check quality's checklist). */
    function line(cell, ctx, opts) {
        const job = cell.job || {};
        const state = { job, eta: null, etaAt: 0, started: startedAt(job) };
        const left = h("span.sm-progress-what");
        const right = h("span.sm-progress-time");
        const fill = h("span.sm-bar-fill");
        const bar = h("span.sm-bar.sm-progress-bar", { role: "progressbar", "aria-label": "Progress" }, fill);
        const node = h("div.sm-progress", null,
            h("div.sm-progress-line", null, left, right),
            bar,
            opts && opts.actions === false ? null : h("div.sm-progress-actions", null,
                button("Cancel", { icon: "stop", onclick: () => ctx.cancel(cell.id) }),
                h("span", null, "Stops after the current stage. Earlier results stay as they are.")));

        function paintTime() {
            const p = state.job.progress || {};
            const elapsed = typeof p.elapsed === "number" && state.syncedAt
                ? p.elapsed + (Date.now() - state.syncedAt) / 1000 : (Date.now() - state.started) / 1000;
            const parts = [];
            const f = share(state.job);
            if (f !== null) parts.push(Math.floor(f * 100) + "%");
            parts.push(F().clock(elapsed) + " elapsed");
            if (state.eta !== null) {
                const left = Math.max(0, state.eta - (Date.now() - state.etaAt) / 1000);
                parts.push(F().remaining(left));
            }
            right.textContent = parts.join(" · ");
        }

        function update(next) {
            state.job = next || state.job;
            const p = state.job.progress || {};
            if (typeof p.elapsed === "number") state.syncedAt = Date.now();
            left.textContent = words(state.job);
            left.title = left.textContent;
            // The time left: only when stable, and never more than was shown.
            if (p.stable && typeof p.eta_seconds === "number" && isFinite(p.eta_seconds)) {
                const shown = state.eta === null ? Infinity : state.eta - (Date.now() - state.etaAt) / 1000;
                state.eta = Math.max(0, Math.min(p.eta_seconds, shown));
                state.etaAt = Date.now();
            } else if (!p.stable) {
                state.eta = null;
            }
            const f = share(state.job);
            const s = f === null ? stepped(state.job) : null;
            const determinate = f !== null || s !== null;
            bar.classList.toggle("is-determinate", determinate);
            bar.classList.toggle("is-stepped", f === null && s !== null);
            if (determinate) {
                const v = f !== null ? f : s;
                fill.style.transform = "scaleX(" + Math.max(0.01, v).toFixed(4) + ")";
                bar.setAttribute("aria-valuenow", String(Math.round(v * 100)));
                bar.setAttribute("aria-valuemin", "0");
                bar.setAttribute("aria-valuemax", "100");
            } else {
                fill.style.transform = "";
                bar.removeAttribute("aria-valuenow");
            }
            paintTime();
            if (opts && opts.onJob) opts.onJob(state.job);
        }

        update(job);
        live.set(cell.id, { update, node });
        ctx.ticker(cell.id, () => {
            if (!node.isConnected) { live.delete(cell.id); return; }
            paintTime();
        });
        return node;
    }

    /** A new view arrived: each running step's line takes its job's new snapshot in place. */
    function refresh(view) {
        const cells = (view && view.notebook && view.notebook.cells) || [];
        for (const [id, entry] of Array.from(live.entries())) {
            const cell = cells.find((c) => c.id === id);
            if (!cell || cell.state !== "running" || !entry.node.isConnected) { live.delete(id); continue; }
            entry.update(cell.job || {});
        }
    }

    return { line, refresh, words };
})();
