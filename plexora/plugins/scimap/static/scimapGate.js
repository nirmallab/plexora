// The Gate cells step (tool "gate"): gating on the data, beside the viewer's
// gating on the tissue, over ONE set of gates.
//
// The viewer's gate store is the only record (server/gatestep.py reads it
// through SCIMAP Pro's hl.syncFromViewer, on the step's own values: a layer
// and, if asked, log). This step holds unsaved changes only -- `drafts`, a
// step setting like any other -- and its run is the save: SCIMAP Pro's
// hl.syncToViewer writes them through the viewer's own store (undo, locks,
// history), then hl.syncFromViewer refreshes the gates table in the data and
// tl.gateSummary counts the positive cells.
//
// The plots are SCIMAP Pro's distPlot and densityPlot2D, drawn once per
// marker and scale. The gates on them are this page's: an overlay of lines,
// handles, shading and counts placed with plotly's own axis conversion, so a
// line moves without the plot being redrawn. Both plots read one gate state:
// moving the X marker's gate on either moves it on both, and the strip of
// inputs under them. The counts follow the line from each cell's value
// (server/embedding.py) and image (the embedding identity); Save counts again
// in SCIMAP Pro.
//
// A gate moved in the viewer reaches this step within one poll of the
// notebook (`reload`): taken on silently where nothing is unsaved, asked
// about where it is.
window.ScimapGate = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const UI = () => window.ScimapUi;
    const HANDOFF_KEY = "plexora:gating-handoff";
    const NUCLEAR = /(dna|dapi|hoechst|nucle|^h3$|draq|sytox)/i;

    function root() {
        return document.getElementById("sm_workspace");
    }

    function base() {
        const r = root();
        return ((r && r.dataset.base) || "/plugins/scimap").replace(/\/$/, "");
    }

    function nbId() {
        const r = root();
        return (r && r.dataset.notebookId) || "";
    }

    function api(path) {
        return base() + "/api/notebooks/" + encodeURIComponent(nbId()) + path;
    }

    async function json(path, init) {
        const response = await fetch(api(path), init);
        let body = null;
        try { body = await response.json(); } catch (err) { body = null; }
        if (!response.ok || !body || body.success === false) {
            throw new Error((body && body.message) || ("The server answered " + response.status));
        }
        return body;
    }

    async function binary(path) {
        const response = await fetch(api(path));
        if (!response.ok) {
            let message = "The server answered " + response.status;
            try { message = (await response.json()).message || message; } catch (err) { /* keep */ }
            throw new Error(message);
        }
        return window.ScimapEmbed.unpack(await response.arrayBuffer());
    }

    // -- data shared by every Gate step of the page --------------------------

    const shared = { identity: null, identityStamp: null, values: new Map(), figures: new Map(),
        gmm: new Map(), gmmBusy: new Set() };

    /** The step's own data, named on every request: a step on a subset reads, fits and draws the subset's cells,
     *  the ones its Done saves, never All cells (2026-12-11). `stamp` begins with the step's id. */
    function cellOf(stamp) {
        return String(stamp || "").split("|")[0];
    }

    function identity(stamp) {
        if (!shared.identity || shared.identityStamp !== stamp) {
            shared.identityStamp = stamp;
            shared.identity = binary("/embedding/identity?cell=" + encodeURIComponent(cellOf(stamp)))
                .catch((err) => { shared.identity = null; throw err; });
        }
        return shared.identity;
    }

    /** One marker's values per cell, logged when asked, with their maximum (cached). */
    function values(marker, layer, log, stamp) {
        const key = [marker, layer, log ? 1 : 0, stamp].join("|");
        if (!shared.values.has(key)) {
            if (shared.values.size > 16) shared.values.delete(shared.values.keys().next().value);
            shared.values.set(key, binary("/gate/values?marker=" + encodeURIComponent(marker) +
                (layer && layer !== "X" ? "&layer=" + encodeURIComponent(layer) : "") +
                "&cell=" + encodeURIComponent(cellOf(stamp))).then((got) => {
                const raw = got.arrays.values;
                const out = log ? new Float32Array(raw.length) : raw;
                let max = -Infinity;
                let min = Infinity;
                for (let i = 0; i < raw.length; i += 1) {
                    const v = log ? Math.log1p(Math.max(raw[i], 0)) : raw[i];
                    if (log) out[i] = v;
                    if (v > max) max = v;
                    if (v < min) min = v;
                }
                out.max = Number.isFinite(max) ? max : 0;
                out.min = Number.isFinite(min) ? min : 0;
                return out;
            }).catch((err) => { shared.values.delete(key); throw err; }));
        }
        return shared.values.get(key);
    }

    // -- gates a mixture proposes (SCIMAP Pro's tl.gmmGate) ------------------------

    function gmmKey(g, stamp) {
        return [nbId(), g.p.layer || "", g.p.log ? 1 : 0, stamp || ""].join("|");
    }

    /** `{marker: {image: gate}}` known so far for the step's values. */
    function gmmTable(g, stamp) {
        const key = gmmKey(g, stamp);
        if (!shared.gmm.has(key)) {
            if (shared.gmm.size > 8) shared.gmm.delete(shared.gmm.keys().next().value);
            shared.gmm.set(key, {});
        }
        return shared.gmm.get(key);
    }

    /** Ask SCIMAP Pro for these markers' proposals (once each). */
    async function fetchGmm(view, markers) {
        const { g } = view;
        const key = gmmKey(g, view.stamp);
        const table = gmmTable(g, view.stamp);
        const wanted = markers.filter((m) => m && !(m in table) && !shared.gmmBusy.has(key + "|" + m));
        if (!wanted.length) return;
        wanted.forEach((m) => shared.gmmBusy.add(key + "|" + m));
        try {
            const q = new URLSearchParams({ markers: wanted.join(","), log: g.p.log ? "1" : "0", cell: cellOf(view.stamp) });
            if (g.p.layer) q.set("layer", g.p.layer);
            const answer = await json("/gate/gmm?" + q.toString());
            wanted.forEach((m) => { table[m] = (answer.gmm || {})[m] || {}; });
        } finally {
            wanted.forEach((m) => shared.gmmBusy.delete(key + "|" + m));
        }
        if (view.node.isConnected) schedule(view);
    }

    /** The proposal for `marker` on the images a gate goes to: one image's, or
     *  the median of the images' (with `varies`), or null. */
    function proposal(view, marker) {
        const { g } = view;
        const per = gmmTable(g, view.stamp)[marker];
        if (!per) return null;
        const vals = targets(g).map((img) => per[img]).filter((v) => typeof v === "number" && isFinite(v)).sort((a, b) => a - b);
        if (!vals.length) return null;
        const mid = vals.length % 2 ? vals[(vals.length - 1) / 2] : (vals[vals.length / 2 - 1] + vals[vals.length / 2]) / 2;
        return { value: mid, varies: vals.length > 1 && vals[vals.length - 1] - vals[0] > 1e-9, n: vals.length };
    }

    function ungated(g, m) {
        return !(g.p.drafts[m] && Object.keys(g.p.drafts[m]).length) && !images(g).some((img) => stored(g, m, img) !== null);
    }

    /** Whether some image still has no gate for `m`, neither the viewer's nor a change of the person's: what
     *  Auto GMM and Done fetch a proposal for. A gate moved on one image leaves the others to GMM, so this is
     *  asked per image, never of the marker as a whole (2026-12-11: CD45 moved on one piece left every other
     *  image's CD45 ungated after Done). */
    function unfilled(g, m) {
        // Every image of the step, not only those shown now: Done fills them all.
        return ((g.setup && g.setup.images) || []).some((i) => stored(g, m, i.name) === null && !draft(g, m, i.name));
    }

    /** Done with Auto GMM on: the GMM proposal for every marker and image with no gate and no change of the
     *  person's, so a marker only looked at is applied as its plot showed it, never left ungated (owner,
     *  2026-12-10). A gate in the viewer, a moved one and a locked marker are never replaced.
     *  `{marker: {image: draft}}`. */
    function gmmFill(view) {
        const { g } = view;
        if (!g.p.autoGmm || !g.setup || view.stamp === undefined) return {};
        const table = gmmTable(g, view.stamp);
        const all = (g.setup.images || []).map((i) => i.name);
        const out = {};
        (g.setup.markers || []).forEach((m) => {
            const per = table[m];
            if (!per || locked(g, m)) return;
            all.forEach((img) => {
                const v = per[img];
                const d = draft(g, m, img);
                // A GMM fill (`gmm`) follows the proposal when it moves (a split image's pieces now fit as one,
                // 2026-12-11); a gate the person moved is theirs.
                const stale = d && !same(d.value, v) && (d.gmm || (d.gmm === undefined && d.base === null && piecesDiffer(g, m, img)));
                if (typeof v !== "number" || !isFinite(v) || stored(g, m, img) !== null || (d && !stale)) return;
                (out[m] = out[m] || {})[img] = { value: v, base: null, gmm: true };
            });
        });
        return out;
    }

    /** `[{marker, images}]`: markers whose gates in force differ between images on one viewer project, among
     *  those changed. Empty when every viewer project's images agree, which a save needs. */
    function splitGates(g, markers) {
        const list = (g.setup && g.setup.images) || [];
        const byProject = new Map();
        list.forEach((i) => { if (!byProject.has(i.project)) byProject.set(i.project, []); byProject.get(i.project).push(i.name); });
        const out = [];
        markers.forEach((m) => {
            byProject.forEach((names) => {
                if (names.length < 2 || !names.some((img) => draft(g, m, img))) return;
                const vals = names.map((img) => gateOf(g, m, img));
                if (vals.some((v) => !((v === null && vals[0] === null) || same(v, vals[0])))) out.push({ marker: m, images: names });
            });
        });
        return out;
    }

    /** Whether the pieces of `img`'s split image (one viewer image) hold different unsaved gates for `marker`:
     *  ones an earlier Done filled per piece, which the viewer refuses (it keeps one gate for them). */
    function piecesDiffer(g, marker, img) {
        const list = (g.setup && g.setup.images) || [];
        const it = list.find((i) => i.name === img);
        if (!it) return false;
        const vals = list.filter((i) => i.project === it.project).map((i) => draft(g, marker, i.name)).filter(Boolean).map((d) => Number(d.value));
        return vals.length > 1 && vals.some((v) => !same(v, vals[0]));
    }

    /** Markers Done would gate by GMM: proposed and fillable, or ungated with no proposal fetched yet. */
    function gmmPending(view) {
        const { g } = view;
        if (!g.p.autoGmm || !g.setup || view.stamp === undefined) return [];
        const table = gmmTable(g, view.stamp);
        const fill = gmmFill(view);
        return (g.setup.markers || []).filter((m) => m in fill || (!(m in table) && !locked(g, m) && unfilled(g, m)));
    }

    /** The footer's Done: fetch the proposals Auto GMM has not reached yet, take them as changes (one undo
     *  step), then apply every change. */
    async function applyGates(view) {
        const { g, ctx } = view;
        if (g.p.autoGmm && g.setup && view.stamp !== undefined) {
            const key = gmmKey(g, view.stamp);
            const table = gmmTable(g, view.stamp);
            const todo = (g.setup.markers || []).filter((m) => !(m in table) && !locked(g, m) && unfilled(g, m));
            if (todo.length) {
                view.refs.save.disabled = true;
                try {
                    for (let i = 0; i < todo.length; i += 4) await fetchGmm(view, todo.slice(i, i + 4));
                    // Ones Auto GMM was already fetching: wait for them (a minute at most).
                    for (let t = 0; t < 300 && todo.some((m) => shared.gmmBusy.has(key + "|" + m)); t += 1) {
                        await new Promise((r) => setTimeout(r, 200));
                    }
                } catch (err) {
                    ctx.toast("GMM gates could not be proposed: " + err.message);
                    update(view);
                    return null;
                }
            }
        }
        const fill = gmmFill(view);
        if (Object.keys(fill).length) {
            pushUndo(g);
            Object.entries(fill).forEach(([m, per]) => { g.p.drafts[m] = Object.assign(g.p.drafts[m] || {}, per); });
            commit(view);
        }
        if (!changedMarkers(g).length && refreshable(view)) return refreshGates(view);
        return saveGates(view, null);
    }

    /** Done, and for a step opened from Cell types' Edit gates the way back: once the gates are applied (the
     *  run's end, `body`), this step folds and Cell types is recomputed. Nothing to apply goes back at once; a
     *  refusal (a conflict, GMM failing) stays here to be sorted. */
    async function done(view) {
        const { g, cell, ctx } = view;
        const back = ctx.local(cell.id).back || null;
        const started = await applyGates(view);
        if (!back || started === null) return;
        if (started) g.regateAfter = back;
        else finishBack(view, back);
    }

    async function finishBack(view, back) {
        const { cell, ctx } = view;
        ctx.local(cell.id).back = null;
        if (!cell.collapsed) await ctx.op({ op: "set_collapsed", id: cell.id, collapsed: true });
        window.ScimapCells.recompute(back, ctx);
    }

    /** Outdated with nothing new: the data under the step was made again (Prepare, Check quality) after its
     *  gates were applied. Done then counts the applied gates again on the data as it is; Keep as is would keep
     *  the old counts. */
    function refreshable(view) {
        const { g, cell } = view;
        return cell.state === "outdated" && Boolean(g.setup && g.setup.savable)
            && Object.keys((g.setup && g.setup.stored) || {}).length > 0;
    }

    function refreshGates(view) {
        const { g, cell, ctx } = view;
        ctx.setParams(cell.id, { drafts: {}, only: null, refresh: true, images: images(g), layer: g.p.layer,
            log: g.p.log, marker: g.p.marker, markerB: g.p.markerB, mode: g.p.mode,
            revisions: g.setup.revision || {} }, true);
        ctx.run(cell.id);
        return true;
    }

    /** Auto GMM: every marker without a gate, the ones ahead of the user
     *  first, a few at a time so the server stays free for the plots. */
    async function autoGmm(view) {
        const { g } = view;
        const key = gmmKey(g, view.stamp);
        if (!g.p.autoGmm || shared.gmmRunning === key) return;
        shared.gmmRunning = key;
        try {
            for (let round = 0; round < 200; round += 1) {
                if (!g.p.autoGmm || !view.node.isConnected || gmmKey(g, view.stamp) !== key) break;
                const markers = g.setup.markers || [];
                const table = gmmTable(g, view.stamp);
                const from = Math.max(0, markers.indexOf(g.p.marker));
                const order = markers.map((_, i) => markers[(from + i) % markers.length]);
                const todo = order.filter((m) => !(m in table) && unfilled(g, m));
                if (g.p.markerB && !(g.p.markerB in table) && unfilled(g, g.p.markerB)) todo.unshift(g.p.markerB);
                if (!todo.length) break;
                try {
                    await fetchGmm(view, todo.slice(0, 4));
                } catch (err) {
                    view.gmmError = err.message;
                    break;
                }
            }
        } finally {
            if (shared.gmmRunning === key) shared.gmmRunning = null;
        }
    }

    // -- the step's state ------------------------------------------------------

    function state(cell, ctx) {
        const local = ctx.local(cell.id);
        if (!local.gate) {
            const p = cell.params || {};
            local.gate = {
                p: {
                    images: Array.isArray(p.images) ? p.images.slice() : null,
                    mode: p.mode === "each" ? "each" : "same",
                    active: p.active || null,
                    layer: p.layer || null,
                    log: p.log === undefined ? null : Boolean(p.log),
                    marker: p.marker || null,
                    markerB: p.markerB || null,
                    // Whether the person chose the second marker. Until they do it follows the X
                    // marker's partner from the marker graph (setup.pairs). A notebook saved before
                    // this flag kept its second marker as chosen.
                    markerBHand: p.markerBHand === undefined ? Boolean(p.markerB) : Boolean(p.markerBHand),
                    drafts: p.drafts && typeof p.drafts === "object" ? JSON.parse(JSON.stringify(p.drafts)) : {},
                    quadrant: p.quadrant || null,
                    // GMM proposals for every marker without a gate, in the
                    // background (the owner's default: on).
                    autoGmm: p.autoGmm === undefined ? true : Boolean(p.autoGmm),
                },
                showGmm: {},
                undo: [],
                redo: [],
                setup: null,
                setupKey: null,
                viewerAt: {},
                seenRun: (cell.run && cell.run.run_id) || null,
            };
        }
        return local.gate;
    }

    function save(g, cell, ctx, keys) {
        const out = {};
        keys.forEach((k) => { out[k] = g.p[k]; });
        ctx.setParams(cell.id, out);
    }

    const same = (a, b) => a !== null && b !== null && Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a));

    function stored(g, marker, image) {
        const s = g.setup && g.setup.stored && g.setup.stored[marker];
        const v = s ? s[image] : null;
        return v === null || v === undefined ? null : Number(v);
    }

    function draft(g, marker, image) {
        const d = g.p.drafts[marker];
        return d && d[image] ? d[image] : null;
    }

    /** The gate in force on the page: an unsaved change, else the viewer's. */
    function gateOf(g, marker, image) {
        const d = draft(g, marker, image);
        if (d) return d.clear ? null : Number(d.value);
        return stored(g, marker, image);
    }

    /** The image a step opens on, and falls back to: the first with a picture, which gating on the image needs
     *  (2026-12-23: with only Sample_5's image linked, "Gate on the image" asked for Sample_1's). */
    function firstOf(list) {
        const it = list.find((i) => i.picture) || list[0];
        return it ? [it.name] : [];
    }

    function images(g) {
        const list = (g.setup && g.setup.images) || [];
        // A Set, not indexOf per chosen image: with 1,000 chosen, the marker list (which asks per marker) took
        // seconds. The answer is kept until the setup or the choice changes.
        const key = g.p.images;
        if (g._images && g._images.setup === list && g._images.key === key && g._images.n === (key || []).length) return g._images.out;
        const all = new Set(list.map((i) => i.name));
        const chosen = (key || []).filter((i) => all.has(i));
        const out = chosen.length ? chosen : firstOf(list);
        g._images = { setup: list, key, n: (key || []).length, out };
        return out;
    }

    /** The images a moved line changes. One image at a time still moves the pieces of a split image together:
     *  the viewer keeps one gate for them (2026-12-11). */
    function targets(g) {
        const chosen = images(g);
        if (g.p.mode === "each" && chosen.length > 1) {
            const active = chosen.indexOf(g.p.active) >= 0 ? g.p.active : chosen[0];
            const list = (g.setup && g.setup.images) || [];
            const it = list.find((i) => i.name === active);
            if (!it) return [active];
            const together = new Set(list.filter((i) => i.project === it.project).map((i) => i.name));
            return chosen.filter((img) => together.has(img));
        }
        return chosen;
    }

    /** `{value, varies}` for the line of `marker` over the images it moves. */
    function line(g, marker) {
        const vals = targets(g).map((img) => gateOf(g, marker, img)).filter((v) => v !== null);
        if (!vals.length) return { value: null, varies: false };
        if (vals.every((v) => same(v, vals[0]))) return { value: vals[0], varies: false };
        const sorted = vals.slice().sort((a, b) => a - b);
        return { value: sorted[Math.floor(sorted.length / 2)], varies: true };
    }

    function locked(g, marker) {
        const s = g.setup && g.setup.status && g.setup.status[marker];
        return s === "locked" || s === "approved" ? s : null;
    }

    function changedMarkers(g) {
        return Object.keys(g.p.drafts).filter((m) => Object.keys(g.p.drafts[m] || {}).length);
    }

    function draftCount(g) {
        return changedMarkers(g).reduce((sum, m) => sum + Object.keys(g.p.drafts[m]).length, 0);
    }

    /** Drafts whose viewer gate moved since they were made: `[{marker, image, value, viewer}]`. */
    function conflicts(g) {
        const out = [];
        changedMarkers(g).forEach((m) => {
            Object.entries(g.p.drafts[m]).forEach(([img, d]) => {
                const now = stored(g, m, img);
                const was = d.base === undefined ? now : d.base;
                if (!((now === null && was === null) || same(now, was))) {
                    out.push({ marker: m, image: img, value: d.clear ? null : Number(d.value), viewer: now });
                }
            });
        });
        return out;
    }

    /** When this page saw each viewer gate change (`markerimage` -> ms): a stored value unlike the one
     *  the last read of the setup had. The viewer keeps no time per gate, so only a change seen while the page
     *  is open has one. */
    function noteViewerMoves(g, setup) {
        const next = (setup && setup.stored) || {};
        const before = g.storedSeen;
        g.viewerAt = g.viewerAt || {};
        if (before) {
            const now = Date.now();
            new Set([...Object.keys(before), ...Object.keys(next)]).forEach((m) => {
                const a = before[m] || {}, b = next[m] || {};
                new Set([...Object.keys(a), ...Object.keys(b)]).forEach((img) => {
                    const x = a[img] === undefined || a[img] === null ? null : Number(a[img]);
                    const y = b[img] === undefined || b[img] === null ? null : Number(b[img]);
                    if (!((x === null && y === null) || (x !== null && y !== null && same(x, y)))) g.viewerAt[m + "" + img] = now;
                });
            });
        }
        g.storedSeen = JSON.parse(JSON.stringify(next));
    }

    /** The latest gate wins, never a question (owner, 2026-12-22): an unsaved change here whose viewer gate
     *  moved since is kept when it is the later of the two, or when which came first is not known (the move
     *  happened while the page was closed), and dropped for the viewer's when the page saw the viewer move
     *  after the change was made. Returns the markers whose change went to the viewer's. */
    function settleConflicts(g) {
        const dropped = [];
        conflicts(g).forEach((c) => {
            const d = draft(g, c.marker, c.image);
            if (!d) return;
            const seen = (g.viewerAt || {})[c.marker + "" + c.image] || 0;
            // A conflict means the viewer moved after this change was made (its `base` is what the viewer held
            // then), so the viewer's is the later -- also when the move happened with this page closed (the
            // viewer opened in this tab, the usual way; the review of 2026-12-22 found the older change kept).
            // The change wins only when it was made after the page saw the viewer move.
            if (!(seen && d.at && d.at > seen)) {
                delete g.p.drafts[c.marker][c.image];
                if (!dropped.includes(c.marker)) dropped.push(c.marker);
            } else {
                d.base = c.viewer;
            }
        });
        Object.keys(g.p.drafts).forEach((m) => { if (!Object.keys(g.p.drafts[m]).length) delete g.p.drafts[m]; });
        return dropped;
    }

    function settle(view) {
        const { g } = view;
        if (!conflicts(g).length) return;
        const dropped = settleConflicts(g);
        save(g, view.cell, view.ctx, ["drafts"]);
        if (dropped.length) view.ctx.toast("Kept the viewer's newer gate for " + dropped.join(", ") + ".");
    }

    /** Drop the unsaved changes the viewer now holds (a save that took on some
     *  images and not others keeps only the rest). True when any went. */
    function dropSaved(g) {
        let dropped = false;
        // An image the step's data does not hold (a subset none of its cells passed into): its change can never
        // be applied, so it is not "not applied yet" (2026-12-11).
        const held = new Set(((g.setup && g.setup.images) || []).map((i) => i.name));
        changedMarkers(g).forEach((m) => {
            Object.entries(g.p.drafts[m]).forEach(([img, d]) => {
                const now = stored(g, m, img);
                if ((held.size && !held.has(img)) || (d.clear ? now === null : now !== null && same(now, Number(d.value)))) {
                    delete g.p.drafts[m][img];
                    dropped = true;
                }
            });
            if (!Object.keys(g.p.drafts[m]).length) delete g.p.drafts[m];
        });
        return dropped;
    }

    function snapshot(g) {
        return JSON.stringify(g.p.drafts);
    }

    function pushUndo(g) {
        g.undo.push(snapshot(g));
        if (g.undo.length > 200) g.undo.shift();
        g.redo = [];
    }

    /** No gate, said to the viewer: a line above every cell (set_gate's `empty`). */
    function clearValue(view, marker) {
        const vals = view.vals && view.vals[marker];
        const max = vals && Number.isFinite(vals.max) ? vals.max : 1e6;
        return max + Math.max(1e-6, Math.abs(max) * 1e-4);
    }

    /** Move (or clear, `value` null) `marker`'s gate on the images a line moves. */
    function setGate(view, marker, value) {
        const { g } = view;
        if (locked(g, marker)) return;
        const drafts = g.p.drafts;
        targets(g).forEach((img) => {
            const now = stored(g, marker, img);
            const kept = draft(g, marker, img);
            const base = kept ? kept.base : now;
            if (value === null) {
                if (now === null) { if (drafts[marker]) delete drafts[marker][img]; return; }
                drafts[marker] = drafts[marker] || {};
                drafts[marker][img] = { value: clearValue(view, marker), clear: true, base, at: Date.now() };
            } else if (now !== null && same(now, value)) {
                if (drafts[marker]) delete drafts[marker][img];
            } else {
                drafts[marker] = drafts[marker] || {};
                drafts[marker][img] = { value, base, at: Date.now() };
            }
        });
        if (drafts[marker] && !Object.keys(drafts[marker]).length) delete drafts[marker];
    }

    /** Back to the viewer's gate for `marker` (its unsaved change dropped). */
    function resetGate(view, marker) {
        const { g } = view;
        if (!g.p.drafts[marker]) return;
        targets(g).forEach((img) => { delete g.p.drafts[marker][img]; });
        if (!Object.keys(g.p.drafts[marker]).length) delete g.p.drafts[marker];
    }

    function commit(view) {
        const { g } = view;
        save(g, view.cell, view.ctx, ["drafts"]);
        update(view);
        // A gate cleared or reset: its GMM proposal comes, as it does on opening.
        if (g.p.autoGmm && g.setup && view.stamp !== undefined) {
            fetchGmm(view, [g.p.marker, g.p.markerB].filter((m) => m && unfilled(g, m))).catch(() => {});
        }
    }

    // -- counting ----------------------------------------------------------------

    /** Each cell's position in `images(g)` (-1: not shown), cached per selection. */
    function cellImages(view) {
        const { g } = view;
        const key = images(g).join("\u0001");
        if (view.cellImg && view.cellImgKey === key) return view.cellImg;
        // Each row's own image value (a piece of a split image, `_s1`, is no project's name), else its project.
        const own = view.ident.meta.images && view.ident.arrays.image_codes;
        const names = (own ? view.ident.meta.images : view.ident.meta.projects) || [];
        const shown = images(g);
        const codeTo = names.map((nm) => shown.indexOf(nm));
        const codes = own ? view.ident.arrays.image_codes : view.ident.arrays.codes;
        const out = new Int16Array(codes.length);
        for (let i = 0; i < codes.length; i += 1) {
            const c = codes[i];
            out[i] = c < codeTo.length ? codeTo[c] : -1;
        }
        view.cellImg = out;
        view.cellImgKey = key;
        return out;
    }

    /** Per shown image: cells, and positive for `marker` (null: no gate). */
    function count(view, marker) {
        const { g } = view;
        const vals = view.vals[marker];
        if (!vals) return null;
        const shown = images(g);
        const gates = shown.map((img) => gateOf(g, marker, img));
        const cells = new Array(shown.length).fill(0);
        const pos = new Array(shown.length).fill(0);
        const where = cellImages(view);
        for (let i = 0; i < where.length; i += 1) {
            const k = where[i];
            if (k < 0) continue;
            cells[k] += 1;
            const t = gates[k];
            if (t !== null && vals[i] > t) pos[k] += 1;
        }
        const per = {};
        let total = 0;
        let positive = 0;
        let within = 0;   // the cells of the images with a gate: the share is of those
        let gated = false;
        shown.forEach((img, k) => {
            per[img] = { cells: cells[k], positive: gates[k] === null ? null : pos[k], gate: gates[k] };
            total += cells[k];
            if (gates[k] !== null) { positive += pos[k]; within += cells[k]; gated = true; }
        });
        return { per, cells: gated ? within : total, positive: gated ? positive : null };
    }

    /** The four quadrants of A against B: `{pp, pn, np, nn, cells}`. */
    function quadrants(view, markerA, markerB) {
        const { g } = view;
        const a = view.vals[markerA];
        const b = view.vals[markerB];
        if (!a || !b) return null;
        const shown = images(g);
        const ga = shown.map((img) => gateOf(g, markerA, img));
        const gb = shown.map((img) => gateOf(g, markerB, img));
        const q = { pp: 0, pn: 0, np: 0, nn: 0, cells: 0 };
        const where = cellImages(view);
        for (let i = 0; i < where.length; i += 1) {
            const k = where[i];
            if (k < 0) continue;
            q.cells += 1;
            const pa = ga[k] !== null && a[i] > ga[k];
            const pb = gb[k] !== null && b[i] > gb[k];
            if (pa) { if (pb) q.pp += 1; else q.pn += 1; } else if (pb) q.np += 1; else q.nn += 1;
        }
        return q;
    }

    /** The chosen quadrant's cells over every row of the working file. */
    function quadrantRows(view, which) {
        const { g } = view;
        const a = view.vals[g.p.marker];
        const b = view.vals[g.p.markerB];
        const shown = images(g);
        const ga = shown.map((img) => gateOf(g, g.p.marker, img));
        const gb = shown.map((img) => gateOf(g, g.p.markerB, img));
        const where = cellImages(view);
        const rows = new Uint8Array(where.length);
        for (let i = 0; i < where.length; i += 1) {
            const k = where[i];
            if (k < 0) continue;
            const key = (ga[k] !== null && a[i] > ga[k] ? "p" : "n") + (gb[k] !== null && b[i] > gb[k] ? "p" : "n");
            if (key === which) rows[i] = 1;
        }
        return rows;
    }

    function pct(part, whole) {
        if (!whole || part === null) return "—";
        const v = (100 * part) / whole;
        return v.toFixed(v < 10 ? 2 : 1) + "%";
    }

    function fmt(v) {
        if (v === null || v === undefined || !Number.isFinite(v)) return "";
        const a = Math.abs(v);
        return a >= 1000 ? v.toFixed(0) : a >= 100 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : v.toPrecision(3);
    }

    // -- the body ------------------------------------------------------------------

    function body(cell, ctx) {
        const g = state(cell, ctx);
        // A run that finished since: its gates are the viewer's now.
        const runId = cell.run && cell.run.status === "done" ? cell.run.run_id : null;
        if (runId && runId !== g.seenRun) {
            g.seenRun = runId;
            g.setupKey = null;
            const p = cell.params || {};
            g.p.drafts = p.drafts && typeof p.drafts === "object" ? JSON.parse(JSON.stringify(p.drafts)) : {};
            g.undo = [];
            g.redo = [];
            if (g.viewAfter) {
                g.viewAfter = false;
                setTimeout(() => openViewer({ g, cell, ctx, vals: {} }), 0);
            }
            if (g.regateAfter) {
                const back = g.regateAfter;
                g.regateAfter = null;
                setTimeout(() => finishBack({ g, cell, ctx }, back), 0);
            }
        }
        const node = h("div.sm-gate", { "data-gate": cell.id, tabindex: "-1" });
        const view = { node, g, cell, ctx, vals: {}, refs: {} };
        node.append(h("div.sm-gate-loading.sm-muted", null, "Reading the gates…"));
        load(view).catch((err) => failed(view, err));
        return node;
    }

    function failed(view, err) {
        const { node, g, cell, ctx } = view;
        node.innerHTML = "";
        node.append(h("div.sm-failure", null, h("p", null, err.message),
            h("div.sm-failure-actions", null, button("Try again", { onclick: () => { g.setupKey = null; ctx.rerender(cell.id); } }))));
    }

    async function load(view) {
        const { g, ctx } = view;
        const stamp = (ctx.working() || {}).mtime || ctx.stamp() || "";
        const key = [g.p.layer || "", g.p.log === null ? "" : g.p.log ? 1 : 0, stamp, g.gatesStamp || ""].join("|");
        if (g.setupKey !== key || !g.setup) {
            const query = new URLSearchParams({ cell: view.cell.id });
            if (g.p.layer) query.set("layer", g.p.layer);
            if (g.p.log !== null) query.set("log", g.p.log ? "1" : "0");
            const answer = await json("/gate/setup?" + query.toString());
            noteViewerMoves(g, answer.setup);
            g.setup = answer.setup;
            g.setupKey = key;
            if (!g.p.layer) g.p.layer = g.setup.layer;
            if (g.p.log === null) g.p.log = Boolean(g.setup.log);
            const markers = g.setup.markers || [];
            const gated = (m) => Boolean(g.setup.stored && g.setup.stored[m]);
            if (!markers.includes(g.p.marker)) {
                g.p.marker = markers.find(gated) || markers.find((m) => !NUCLEAR.test(m)) || markers[0] || null;
            }
            const second = openingB(g.setup, g.p);
            g.p.markerB = second.markerB;
            g.p.markerBHand = second.hand;
            if (dropSaved(g) | syncRun(g, view.cell)) save(g, view.cell, ctx, ["drafts"]);
            if (g.p.log && layerLogged(g, g.p.layer) && !Object.keys(g.p.drafts).length) {
                // Saved before Log knew the values were log-scaled: read them once, not twice.
                g.logBefore = true;
                g.p.log = false;
                save(g, view.cell, ctx, ["log"]);
                return load(view);
            }
        }
        // The step's id first (`cellOf`), then its data's own stamp: a subset rebuilt reads new values.
        view.stamp = [view.cell.id, stamp, g.setup.data_stamp || ""].join("|");
        paint(view);
    }

    function paint(view) {
        const { node, g } = view;
        const keepScroll = view.refs.list ? view.refs.list.scrollTop : null;
        // The plots' heights, held while the next ones draw: the step never
        // shrinks and grows back, so the page does not jump under the pointer.
        const keepHeight = {};
        ["dist", "two"].forEach((k) => { if (view.refs[k] && view.refs[k].wrap) keepHeight[k] = view.refs[k].wrap.offsetHeight; });
        node.innerHTML = "";
        view.refs = {};
        node.append(top(view), bar(view));
        // Notices a button opens (why a save is refused, an unsaved gate
        // before the viewer, a layer switch): a row in the step, where the
        // eye is, never a float that lands in a side panel.
        view.refs.notice = h("div.sm-gate-notice-slot", { "aria-live": "polite" });
        node.append(view.refs.notice);
        settle(view);
        const conflict = conflicts(g);
        if (conflict.length) node.append(conflictNote(view, conflict));
        node.append(h("div.sm-gate-grid" + (g.p.markerB ? "" : ".is-one"), null, markerList(view), plotCard(view, "dist"),
            g.p.markerB ? plotCard(view, "two") : null));
        view.refs.strip = strip(view);
        const acts = saveActs(view);
        node.append(h("div.sm-gate-under", null, view.refs.strip, acts.edit));
        if (images(g).length > 1) node.append(imageTable(view));
        view.refs.foot = h("div.sm-gate-foot", { hidden: true });
        node.append(view.refs.foot);
        // The step's footer, last (owner, 2026-12-06): saving is the Gate step's run.
        node.append(acts.bar);
        ["dist", "two"].forEach((k) => {
            if (keepHeight[k] && view.refs[k] && !view.refs[k].div) view.refs[k].wrap.style.minHeight = keepHeight[k] + "px";
        });
        if (keepScroll !== null && view.refs.list) view.refs.list.scrollTop = keepScroll;
        keys(view);
        loadData(view);
    }

    async function loadData(view) {
        const { g } = view;
        const wanted = [g.p.marker, g.p.markerB].filter(Boolean);
        try {
            const [ident, ...vals] = await Promise.all([identity(view.stamp),
                ...wanted.map((m) => values(m, g.p.layer, g.p.log, view.stamp))]);
            view.ident = ident;
            wanted.forEach((m, i) => { view.vals[m] = vals[i]; });
            update(view);
            if (g.p.autoGmm && g.setup) {
                // The markers on screen first, then the rest in the background.
                fetchGmm(view, wanted.filter((m) => unfilled(g, m))).catch(() => {});
                autoGmm(view);
            }
        } catch (err) {
            if (view.refs.dist) view.refs.dist.note.textContent = err.message;
        }
    }

    // -- top -------------------------------------------------------------------------

    /** The step's first action, gating on the image, and one line of guidance. */
    function top(view) {
        const go = button("Gate on the image (preferred)", { kind: "primary", icon: "image", class: "sm-gate-go",
            onclick: (e) => viewInViewer(view, e.currentTarget) });
        // Guided analysis points at it (scimapGuide.js, `gate.viewer`).
        go.setAttribute("data-guide", "gate.viewer");
        return h("div.sm-gate-top", null, go,
            h("p.sm-gate-guide", null, "Set a gate for every marker, ideally for each image. " +
                "A marker left ungated is gated automatically by GMM (Gaussian mixture)."));
    }

    // -- bar -------------------------------------------------------------------------

    /** A labelled field that opens a picker, and closes it on a second click. */
    function picker(label, text, open, iconName) {
        const f = UI().field({
            label, text,
            onOpen: (anchor) => {
                if (UI().isOpen(anchor)) { UI().close(); return; }
                open(anchor);
            },
        });
        return h("span.sm-gate-pick", null, iconName ? icon(iconName, "xs") : null,
            h("span.sm-gate-lab", null, label), f.node);
    }

    function bar(view) {
        const { g, cell, ctx } = view;
        const all = g.setup.images || [];
        const chosen = images(g);
        const parts = [];
        parts.push(picker(all.length > 1 ? "Images" : "Image", chosen.length === 1 ? chosen[0] : chosen.length + " images",
            (anchor) => UI().pickList(anchor, {
                title: "Images", noun: "images", multiple: all.length > 1,
                items: all.map((i) => ({ value: i.name, label: i.name })),
                value: all.length > 1 ? chosen : chosen[0],
                reanchor: () => view.node.querySelector('.sm-ui-field[aria-label="Images"], .sm-ui-field[aria-label="Image"]'),
                onChange: (value) => {
                    g.p.images = Array.isArray(value) ? value : [value];
                    if (!g.p.images.length) g.p.images = firstOf(all);
                    save(g, cell, ctx, ["images"]);
                    paint(view);
                },
            }), "image"));
        if (chosen.length > 1) {
            const mode = UI().segmented({
                label: "One gate for the images, or one each", value: g.p.mode,
                choices: [{ value: "same", label: "Same for all" }, { value: "each", label: "Each image" }],
                onChange: (v) => { g.p.mode = v; save(g, cell, ctx, ["mode"]); paint(view); },
            });
            parts.push(mode.node);
        }
        const layers = g.setup.layers || [];
        const layerLabel = (name) => (layers.find((l) => l.name === name) || {}).label || name;
        const values = picker("Values", layerLabel(g.p.layer), (anchor) => UI().pickList(anchor, {
            title: "Values to gate on", noun: "layers",
            items: layers.map((l) => ({ value: l.name, label: l.label + (l.hint ? " · " + l.hint : "") +
                (l.savable === false ? " · explore only" : "") })),
            value: g.p.layer,
            onChange: (v) => changeLayer(view, anchor, v),
        }), "layers");
        // Values gates can't be saved from: said beside the control, and kept with it on a wrap.
        parts.push(g.setup.savable ? values : h("span.sm-gate-values", null, values, exploreOnly(view)));
        const logToggle = UI().toggle({ label: "Log", on: g.p.log, onChange: (on) => changeLog(view, on) });
        // Values already log-scaled: Log is off and stays off (no log taken twice).
        const preLogged = layerLogged(g, g.p.layer) && !g.p.log;
        logToggle.node.disabled = preLogged;
        parts.push(h("label.sm-gate-log" + (preLogged ? ".is-off" : ""), preLogged ? { "data-tooltip": "Already log-scaled" } : null,
            logToggle.node, h("span", null, "Log")));
        const gmmToggle = UI().toggle({ label: "Auto GMM", on: g.p.autoGmm, onChange: (on) => {
            g.p.autoGmm = on;
            save(g, cell, ctx, ["autoGmm"]);
            if (on) autoGmm(view);
            schedule(view);
        } });
        parts.push(h("label.sm-gate-log", { "data-tooltip": "Propose a gate by GMM for every marker without one, ahead of you" },
            gmmToggle.node, h("span", null, "GMM")));
        // Every image's curve on the distribution in one switch; off goes back to the images picked before.
        if (all.length > 1) {
            const everyOn = chosen.length === all.length;
            const allToggle = UI().toggle({ label: "All images", on: everyOn, onChange: (on) => {
                if (on) {
                    g.prevImages = chosen.slice();
                    g.p.images = all.map((i) => i.name);
                } else {
                    const before = (g.prevImages || []).filter((name) => all.some((i) => i.name === name));
                    g.p.images = before.length && before.length < all.length ? before : firstOf(all);
                }
                save(g, cell, ctx, ["images"]);
                paint(view);
            } });
            parts.push(h("label.sm-gate-log", { "data-tooltip": "Overlay every image's distribution, one curve each" },
                allToggle.node, h("span", null, "All images")));
        }
        return h("div.sm-gate-bar", null, parts);
    }

    /** `edit`: undo, redo, reset and the Auto-saved tag, on the row of gates under the plots. `bar`: the step's
     *  footer (`stepBar`), its primary Done, which applies every changed gate. */
    function saveActs(view) {
        const { g, cell, ctx } = view;
        const C = window.ScimapCells;
        const undo = iconAct("undo", "Undo  ⌘Z", () => undoRedo(view, "undo"));
        const redo = iconAct("redo", "Redo  ⇧⌘Z", () => undoRedo(view, "redo"));
        const reset = button("Reset", { icon: "refresh", class: "sm-gate-quiet sm-gate-squeeze", aria: "Reset", title: "Back to the viewer's gates",
            onclick: () => {
                if (!draftCount(g)) return;
                pushUndo(g);
                g.p.drafts = {};
                commit(view);
            } });
        // A moved gate is kept with the step at once (the drafts): the tag says so, and Done applies every changed
        // gate to the viewer and the steps after this one. No Save to look for (owner, 2026-12-10).
        const auto = h("span.sm-gate-auto", { hidden: true,
            "data-tooltip": "Your gate moves are kept as you make them. Done applies them to the viewer and the next steps." },
        icon("check", "xs"), h("span", null, "Auto-saved"));
        // Opened from Cell types' Edit gates (`back`): Done also folds this step and recomputes that one.
        const back = ctx.local(cell.id).back || null;
        const saveBtn = C.runButton("Done", () => done(view), { icon: "check" });
        view.refs.undo = undo;
        view.refs.redo = redo;
        view.refs.reset = reset;
        view.refs.save = saveBtn;
        view.refs.auto = auto;
        saveBtn.disabled = true;      // until update() has counted the drafts
        return { edit: h("div.sm-gate-save", null, h("span.sm-gate-acts", null, undo, redo, reset), auto),
            bar: C.stepBar(cell, ctx, { primary: saveBtn,
                hint: back ? "Done applies your gates and recomputes the cell types" : "" }) };
    }

    function iconAct(name, label, onclick) {
        return h("button.sm-icon-btn.sm-gate-ib", { type: "button", "aria-label": label.split("  ")[0],
            "data-tooltip": label, onclick }, icon(name));
    }

    /** A popover that a second click on its trigger closes. */
    function toggleTip(view, anchor, make) {
        const slot = view.refs.notice;
        if (!slot) return;
        const shut = () => {
            slot.textContent = "";
            if (slot.__anchor) slot.__anchor.setAttribute("aria-expanded", "false");
            slot.__anchor = null;
        };
        if (slot.__anchor === anchor && slot.firstChild) { shut(); return; }
        shut();
        const row = make(shut);
        row.classList.add("sm-gate-notice");
        row.append(h("button.sm-gate-x.sm-gate-notice-x", { type: "button", "aria-label": "Close", onclick: shut }, icon("x", "xs")));
        slot.append(row);
        slot.__anchor = anchor;
        anchor.setAttribute("aria-expanded", "true");
    }

    /** Values gates cannot be saved from, chosen on purpose: said quietly beside
     *  Values (the reason as its tooltip), with the switch to values that can. */
    function exploreOnly(view) {
        const { g } = view;
        const to = g.setup.switch;
        const layers = g.setup.layers || [];
        const label = to ? ((layers.find((l) => l.name === to.layer) || {}).label || to.layer) : "";
        return h("span.sm-gate-explore", null,
            h("span.sm-muted", { "data-tooltip": g.setup.reason || "Gates on these values can't go back to the viewer." },
                "Explore only: not saved"),
            to ? h("button.sm-ui-link.sm-gate-switch", { type: "button", onclick: (e) => switchValues(view, e.currentTarget, to) },
                "Use " + label) : null);
    }

    /** One click to values the gates can be saved from. */
    function switchValues(view, anchor, to) {
        const { g, cell, ctx } = view;
        const go = () => {
            g.p.layer = to.layer;
            g.p.log = Boolean(to.log);
            g.logBefore = undefined;
            g.p.drafts = {};
            g.undo = [];
            g.redo = [];
            save(g, cell, ctx, ["layer", "log", "drafts"]);
            g.setupKey = null;
            load(view).catch((err) => failed(view, err));
        };
        if (draftCount(g)) confirmPop(view, anchor, "Gates not applied yet are on " + g.p.layer + ". Switching drops them.", "Drop and switch", go);
        else go();
    }

    function confirmPop(view, anchor, text, okLabel, ok) {
        toggleTip(view, anchor, (close) => h("div.sm-gate-pop", { role: "dialog", "aria-label": text },
            h("p", null, text),
            h("div.sm-gate-pop-acts", null,
                button("Cancel", { onclick: close }),
                button(okLabel, { kind: "primary", onclick: () => { close(); ok(); } }))));
    }

    /** Whether a layer holds log-scaled values (setup's `logged`, server/gatestep.logged). */
    function layerLogged(g, name) {
        const l = ((g.setup && g.setup.layers) || []).find((x) => x.name === name);
        return Boolean(l && l.logged);
    }

    function changeLayer(view, anchor, v) {
        const { g, cell, ctx } = view;
        if (v === g.p.layer) return;
        const go = () => {
            g.p.layer = v;
            g.p.drafts = {};
            g.undo = [];
            g.redo = [];
            // Onto log-scaled values Log turns off; back on others it is as it was.
            if (layerLogged(g, v)) {
                if (g.logBefore === undefined) g.logBefore = g.p.log;
                g.p.log = false;
            } else if (g.logBefore !== undefined) {
                g.p.log = g.logBefore;
                g.logBefore = undefined;
            }
            save(g, cell, ctx, ["layer", "drafts", "log"]);
            g.setupKey = null;
            load(view).catch((err) => failed(view, err));
        };
        if (draftCount(g)) {
            confirmPop(view, anchor, "Gates not applied yet are on " + g.p.layer + ". Switching drops them.", "Drop and switch", go);
        } else {
            go();
        }
    }

    /** Log on or off: the gates are the same cells, so their numbers convert. */
    function changeLog(view, on) {
        const { g, cell, ctx } = view;
        const to = on ? (v) => Math.log1p(Math.max(v, 0)) : (v) => Math.expm1(v);
        const convert = (drafts) => {
            Object.values(drafts).forEach((per) => Object.values(per).forEach((d) => {
                d.value = to(Number(d.value));
                if (d.base !== null && d.base !== undefined) d.base = to(Number(d.base));
            }));
            return drafts;
        };
        g.p.drafts = convert(g.p.drafts);
        g.undo = g.undo.map((s) => JSON.stringify(convert(JSON.parse(s))));
        g.redo = g.redo.map((s) => JSON.stringify(convert(JSON.parse(s))));
        g.p.log = on;
        save(g, cell, ctx, ["log", "drafts"]);
        g.setupKey = null;
        load(view).catch((err) => failed(view, err));
    }

    function undoRedo(view, which) {
        const { g } = view;
        const from = which === "undo" ? g.undo : g.redo;
        const to = which === "undo" ? g.redo : g.undo;
        if (!from.length) return;
        to.push(snapshot(g));
        g.p.drafts = JSON.parse(from.pop());
        commit(view);
    }

    // -- markers ---------------------------------------------------------------------

    function markerState(g, m, view) {
        if (g.p.drafts[m] && Object.keys(g.p.drafts[m]).length) return "d";
        const at = g.viewerAt[m];
        if (at && Date.now() - at < 10 * 60 * 1000) return "v";
        if (images(g).some((img) => stored(g, m, img) !== null)) return "g";
        return g.p.autoGmm && view && proposal(view, m) ? "p" : "";
    }

    const STATE_WORDS = { d: "changed, not applied yet", v: "changed in the viewer", g: "gated",
        p: "not gated; a GMM gate is proposed", "": "not gated" };

    function markerTitle(g, m, st) {
        return m + " · " + (locked(g, m) ? locked(g, m) + " in the viewer" : STATE_WORDS[st]) + "\nShift-click: the second marker";
    }

    function markerList(view) {
        const { g } = view;
        const markers = g.setup.markers || [];
        const list = h("div.sm-gate-markers", { role: "listbox", "aria-label": "Markers" });
        const rows = [];
        const search = h("input.sm-gate-search-in", { type: "text", placeholder: "Search markers", "aria-label": "Search markers",
            autocomplete: "off", spellcheck: "false",
            oninput: () => {
                const q = search.value.trim().toLowerCase();
                rows.forEach(([m, row]) => { row.hidden = Boolean(q) && m.toLowerCase().indexOf(q) < 0; });
            } });
        markers.forEach((m) => {
            const st = markerState(g, m, view);
            const row = h("button.sm-gate-mk" + (m === g.p.marker ? ".is-x" : "") + (m === g.p.markerB ? ".is-y" : ""), {
                type: "button", role: "option", "aria-selected": m === g.p.marker ? "true" : "false",
                title: markerTitle(g, m, st),
                onclick: (e) => (e.shiftKey ? pickY(view, m) : pickX(view, m)),
            }, h("span.sm-gate-mk-name", null, m), locked(g, m) ? icon("lock", "xs") : null,
            h("i.sm-gate-dot" + (st ? ".is-" + st : ""), { "aria-hidden": "true" }));
            rows.push([m, row]);
            list.append(row);
        });
        view.refs.list = list;
        view.refs.markerRows = rows;
        requestAnimationFrame(() => revealActive(view));
        return h("div.sm-gate-side", null, h("label.sm-gate-search", null, icon("search", "xs"), search), list);
    }

    /** Scroll the marker list to the X marker when it is out of view (the list
     *  takes the plots' height, so this runs again once they are drawn). */
    function revealActive(view) {
        const list = view.refs.list;
        const on = list && list.querySelector(".is-x");
        if (!on || !list.isConnected || !list.clientHeight) return;
        const top = on.offsetTop - list.offsetTop;
        // The least movement that shows it: a step to the next marker moves
        // the list by one row, not to the middle.
        const pad = 4;
        if (top < list.scrollTop) list.scrollTop = Math.max(0, top - pad);
        else if (top + on.offsetHeight > list.scrollTop + list.clientHeight) {
            list.scrollTop = top + on.offsetHeight - list.clientHeight + pad;
        }
    }

    function pickX(view, m) {
        const { g, cell, ctx } = view;
        if (!m || m === g.p.marker) return;
        if (m === g.p.markerB) g.p.markerB = g.p.marker;
        g.p.marker = m;
        g.p.markerB = followB(g.setup, g.p);
        g.p.quadrant = null;
        save(g, cell, ctx, ["marker", "markerB", "markerBHand", "quadrant"]);
        navigate(view, true);
    }

    function pickY(view, m) {
        const { g, cell, ctx } = view;
        if (!m || m === g.p.markerB) return;
        const xMoved = m === g.p.marker;
        if (xMoved) g.p.marker = g.p.markerB;
        g.p.markerB = m;
        g.p.markerBHand = true;
        g.p.quadrant = null;
        save(g, cell, ctx, ["marker", "markerB", "markerBHand", "quadrant"]);
        navigate(view, xMoved);
    }

    /** The marker graph's partners for `m` that are on the panel, best first (SCIMAP Pro's
     *  `sm.ai.gatePairs`, through setup): `[{a, b, why, source, confidence}]`. None without them. */
    function partners(g, m) {
        return partnersIn(g.setup, m);
    }

    function partnersIn(setup, m) {
        const markers = (setup && setup.markers) || [];
        const rows = (setup && setup.pairs && setup.pairs[m]) || [];
        return rows.filter((r) => r && r.b !== m && markers.includes(r.b));
    }

    /** The second marker when the step opens: `{markerB, hand}`. One the person chose is kept;
     *  otherwise X's first partner from the marker graph; with none, a gated marker that is not a
     *  nuclear stain, then any other marker (the default before the graph's pairs). */
    function openingB(setup, p) {
        const markers = setup.markers || [];
        const invalid = !markers.includes(p.markerB) || p.markerB === p.marker;
        const hand = invalid ? false : Boolean(p.markerBHand);
        const partner = partnersIn(setup, p.marker)[0];
        if (!hand && partner) return { markerB: partner.b, hand };
        if (!invalid) return { markerB: p.markerB, hand };
        const gated = (m) => Boolean(setup.stored && setup.stored[m]);
        const other = (m) => m !== p.marker && !NUCLEAR.test(m);
        return { markerB: markers.find((m) => other(m) && gated(m)) || markers.find(other) ||
            markers.find((m) => m !== p.marker) || null, hand: false };
    }

    /** The second marker after X changed to `p.marker`: X's first partner unless the person chose
     *  the second marker (or X has no partner on the panel). */
    function followB(setup, p) {
        const partner = p.markerBHand ? null : partnersIn(setup, p.marker)[0];
        return partner ? partner.b : p.markerB;
    }

    /** The graph's pair for X against Y (either way round), or null. */
    function pairOf(g, a, b) {
        if (!a || !b) return null;
        return partners(g, a).find((r) => r.b === b) || partners(g, b).find((r) => r.b === a) || null;
    }

    /** The second-marker list: X's partners first, under "Usually separate from X", then the rest. */
    function yItems(g) {
        const rest = (g.setup.markers || []).filter((x) => x !== g.p.marker);
        const first = partners(g, g.p.marker).map((r) => r.b).filter((b) => rest.includes(b));
        if (!first.length) return rest;
        const near = "Usually separate from " + g.p.marker;
        return first.map((v) => ({ value: v, label: v, group: near }))
            .concat(rest.filter((v) => !first.includes(v)).map((v) => ({ value: v, label: v, group: "Other markers" })));
    }

    /** The next marker (by `step`) in list order, skipping `skip`. */
    function neighbour(g, from, step, skip) {
        const markers = g.setup.markers || [];
        let i = markers.indexOf(from);
        for (let k = 0; k < markers.length; k += 1) {
            i = (i + step + markers.length) % markers.length;
            if (markers[i] !== skip) return markers[i];
        }
        return from;
    }

    function swap(view) {
        const { g, cell, ctx } = view;
        if (!g.p.markerB) return;
        [g.p.marker, g.p.markerB] = [g.p.markerB, g.p.marker];
        g.p.quadrant = null;
        save(g, cell, ctx, ["marker", "markerB", "quadrant"]);
        navigate(view, true);
    }

    // -- plots -----------------------------------------------------------------------

    function chevrons(view, which, label) {
        const { g } = view;
        const move = (step) => (which === "x"
            ? pickX(view, neighbour(g, g.p.marker, step, g.p.markerB))
            : pickY(view, neighbour(g, g.p.markerB, step, g.p.marker)));
        return h("span.sm-gate-nav", null,
            h("button.sm-gate-chev", { type: "button", "aria-label": "Previous " + label, "data-tooltip": "Previous " + label,
                onclick: () => move(-1) }, icon("chevL", "xs")),
            h("button.sm-gate-chev", { type: "button", "aria-label": "Next " + label, "data-tooltip": "Next " + label,
                onclick: () => move(1) }, icon("chevR", "xs")));
    }

    function plotCard(view, which) {
        const head = h("div.sm-gate-ph");
        const host = h("div.sm-gate-fig");
        const overlay = h("div.sm-gate-ov");
        const note = h("p.sm-muted.sm-gate-drawing", null, "Drawing…");
        // The pointer's image, when the distribution draws one curve per image (no legend).
        const readout = which === "dist" ? h("div.sm-gate-readout", { hidden: true, "aria-hidden": "true" }) : null;
        const wrap = h("div.sm-gate-figwrap.is-drawing", null, host, overlay, note, readout);
        // On the biplot's head: the relation the marker graph gives the pair, in one word.
        const pair = which === "two" ? h("span.sm-gate-rel", { hidden: true }) : null;
        view.refs[which] = { head, host, overlay, note, wrap, pair, readout };
        fillHead(view, which);
        drawFigure(view, which);
        if (readout) hoverImages(view, which);
        // Guided analysis points at a plot by `gate.plot:dist` or `gate.plot:2d`.
        return h("div.sm-gate-plot", { "data-guide": "gate.plot:" + (which === "two" ? "2d" : which) }, head, wrap);
    }

    /** Above this share of cells positive for both markers of a pair, the biplot says so. */
    const BOTH_SHARE = 0.05;

    /** The relation chip when X and Y are a pair from the marker graph ("Exclusive"), its tooltip
     *  the graph's reason, and the both-positive share (Computed) from the quadrant counts `q`. */
    function fillPair(view, q) {
        const { g } = view;
        const ref = view.refs.two;
        if (!ref || !ref.pair) return;
        const pair = pairOf(g, g.p.marker, g.p.markerB);
        const chip = ref.pair;
        chip.textContent = "";
        chip.hidden = !pair;
        chip.classList.remove("is-warn");
        if (!pair) return;
        // The graph's pairs are exclusive today; a pair it marks co-expressed reads so.
        const together = /co-?express/i.test(String(pair.relation || ""));
        const word = together ? "Co-expressed" : "Exclusive";
        let tip = (pair.why || (together ? "These markers mark the same cells" : "These markers mark cells that don't overlap"))
            + " (" + (pair.source || "marker graph") + (pair.confidence ? ", " + pair.confidence + " confidence" : "") + ")";
        chip.append(word);
        const share = q && q.cells ? q.pp / q.cells : 0;
        if (!together && share > BOTH_SHARE) {
            const pct = Math.round(100 * share);
            const said = (pct < 1 ? "<1" : String(pct)) + "%";
            chip.classList.add("is-warn");
            chip.append(h("span.sm-gate-rel-n", null, said + " both"));
            tip += ". Computed: " + said + " are positive for both: check the gates or segmentation.";
        }
        chip.setAttribute("data-tooltip", tip);
    }

    function fillHead(view, which) {
        const { g } = view;
        const head = view.refs[which].head;
        head.textContent = "";
        if (which === "dist") {
            // Element.append writes a null as "null": the chip only when there is one.
            const chip = imagesChip(view);
            head.append(h("span.sm-gate-axis.is-x", null, h("b", null, g.p.marker)), chevrons(view, "x", "marker"),
                ...(chip ? [chip] : []), h("span.sm-spacer"),
                h("button.sm-icon-btn.sm-gate-ib", { type: "button", "aria-label": "Propose a gate (GMM)",
                    "data-tooltip": "Propose a gate (GMM)", "aria-pressed": g.showGmm[g.p.marker] ? "true" : "false",
                    onclick: (e) => {
                        const m = g.p.marker;
                        g.showGmm[m] = !g.showGmm[m];
                        e.currentTarget.setAttribute("aria-pressed", g.showGmm[m] ? "true" : "false");
                        if (g.showGmm[m]) fetchGmm(view, [m]).catch((err) => view.ctx.toast(err.message));
                        schedule(view);
                    } }, icon("wand")));
            return;
        }
        const yPick = UI().field({
            label: "Second marker", text: g.p.markerB,
            onOpen: (anchor) => {
                if (UI().isOpen(anchor)) { UI().close(); return; }
                UI().pickList(anchor, {
                    title: "Against", noun: "markers",
                    items: yItems(g), value: g.p.markerB,
                    onChange: (v) => pickY(view, v),
                });
            },
        });
        fillPair(view, null);
        // The X marker steps on the distribution's head; here only the second marker does
        // (its arrows and X's name give way on a narrow step, so the head stays one line).
        const yNav = chevrons(view, "y", "second marker");
        yNav.classList.add("is-y");
        head.append(h("span.sm-gate-axis.is-x.sm-gate-two-x", null, h("b", null, g.p.marker)),
            h("span.sm-muted.sm-gate-vs", null, "vs"), h("span.sm-gate-axis.is-y", null, yPick.node), yNav,
            view.refs.two.pair, h("span.sm-spacer"),
            h("button.sm-icon-btn.sm-gate-ib", { type: "button", "aria-label": "Swap the axes", "data-tooltip": "Swap the axes  S",
                onclick: () => swap(view) }, icon("swap")));
    }

    // -- several images on the distribution: a chip, and the image under the pointer --------

    /** `{image: colour}` of the distribution's curves, once it is drawn. */
    function curveColors(view) {
        const div = view.refs.dist && view.refs.dist.div;
        const out = {};
        ((div && div._fullData) || []).forEach((t) => {
            if (t && t.name) out[t.name] = (t.line && t.line.color) || (t.marker && t.marker.color) || "";
        });
        return out;
    }

    /** "4 images" with the curves' colours; the names on hover. Nothing for one image. */
    function imagesChip(view) {
        const shown = images(view.g);
        if (shown.length < 2) { view.refs.imgs = null; return null; }
        const chip = h("span.sm-gate-imgs", { tabindex: "0", "aria-label": shown.length + " images: " + shown.join(", ") });
        view.refs.imgs = chip;
        paintImagesChip(view);
        return chip;
    }

    function paintImagesChip(view) {
        const chip = view.refs.imgs;
        if (!chip) return;
        const shown = images(view.g);
        const colors = curveColors(view);
        const dot = (img) => h("i.sm-gate-imgs-dot", { style: colors[img] ? { background: colors[img] } : null });
        chip.textContent = "";
        chip.append(h("span.sm-gate-imgs-dots", { "aria-hidden": "true" }, shown.slice(0, 5).map(dot)),
            shown.length + " images",
            h("span.sm-gate-imgs-list", { "aria-hidden": "true" }, shown.map((img) => h("span", null, dot(img), img))));
    }

    /** The curve nearest the pointer names its image beside it (the plot has no legend). */
    function hoverImages(view, which) {
        const ref = view.refs[which];
        const out = ref.readout;
        const hide = () => { out.hidden = true; };
        ref.wrap.addEventListener("pointerleave", hide);
        ref.wrap.addEventListener("pointermove", (e) => {
            const v = view.live || view;
            const f = frame(ref);
            const traces = (ref.div && ref.div._fullData) || [];
            if (!f || images(v.g).length < 2 || traces.length < 2 || ref.wrap.querySelector(".is-dragging")) { hide(); return; }
            const box = ref.wrap.getBoundingClientRect();
            const px = e.clientX - box.left;
            const py = e.clientY - box.top;
            if (px < f.left || px > f.left + f.width || py < f.top || py > f.top + f.height) { hide(); return; }
            const xv = f.vx(px);
            let best = null;
            traces.forEach((t) => {
                const xs = t.x;
                const ys = t.y;
                if (!t.name || !xs || !ys || !xs.length || t.visible === false) return;
                // The curves are steps (shape "hv"): the value of the last x at or before the pointer.
                let lo = 0;
                let hi = xs.length - 1;
                if (xv < xs[0] || xv > xs[hi]) return;
                while (lo < hi) {
                    const mid = (lo + hi + 1) >> 1;
                    if (xs[mid] <= xv) lo = mid; else hi = mid - 1;
                }
                const d = Math.abs(f.py(ys[lo]) - py);
                if (!best || d < best.d) best = { d, name: t.name, color: (t.line && t.line.color) || "" };
            });
            if (!best || best.d > 28) { hide(); return; }
            out.textContent = "";
            out.append(h("i.sm-gate-imgs-dot", { style: best.color ? { background: best.color } : null }), best.name);
            out.hidden = false;
            const right = px > f.left + f.width * 0.62;
            out.style.left = px + "px";
            out.style.top = py + "px";
            out.classList.toggle("is-left", right);
        });
    }

    /** After the marker or the second marker changed: the plots redraw in
     *  place (the old one shown until the new one is ready), the rest of the
     *  step is touched, not rebuilt. */
    function navigate(view, xChanged) {
        const { g } = view;
        if (!view.refs.dist || Boolean(view.refs.two) !== Boolean(g.p.markerB) || !view.refs.strip) {
            paint(view);
            return;
        }
        ["dist", "two"].forEach((k) => { if (view.refs[k]) fillHead(view, k); });
        (view.refs.markerRows || []).forEach(([m, row]) => {
            row.classList.toggle("is-x", m === g.p.marker);
            row.classList.toggle("is-y", m === g.p.markerB);
            row.setAttribute("aria-selected", m === g.p.marker ? "true" : "false");
        });
        revealActive(view);
        const next = strip(view);
        view.refs.strip.replaceWith(next);
        view.refs.strip = next;
        if (xChanged) drawFigure(view, "dist");
        if (view.refs.two) drawFigure(view, "two");
        loadData(view);
    }

    const PLOT_CONFIG = { displayModeBar: false, staticPlot: true, responsive: false };

    function figureOpts(g, which, marker, markerB) {
        const shown = images(g);
        const opts = { marker, markerB, layer: g.p.layer, log: g.p.log, images: shown,
            byImage: which === "dist" && shown.length > 1 };
        if (which === "dist") delete opts.markerB;
        return opts;
    }

    /** The server's figure for `opts` (SCIMAP Pro's plot), one request per figure. */
    function figureFor(view, which, opts) {
        const key = ["gate", nbId(), which, JSON.stringify(opts), view.stamp].join("|");
        if (!shared.figures.has(key)) {
            if (shared.figures.size > 40) shared.figures.delete(shared.figures.keys().next().value);
            shared.figures.set(key, json("/gate/draw", { method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ view: which, opts, cell: cellOf(view.stamp) }) }).then((answer) => answer.figure)
                .catch((err) => { shared.figures.delete(key); throw err; }));
        }
        return shared.figures.get(key);
    }

    /** A value range with a little room at both ends. */
    function span(vals) {
        if (!vals || !(vals.max > vals.min)) return null;
        const pad = (vals.max - vals.min) * 0.02;
        return [vals.min - pad, vals.max + pad];
    }

    async function drawFigure(view, which) {
        const { g } = view;
        const ref = view.refs[which];
        const seq = (ref.seq || 0) + 1;
        ref.seq = seq;
        const live = () => ref.seq === seq && ref.wrap.isConnected;
        ref.wrap.classList.add("is-drawing");
        const markerB = which === "two" ? g.p.markerB : null;
        try {
            const [entry, xv, yv, Plotly] = await Promise.all([
                figureFor(view, which, figureOpts(g, which, g.p.marker, markerB)),
                values(g.p.marker, g.p.layer, g.p.log, view.stamp),
                markerB ? values(markerB, g.p.layer, g.p.log, view.stamp) : null,
                window.ScimapFigures.plotly(),
            ]);
            if (!live()) return;
            if (entry.error) { ref.note.textContent = entry.error; return; }
            const geo = geometry(ref) || { width: 420, height: 420, margin: MARGIN };
            // Both plots on the X marker's own range: one value, one x.
            const fig = squared(entry.figure, geo, span(xv), markerB ? span(yv) : null);
            if (!ref.div) {
                const div = h("div.sm-plotly");
                ref.host.append(div);
                await Plotly.newPlot(div, fig.data, fig.layout, PLOT_CONFIG);
                ref.div = div;
                div.on("plotly_afterplot", () => { if (view.refs[which] === ref) schedule(view); });
                if (typeof ResizeObserver === "function") {
                    let last = ref.wrap.clientWidth;
                    new ResizeObserver(() => requestAnimationFrame(() => {
                        if (Math.abs(ref.wrap.clientWidth - last) >= 2) { last = ref.wrap.clientWidth; fit(view, which); }
                        schedule(view);
                    })).observe(ref.wrap);
                }
                buildOverlay(view, which);
            } else {
                await Plotly.react(ref.div, fig.data, fig.layout, PLOT_CONFIG);
            }
            if (!live()) return;
            ref.note.remove();
            ref.wrap.style.minHeight = "";
            ref.wrap.classList.remove("is-drawing");
            update(view);
            if (which === "dist") { revealActive(view); prefetch(view); paintImagesChip(view); }
        } catch (err) {
            if (!live()) return;
            ref.note.textContent = err.message;
            if (!ref.note.isConnected) ref.wrap.append(ref.note);
        }
    }

    /** The plots one step away, fetched while the user looks at these. */
    function prefetch(view) {
        const { g } = view;
        const later = window.requestIdleCallback || ((fn) => setTimeout(fn, 200));
        later(() => {
            [1, -1].forEach((step) => {
                const x = neighbour(g, g.p.marker, step, g.p.markerB);
                values(x, g.p.layer, g.p.log, view.stamp).catch(() => {});
                figureFor(view, "dist", figureOpts(g, "dist", x, null)).catch(() => {});
                if (g.p.markerB) figureFor(view, "two", figureOpts(g, "two", x, g.p.markerB)).catch(() => {});
            });
            if (g.p.markerB) {
                const y = neighbour(g, g.p.markerB, 1, g.p.marker);
                values(y, g.p.layer, g.p.log, view.stamp).catch(() => {});
                figureFor(view, "two", figureOpts(g, "two", g.p.marker, y)).catch(() => {});
            }
        });
    }

    // Both plots share one geometry: the same margins and a square plot area
    // at the width their (equal) columns have, so the two X axes sit at one
    // height and, with one range (the X marker's), the same value is at the same x.
    const MARGIN = { l: 46, r: 8, t: 6, b: 34, pad: 0 };
    const SIDE_MAX = 560;

    function geometry(ref) {
        const width = ref && ref.wrap ? ref.wrap.clientWidth : 0;
        if (width < 140) return null;
        const room = width - MARGIN.l - MARGIN.r;
        const side = Math.min(room, SIDE_MAX);
        const extra = Math.round((room - side) / 2);
        return { width, height: side + MARGIN.t + MARGIN.b,
            margin: { ...MARGIN, l: MARGIN.l + extra, r: MARGIN.r + extra } };
    }

    /** The server's figure at `geo` and on these ranges, its axes on fixed
     *  margins, without a colour bar. */
    function squared(figure, geo, xRange, yRange) {
        const layout = { ...(figure.layout || {}) };
        const axis = (a, range) => ({ ...(a || {}), automargin: false,
            title: { ...((a && typeof a.title === "object") ? a.title : { text: a && a.title }), standoff: 4,
                font: { size: 11.5 } },
            tickfont: { ...((a && a.tickfont) || {}), size: 10.5 },
            ...(range ? { range, autorange: false } : {}) });
        Object.assign(layout, {
            width: geo.width, height: geo.height, margin: geo.margin, autosize: false, annotations: [],
            // No legend over the data: the head's images chip and the pointer's readout name the curves.
            dragmode: false, hovermode: false, showlegend: false,
            xaxis: axis(layout.xaxis, xRange), yaxis: axis(layout.yaxis, yRange),
        });
        if (layout.coloraxis) layout.coloraxis = { ...layout.coloraxis, showscale: false };
        const data = (figure.data || []).map((t) => {
            const out = { ...t, showscale: false };
            if (t.marker && t.marker.colorscale) out.marker = { ...t.marker, showscale: false };
            return out;
        });
        return { ...figure, data, layout };
    }

    /** Hold the plot at its geometry after the column changed width. */
    function fit(view, which) {
        const ref = view.refs[which];
        const div = ref && ref.div;
        const geo = geometry(ref);
        const full = div && div._fullLayout;
        if (!geo || !full || !window.Plotly || !div.isConnected) return Promise.resolve();
        if (Math.abs(full.width - geo.width) < 2 && Math.abs(full.height - geo.height) < 2 &&
            full.margin && full.margin.l === geo.margin.l) return Promise.resolve();
        return Promise.resolve(window.Plotly.relayout(div, { width: geo.width, height: geo.height, margin: geo.margin }))
            .catch(() => {});
    }

    // -- the overlay: lines, handles, shading, counts ------------------------------

    /** The plot area in the wrap's pixels and its conversions, or null before plotly has drawn. */
    function frame(ref) {
        const full = ref && ref.div && ref.div._fullLayout;
        if (!full || !full._size || !full.xaxis || !full.xaxis.d2p || !ref.wrap.isConnected) return null;
        const s = full._size;
        const box = ref.div.getBoundingClientRect();
        const wrap = ref.wrap.getBoundingClientRect();
        const left = box.left - wrap.left + s.l;
        const top = box.top - wrap.top + s.t;
        return {
            left, top, width: s.w, height: s.h, x: full.xaxis, y: full.yaxis,
            px: (v) => left + full.xaxis.d2p(v), py: (v) => top + full.yaxis.d2p(v),
            vx: (p) => full.xaxis.p2d(p - left), vy: (p) => full.yaxis.p2d(p - top),
        };
    }

    function buildOverlay(view, which) {
        const ref = view.refs[which];
        const ov = ref.overlay;
        ov.innerHTML = "";
        const mk = (cls) => h("div." + cls);
        ref.shadeX = mk("sm-gate-shade.is-x");
        ref.shadeY = mk("sm-gate-shade.is-y");
        ref.create = h("div.sm-gate-create", { title: "Click or drag to set a gate" },
            h("span.sm-gate-ghost.is-v"), h("span.sm-gate-ghost.is-h"));
        ref.lineX = h("div.sm-gate-line.is-x.is-v", { role: "slider", "aria-label": "Gate" }, h("span.sm-gate-handle", null, icon("chevL", "xs"), icon("chevR", "xs")));
        ref.lineY = h("div.sm-gate-line.is-y.is-h", { role: "slider", "aria-label": "Second gate" }, h("span.sm-gate-handle", null, icon("up", "xs"), icon("down", "xs")));
        ref.valX = mk("sm-gate-val.is-x");
        ref.valY = mk("sm-gate-val.is-y");
        ref.boxes = mk("sm-gate-boxes");
        const gmmPill = (axis) => h("button.sm-gate-gmm-pill", { type: "button", "data-tooltip": "Use this gate (applied with Done)",
            onclick: () => acceptGmm(view, axis) }, icon("wand", "xs"), h("span"), icon("check", "xs"));
        ref.gmmX = h("div.sm-gate-gmm.is-v", null, gmmPill("x"));
        ref.gmmY = h("div.sm-gate-gmm.is-h", null, gmmPill("y"));
        ov.append(ref.shadeX, ref.shadeY, ref.create, ref.gmmX, ref.gmmY, ref.boxes, ref.lineX, ref.lineY, ref.valX, ref.valY);
        if (which !== "two") ref.gmmY.remove();
        if (which !== "two") { ref.lineY.remove(); ref.shadeY.remove(); ref.valY.remove(); }
        drag(view, which, ref.lineX, "x");
        if (which === "two") drag(view, which, ref.lineY, "y");
        createLayer(view, which);
    }

    /** Dragging a whole line (its handle or anywhere on it) moves its gate. */
    function drag(view, which, node, axis) {
        const start = (e, recorded) => {
            const v = view.live || view;
            const { g } = v;
            const marker = axis === "x" ? g.p.marker : g.p.markerB;
            if (locked(g, marker)) return;
            if (!recorded) pushUndo(g);
            node.setPointerCapture(e.pointerId);
            node.classList.add("is-dragging");
            const move = (ev) => {
                const ref = v.refs[which];
                const f = frame(ref);
                if (!f) return;
                const wrap = ref.wrap.getBoundingClientRect();
                const value = axis === "x" ? f.vx(ev.clientX - wrap.left) : f.vy(ev.clientY - wrap.top);
                if (!Number.isFinite(value)) return;
                setGate(v, marker, value);
                schedule(v);
            };
            const up = (ev) => {
                try { node.releasePointerCapture(ev.pointerId); } catch (err) { /* already released */ }
                node.removeEventListener("pointermove", move);
                node.removeEventListener("pointerup", up);
                node.removeEventListener("pointercancel", up);
                node.classList.remove("is-dragging");
                commit(v);
            };
            node.addEventListener("pointermove", move);
            node.addEventListener("pointerup", up);
            node.addEventListener("pointercancel", up);
        };
        node.__smStart = start;
        node.addEventListener("pointerdown", (e) => {
            if (e.button !== 0) return;
            e.preventDefault();
            e.stopPropagation();
            start(e, false);
        });
    }

    /** An ungated marker: a ghost line follows the pointer; click or drag sets the gate. */
    function createLayer(view, which) {
        const ref = view.refs[which];
        const layer = ref.create;
        const ghostV = layer.querySelector(".is-v");
        const ghostH = layer.querySelector(".is-h");
        const missing = () => {
            const { g } = view;
            return { x: line(g, g.p.marker).value === null && !locked(g, g.p.marker),
                y: which === "two" && Boolean(g.p.markerB) && line(g, g.p.markerB).value === null && !locked(g, g.p.markerB) };
        };
        layer.addEventListener("pointermove", (e) => {
            const box = layer.getBoundingClientRect();
            const m = missing();
            ghostV.hidden = !m.x;
            ghostH.hidden = !m.y;
            ghostV.style.left = (e.clientX - box.left) + "px";
            ghostH.style.top = (e.clientY - box.top) + "px";
        });
        layer.addEventListener("pointerdown", (e) => {
            if (e.button !== 0) return;
            const f = frame(ref);
            const m = missing();
            if (!f || (!m.x && !m.y)) return;
            e.preventDefault();
            const wrap = ref.wrap.getBoundingClientRect();
            pushUndo(view.g);
            if (m.x) setGate(view, view.g.p.marker, f.vx(e.clientX - wrap.left));
            if (m.y) setGate(view, view.g.p.markerB, f.vy(e.clientY - wrap.top));
            update(view);
            // Pressed and held: the new line follows as a drag (one undo for both).
            const target = m.x ? ref.lineX : ref.lineY;
            target.__smStart(e, true);
        });
    }

    function schedule(view) {
        if (view.pending) return;
        view.pending = requestAnimationFrame(() => { view.pending = null; update(view); });
    }

    function place(view, which) {
        const { g } = view;
        const ref = view.refs[which];
        const f = frame(ref);
        if (!ref || !ref.lineX || !f) return;
        const a = line(g, g.p.marker);
        const b = which === "two" ? line(g, g.p.markerB) : { value: null };
        const right = f.left + f.width;
        const bottom = f.top + f.height;
        const clampX = (p) => Math.max(f.left, Math.min(right, p));
        const clampY = (p) => Math.max(f.top, Math.min(bottom, p));
        const area = { left: f.left + "px", top: f.top + "px", width: f.width + "px", height: f.height + "px" };
        Object.assign(ref.create.style, area);
        Object.assign(ref.boxes.style, area);
        ref.create.hidden = !(a.value === null && !locked(g, g.p.marker)) &&
            !(which === "two" && g.p.markerB && b.value === null && !locked(g, g.p.markerB));
        if (a.value !== null) {
            const x = clampX(f.px(a.value));
            Object.assign(ref.lineX.style, { left: x + "px", top: f.top + "px", height: f.height + "px" });
            Object.assign(ref.shadeX.style, { left: x + "px", top: f.top + "px", width: Math.max(0, right - x) + "px", height: f.height + "px" });
            ref.valX.textContent = a.varies ? "varies" : fmt(a.value);
            Object.assign(ref.valX.style, { left: x + "px", top: bottom + "px" });
        }
        ref.lineX.hidden = ref.shadeX.hidden = ref.valX.hidden = a.value === null;
        ref.lineX.classList.toggle("is-locked", Boolean(locked(g, g.p.marker)));
        if (which === "two") {
            if (b.value !== null) {
                const y = clampY(f.py(b.value));
                Object.assign(ref.lineY.style, { top: y + "px", left: f.left + "px", width: f.width + "px" });
                Object.assign(ref.shadeY.style, { left: f.left + "px", top: f.top + "px", width: f.width + "px", height: Math.max(0, y - f.top) + "px" });
                ref.valY.textContent = b.varies ? "varies" : fmt(b.value);
                Object.assign(ref.valY.style, { left: f.left + "px", top: y + "px" });
            }
            ref.lineY.hidden = ref.shadeY.hidden = ref.valY.hidden = b.value === null;
            ref.lineY.classList.toggle("is-locked", Boolean(locked(g, g.p.markerB)));
        }
        placeGmm(view, which, ref, f);
        ref.frame = f;
    }

    /** The dashed GMM line for a marker without a gate (or asked for with the
     *  wand), with its accept pill. */
    function placeGmm(view, which, ref, f) {
        const { g } = view;
        const show = (m) => m && (g.showGmm[m] || (g.p.autoGmm && ungated(g, m))) && !locked(g, m);
        const px = show(g.p.marker) ? proposal(view, g.p.marker) : null;
        ref.gmmX.hidden = !px;
        if (px) {
            const x = Math.max(f.left, Math.min(f.left + f.width, f.px(px.value)));
            Object.assign(ref.gmmX.style, { left: x + "px", top: f.top + "px", height: f.height + "px" });
            // Past the middle the pill sits left of its line, inside the plot.
            ref.gmmX.classList.toggle("is-flip", x > f.left + f.width * 0.55);
            gmmLabel(ref.gmmX, px);
        }
        if (which !== "two" || !ref.gmmY) return;
        const py = show(g.p.markerB) ? proposal(view, g.p.markerB) : null;
        ref.gmmY.hidden = !py;
        if (py) {
            const y = Math.max(f.top, Math.min(f.top + f.height, f.py(py.value)));
            Object.assign(ref.gmmY.style, { top: y + "px", left: f.left + "px", width: f.width + "px" });
            gmmLabel(ref.gmmY, py);
        }
        unstack(ref);
    }

    /** The scatter's GMM pills never cover each other or a gate's handle: each
     *  takes the first of its places that is clear. */
    function unstack(ref) {
        const pillX = ref.gmmX.querySelector(".sm-gate-gmm-pill");
        const pillY = ref.gmmY.querySelector(".sm-gate-gmm-pill");
        pillX.style.top = "";
        Object.assign(pillY.style, { left: "", right: "" });
        const shown = (el) => el && !el.hidden && el.getClientRects().length;
        const box = (el) => (shown(el) ? el.getBoundingClientRect() : null);
        const hits = (a, b) => a && b && !(a.right + 4 < b.left || b.right + 4 < a.left || a.bottom + 4 < b.top || b.bottom + 4 < a.top);
        const handleX = box(!ref.lineX.hidden && ref.lineX.querySelector(".sm-gate-handle"));
        const handleY = box(!ref.lineY.hidden && ref.lineY.querySelector(".sm-gate-handle"));
        const settle = (pill, places, against) => {
            for (const place of places) {
                Object.assign(pill.style, place);
                const at = pill.getBoundingClientRect();
                if (!against().some((other) => hits(at, other))) return;
            }
            Object.assign(pill.style, places[0]);
        };
        // The first marker's pill moves along its line first, so the second's keeps its place.
        if (!ref.gmmX.hidden) {
            settle(pillX, [{ top: "" }, { top: "70%" }, { top: "12%" }], () => [handleY, ref.gmmY.hidden ? null : box(pillY)]);
        }
        if (!ref.gmmY.hidden) {
            settle(pillY, [{ left: "", right: "" }, { left: "4px", right: "" }, { left: "auto", right: "4px" }],
                () => [handleX, ref.gmmX.hidden ? null : box(pillX)]);
        }
    }

    /** "GMM 1.29" on the pill; over several images, the median, said in its tooltip. */
    function gmmLabel(line, p) {
        line.querySelector("span:not(.sm-ic)").textContent = "GMM " + fmt(p.value);
        line.querySelector(".sm-gate-gmm-pill").setAttribute("data-tooltip",
            (p.varies ? "Median of " + p.n + " images. " : "") + "Use this gate (applied with Done)");
    }

    function acceptGmm(view, axis) {
        const { g } = view;
        const m = axis === "x" ? g.p.marker : g.p.markerB;
        const p = m && proposal(view, m);
        if (!p || locked(g, m)) return;
        pushUndo(g);
        setGate(view, m, p.value);
        g.showGmm[m] = false;
        commit(view);
    }

    /** Count boxes over a plot: one for a gate, the four quadrants for two. */
    function boxes(view, which, q) {
        const { g, cell, ctx } = view;
        const ref = view.refs[which];
        if (!ref || !ref.boxes || !ref.frame) return;
        const out = ref.boxes;
        out.innerHTML = "";
        out.classList.remove("is-tight");
        const a = g.p.marker;
        const b = g.p.markerB;
        const box = (cls, title, value, total, pick) => {
            out.append(h((pick ? "button" : "div") + ".sm-gate-box" + cls + (pick && g.p.quadrant === pick ? ".is-on" : ""), pick ? {
                type: "button", "aria-pressed": g.p.quadrant === pick ? "true" : "false",
                // A quadrant shows its share; its count is in the tooltip, so four fit a small plot.
                "data-tooltip": title + ": " + n(value) + " cells. Click to open them with Gate on the image",
                onclick: () => {
                    g.p.quadrant = g.p.quadrant === pick ? null : pick;
                    save(g, cell, ctx, ["quadrant"]);
                    update(view);
                },
            } : null, h("span.sm-gate-box-k", null, title),
            pick ? h("span.sm-gate-box-v", null, pct(value, total))
                : h("span.sm-gate-box-v", null, n(value), h("small", null, " (" + pct(value, total) + ")"))));
        };
        const la = line(g, a).value !== null;
        const lb = which === "two" && b && line(g, b).value !== null;
        if (which === "two" && la && lb && q) {
            box(".is-tr", a + "+ " + b + "+", q.pp, q.cells, "pp");
            box(".is-tl", a + "− " + b + "+", q.np, q.cells, "np");
            box(".is-br", a + "+ " + b + "−", q.pn, q.cells, "pn");
            box(".is-bl", a + "− " + b + "−", q.nn, q.cells, "nn");
            // Side by side boxes that would cover each other show their shares only
            // (the names stay in their tooltips).
            const at = (k) => out.querySelector(".is-" + k).getBoundingClientRect();
            const meet = (l, r) => at(l).right + 4 > at(r).left;
            if (meet("tl", "tr") || meet("bl", "br")) out.classList.add("is-tight");
            else out.classList.remove("is-tight");
            return;
        }
        const m = la ? a : lb ? b : null;
        const c = m && view.counts[m];
        if (c && c.positive !== null) box(m === a ? ".is-tr" : ".is-tl", m + "+", c.positive, c.cells, null);
        else if (!m && !(ref.gmmX && !ref.gmmX.hidden)) out.append(h("div.sm-gate-hint", null, "Click to set a gate"));
    }

    // -- the strip of gates under the plots ---------------------------------------

    function strip(view) {
        const { g } = view;
        const chips = [gateChip(view, g.p.marker, "x")];
        if (g.p.markerB) chips.push(gateChip(view, g.p.markerB, "y"));
        return h("div.sm-gate-strip", { role: "group", "aria-label": "Gates" }, chips);
    }

    function gateChip(view, marker, axis) {
        const { g } = view;
        const input = h("input.sm-gate-input", { type: "text", inputmode: "decimal", spellcheck: "false", autocomplete: "off",
            "aria-label": marker + " gate", placeholder: "None", disabled: locked(g, marker) ? true : null });
        const apply = () => {
            const text = String(input.value).trim().replace(",", ".");
            const now = line(g, marker).value;
            if (text === "") {
                if (now === null) return;
                pushUndo(g);
                setGate(view, marker, null);
                commit(view);
                return;
            }
            const v = Number(text);
            if (!Number.isFinite(v)) { update(view); return; }
            if (now !== null && same(now, v)) return;
            pushUndo(g);
            setGate(view, marker, v);
            commit(view);
        };
        input.addEventListener("change", apply);
        input.addEventListener("keydown", (e) => {
            if (e.key === "Enter") { e.preventDefault(); input.blur(); return; }
            if (e.key === "Escape") { input.value = fmt(line(g, marker).value); input.blur(); return; }
            if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                e.preventDefault();
                nudge(view, marker, axis, e.key === "ArrowUp" ? 1 : -1, e.shiftKey);
            }
        });
        const clear = h("button.sm-gate-x", { type: "button", "aria-label": "No " + marker + " gate", "data-tooltip": "No gate",
            onclick: () => {
                if (line(g, marker).value === null) return;
                pushUndo(g);
                setGate(view, marker, null);
                commit(view);
            } }, icon("x", "xs"));
        const back = h("button.sm-gate-x", { type: "button", "aria-label": "Back to the viewer's " + marker + " gate",
            "data-tooltip": "Back to the viewer's gate",
            onclick: () => { pushUndo(g); resetGate(view, marker); commit(view); } }, icon("undo", "xs"));
        const chip = h("span.sm-gate-chip.is-" + axis, null, h("i.sm-gate-swatch", { "aria-hidden": "true" }), h("b", null, marker),
            locked(g, marker) ? icon("lock", "xs") : null,
            h("span.sm-gate-field", null, h("span.sm-gate-gt", { "aria-hidden": "true" }, ">"), input), back, clear);
        chip.update = () => {
            const l = line(g, marker);
            if (document.activeElement !== input) input.value = l.varies ? "" : fmt(l.value);
            input.placeholder = l.varies ? "varies" : "None";
            const changed = Boolean(g.p.drafts[marker] && Object.keys(g.p.drafts[marker]).length);
            chip.classList.toggle("is-changed", changed);
            back.hidden = !changed;
            clear.hidden = l.value === null || Boolean(locked(g, marker));
        };
        view.refs["chip_" + axis] = chip;
        return chip;
    }

    /** One step along an axis: a hundredth of its drawn range (a thousandth with Shift). */
    function nudge(view, marker, axis, dir, fine) {
        const { g } = view;
        const ref = axis === "x" ? (view.refs.dist || view.refs.two) : view.refs.two;
        const f = ref && ref.frame;
        const range = f ? (axis === "x" ? f.x.range : f.y.range) : null;
        const span = range ? Math.abs(range[1] - range[0]) : 1;
        const now = line(g, marker).value;
        if (now === null || locked(g, marker)) return;
        pushUndo(g);
        setGate(view, marker, now + dir * span * (fine ? 0.001 : 0.01));
        commit(view);
    }

    // -- keyboard --------------------------------------------------------------------

    function keys(view) {
        const { node } = view;
        view.live = view;
        if (node.__smKeys) { node.__smKeys.view = view; return; }
        const hold = { view };
        node.__smKeys = hold;
        node.addEventListener("keydown", (e) => {
            const v = hold.view;
            if (e.target.closest("input, textarea, [contenteditable]")) return;
            const { g } = v;
            const mod = e.metaKey || e.ctrlKey;
            if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); undoRedo(v, e.shiftKey ? "redo" : "undo"); return; }
            if (mod || e.altKey) return;
            if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                e.preventDefault();
                const step = e.key === "ArrowUp" ? -1 : 1;
                if (e.shiftKey) pickY(v, neighbour(g, g.p.markerB, step, g.p.marker));
                else pickX(v, neighbour(g, g.p.marker, step, g.p.markerB));
                focusStep(v);
            } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                e.preventDefault();
                nudge(v, g.p.marker, "x", e.key === "ArrowRight" ? 1 : -1, e.shiftKey);
            } else if (e.key === "s" || e.key === "S") {
                e.preventDefault();
                swap(v);
                focusStep(v);
            }
        });
        // A press on the step's own surface gives it the keys.
        node.addEventListener("pointerdown", (e) => {
            if (!e.target.closest("input, textarea, button")) node.focus({ preventScroll: true });
        });
    }

    function focusStep(view) {
        requestAnimationFrame(() => { if (view.node.isConnected) view.node.focus({ preventScroll: true }); });
    }

    // -- one pass over everything that follows the gates --------------------------------

    function update(view) {
        const { g } = view;
        if (!view.refs || !g.setup) return;
        place(view, "dist");
        place(view, "two");
        view.counts = {};
        if (view.ident) {
            [g.p.marker, g.p.markerB].filter(Boolean).forEach((m) => { view.counts[m] = count(view, m); });
            boxes(view, "dist", null);
            if (view.refs.two) {
                const q = g.p.markerB ? quadrants(view, g.p.marker, g.p.markerB) : null;
                boxes(view, "two", q);
                fillPair(view, q);
            }
            if (view.refs.table) fillTable(view);
        }
        ["chip_x", "chip_y"].forEach((k) => view.refs[k] && view.refs[k].update());
        if (view.refs.save) {
            const changed = changedMarkers(g);
            const k = changed.length;
            const filled = gmmPending(view).filter((m) => !changed.includes(m)).length;
            const gmmText = filled ? "GMM gates for " + (filled === 1 ? "1 marker" : filled + " markers") + " with no gate" : "";
            const again = !k && !filled && refreshable(view);
            const back = view.ctx.local(view.cell.id).back;
            // On the way back to Cell types Done is always there: with nothing to apply it just goes back.
            view.refs.save.disabled = back ? Boolean((k || filled) && !g.setup.savable) : (!k && !filled && !again) || !g.setup.savable;
            view.refs.save.setAttribute("data-tooltip", !g.setup.savable ? "Explore only: these values can't be applied"
                : k || filled ? "Apply " + [k ? "the " + (k === 1 ? changed[0] + " gate" : k + " changed gates") : "", gmmText]
                    .filter(Boolean).join(", and ") + " to the viewer and the next steps"
                    : again ? "The data changed since these gates were applied: count them again on it, as they are"
                    : back ? "Every gate is applied: back to Cell types" : "Every gate is applied");
            view.refs.auto.hidden = !k;
            view.refs.undo.disabled = !g.undo.length;
            view.refs.redo.disabled = !g.redo.length;
            view.refs.reset.disabled = !k;
        }
        (view.refs.markerRows || []).forEach(([m, row]) => {
            const st = markerState(g, m, view);
            row.querySelector(".sm-gate-dot").className = "sm-gate-dot" + (st ? " is-" + st : "");
            row.title = markerTitle(g, m, st);
        });
        fillFoot(view);
        repill(view);
    }

    // -- several images ------------------------------------------------------------------

    function imageTable(view) {
        const table = h("table.sm-table.sm-gate-table");
        view.refs.table = table;
        return h("div.sm-gate-images", null, table,
            view.g.setup.shares ? h("p.sm-muted.sm-gate-small", null, view.g.setup.shares) : null);
    }

    function fillTable(view) {
        const { g, cell, ctx } = view;
        const one = view.counts[g.p.marker];
        const table = view.refs.table;
        if (!one) return;
        table.innerHTML = "";
        table.append(h("thead", null, h("tr", null, h("th", null, "Image"), h("th.r", null, g.p.marker + " gate"),
            h("th.r", null, "Positive"), h("th.r", null, "%"), h("th", null, "In the viewer"))));
        const tb = h("tbody");
        images(g).forEach((img) => {
            const row = one.per[img] || {};
            const now = stored(g, g.p.marker, img);
            const d = draft(g, g.p.marker, img);
            const viewerText = now === null ? (d ? "none, will be set" : "none") : d ? fmt(now) + ", will change" : fmt(now);
            const active = g.p.mode === "each" && targets(g)[0] === img;
            tb.append(h("tr" + (active ? ".is-on" : "") + (g.p.mode === "each" ? ".is-pick" : ""), {
                onclick: g.p.mode === "each" ? () => { g.p.active = img; save(g, cell, ctx, ["active"]); paint(view); } : null,
            }, h("td", null, img), fmt(row.gate) ? h("td.r.mono", null, fmt(row.gate)) : h("td.r", null, "—"), h("td.r", null, n(row.positive)),
            h("td.r", null, row.positive === null ? "—" : pct(row.positive, row.cells).replace("%", "")),
            h("td.sm-muted", null, viewerText)));
        });
        table.append(tb);
    }

    // -- notes, foot ----------------------------------------------------------------

    function conflictNote(view, list) {
        const { g } = view;
        const first = list[0];
        const more = list.length > 1 ? " +" + (list.length - 1) : "";
        const theirs = () => {
            pushUndo(g);
            list.forEach((c) => { if (g.p.drafts[c.marker]) delete g.p.drafts[c.marker][c.image]; });
            Object.keys(g.p.drafts).forEach((m) => { if (!Object.keys(g.p.drafts[m]).length) delete g.p.drafts[m]; });
            save(g, view.cell, view.ctx, ["drafts"]);
            paint(view);
        };
        const mine = () => {
            list.forEach((c) => { const d = draft(g, c.marker, c.image); if (d) d.base = c.viewer; });
            save(g, view.cell, view.ctx, ["drafts"]);
            paint(view);
        };
        return h("div.sm-gate-conflict", { role: "status" }, icon("refresh", "xs"),
            h("span.sm-gate-grow", null, h("b", null, first.marker), " moved in the viewer to " +
                (first.viewer === null ? "none" : fmt(first.viewer)) + " (yours " + (first.value === null ? "none" : fmt(first.value)) + ")" + more),
            button("Use the viewer's", { class: "sm-gate-quiet", onclick: theirs }), button("Keep mine", { onclick: mine }));
    }

    /** Plain sentences for refused receipts, one per image and reason (the server's `why`,
     *  server/gatestep.plain_reason; an older run without one says only that it was refused). */
    function refusalLines(refused) {
        const names = (xs) => (xs.length === 1 ? xs[0] : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1]);
        const groups = new Map();
        refused.forEach((r) => {
            // Never a bare "refused" when the receipt says why (2026-12-11).
            const first = String(r.reason || "").split(". ")[0].trim().replace(/\.$/, "").slice(0, 200);
            const why = r.why || (r.status === "locked" ? "locked in the viewer"
                : first ? "the viewer refused it (" + first + ")" : "the viewer refused it");
            const key = r.image + "\u0001" + why;
            if (!groups.has(key)) groups.set(key, { image: r.image, why, markers: [] });
            groups.get(key).markers.push(r.marker);
        });
        return [...groups.values()].map((l) => l.image + ": " + l.why + ", so " + names(l.markers) +
            " can't be shared with the viewer.");
    }

    /** The last save's refusals that are still unsaved changes here: a gate
     *  reset or moved since is no longer "not saved". */
    function fillFoot(view) {
        const { cell, g } = view;
        const slot = view.refs.foot;
        if (!slot) return;
        const run = cell.run && cell.run.status === "done" ? cell.run : null;
        const refused = ((run && run.receipts) || []).filter((r) => !["written", "unchanged"].includes(r.status) &&
            draft(g, r.marker, r.image));
        const key = JSON.stringify(refused.map((r) => [r.marker, r.image]));
        if (slot.__key === key) return;
        slot.__key = key;
        slot.textContent = "";
        slot.hidden = !refused.length;
        const open = view.refs.notice && view.refs.notice.__anchor;
        if (open && open.classList && open.classList.contains("sm-gate-warn")) { view.refs.notice.textContent = ""; view.refs.notice.__anchor = null; }
        if (!refused.length) return;
        const chip = h("button.sm-gate-warn", { type: "button", "aria-expanded": "false" }, icon("warning", "xs"),
            refused.length + " not saved");
        const lines = refusalLines(refused);
        const raw = refused.map((r) => r.marker + " (" + r.image + "): " + (r.reason || r.status)).join("\n");
        chip.addEventListener("click", () => toggleTip(view, chip, () => {
            // SCIMAP Pro's own reasons, folded (the step's failure banner does the same).
            const more = h("pre.sm-details.sm-err-trace", { hidden: true }, raw);
            const fold = h("button.sm-err-more", { type: "button", "aria-expanded": "false", onclick: () => {
                more.hidden = !more.hidden;
                fold.setAttribute("aria-expanded", String(!more.hidden));
            } }, icon("chevR", "xs"), h("span", null, "Details"));
            return h("div.sm-gate-pop", { role: "dialog", "aria-label": "Gates not saved" },
                h("div.sm-gate-why", null, lines.map((t) => h("p", null, t)), fold, more));
        }));
        slot.append(chip);
    }

    // -- save, viewer -------------------------------------------------------------------

    /** Save `only` these markers' drafts (null: every one). */
    function saveGates(view, only) {
        const { g, cell, ctx } = view;
        settle(view);
        const wanted = changedMarkers(g).filter((m) => !only || only.includes(m));
        if (!wanted.length) return false;
        const clash = conflicts(g).filter((c) => wanted.includes(c.marker));
        if (clash.length) {
            ctx.toast(clash[0].marker + " moved in the viewer since you changed it: choose whose to keep first.");
            return null;
        }
        // The viewer keeps one gate per marker for the images on one of its images: different gates for them
        // are said here, not sent to be refused (2026-12-11).
        const split = splitGates(g, wanted);
        if (split.length) {
            ctx.toast(split[0].marker + ": " + split[0].images.join(" and ") + " are one image in the viewer, which " +
                "keeps one gate for them. Give them the same gate first (one gate for all images, or move it on one of them).");
            return null;
        }
        // The viewer's revisions this step last read: a gate changed there
        // since is refused as a conflict, never written over.
        ctx.setParams(cell.id, { drafts: g.p.drafts, only: only || null, refresh: false, images: images(g), layer: g.p.layer, log: g.p.log,
            marker: g.p.marker, markerB: g.p.markerB, mode: g.p.mode, revisions: g.setup.revision || {} }, true);
        ctx.run(cell.id);
        return true;
    }

    function viewInViewer(view, anchor) {
        const { g } = view;
        // Only the marker it opens at matters here: other unsaved gates stay.
        if (!changedMarkers(g).includes(g.p.marker) || !g.setup.savable) {
            openViewer(view);
            return;
        }
        toggleTip(view, anchor, (close) => h("div.sm-gate-pop", { role: "dialog", "aria-label": "Unsaved gate" },
            h("p", null, "Your " + g.p.marker + " gate is not applied yet; the viewer shows the applied one."),
            h("div.sm-gate-pop-acts", null,
                button("View applied", { onclick: () => { close(); openViewer(view); } }),
                button("Apply and view", { kind: "primary", onclick: () => {
                    close();
                    g.viewAfter = true;
                    if (!saveGates(view, [g.p.marker])) g.viewAfter = false;
                    else viewWhenSaved(view);
                } }))));
    }

    const VIEWER_SAVED = "Saved to the viewer";
    const VIEWER_REFUSED = "The viewer refused some gates";

    /** Go to the viewer as soon as the save says the viewer has the gate, not
     *  when the notebook's own summary is done too. A refusal waits for the
     *  run's end, which says why in the step. */
    async function viewWhenSaved(view) {
        const { g, cell } = view;
        const started = Date.now();
        let seen = false;
        while (g.viewAfter && Date.now() - started < 120000) {
            await new Promise((r) => setTimeout(r, 250));
            let answer;
            try {
                const r = await fetch(base() + "/api/stamp?notebook=" + encodeURIComponent(nbId()));
                answer = await r.json();
            } catch (err) { continue; }
            const job = (answer.running || []).find((j) => j.cell_id === cell.id);
            if (job) seen = true;
            if (job && job.stage === VIEWER_SAVED) {
                g.viewAfter = false;
                openViewer(view);
                return;
            }
            if (job && job.stage === VIEWER_REFUSED) return;   // the run's end opens it, with the reason kept
            if (!job && seen) return;                          // finished: body() opens the viewer
        }
    }

    function openViewer(view) {
        const { g, cell, ctx } = view;
        const shown = images(g);
        const projectOf = (img) => {
            const it = ((g.setup && g.setup.images) || []).find((i) => i.name === img);
            return it ? it.project : img;
        };
        // The first of them with a picture: another only offers to link one.
        const pictured = new Set(((g.setup && g.setup.images) || []).filter((i) => i.picture).map((i) => i.name));
        const target = targets(g).find((i) => pictured.has(i)) || shown.find((i) => pictured.has(i)) || targets(g)[0] || shown[0];
        try {
            window.sessionStorage.setItem(HANDOFF_KEY, JSON.stringify({
                project: projectOf(target), marker: g.p.marker, markerB: g.p.markerB, images: shown, at: Date.now(),
                markers_left_out: (ctx.working() || {}).markers_left_out || [],
            }));
        } catch (err) { /* the viewer opens on its own marker */ }
        const body = { project: projectOf(target), tool: "gating" };
        if (g.p.quadrant && view.ident && view.vals[g.p.marker] && view.vals[g.p.markerB]) {
            body.cells = window.ScimapEmbed.bitmaskBase64(quadrantRows(view, g.p.quadrant));
            body.selection = true;
        }
        ctx.viewInViewer(cell.id, body);
    }

    // -- the viewer moved a gate ------------------------------------------------------

    /** Called by the workspace when the notebook hears the gates moved
     *  (scimapWorkspace.watchRecords). */
    async function reload(cell, ctx) {
        const g = ctx.local(cell.id).gate;
        if (!g || !g.setup) return;
        const before = g.setup.stored || {};
        // This step's own save comes back the same way: not "the viewer".
        const own = cell.run && cell.run.status === "done" && cell.run.finished_at &&
            Date.now() / 1000 - cell.run.finished_at < 20;
        g.gatesStamp = String(Date.now());
        g.setupKey = null;
        const node = document.querySelector('.sm-gate[data-gate="' + cell.id + '"]');
        if (!node) return;
        const view = { node, g, cell, ctx, vals: {}, refs: {} };
        try {
            await load(view);
        } catch (err) {
            return;
        }
        if (!own) {
            const after = g.setup.stored || {};
            const now = Date.now();
            new Set([...Object.keys(before), ...Object.keys(after)]).forEach((m) => {
                if (JSON.stringify(before[m] || {}) !== JSON.stringify(after[m] || {})) g.viewerAt[m] = now;
            });
            update(view);
        }
    }

    /** A finished run's applied changes leave this page's own copy of the drafts too. The server drops them
     *  from the step's params (`_drop_saved_drafts`), but the page keeps the copy it made when the step was
     *  first read, so a step folded by Done kept saying "1 not applied yet" until it was opened (2026-12-22).
     *  A change gone from the params that the run sent, with the value it sent, went with the run; one made
     *  since, or one the viewer refused, stays. True when any went. */
    function syncRun(g, cell) {
        const run = cell.run;
        if (!run || run.status !== "done" || !run.finished_at || g.runSynced === run.finished_at) return false;
        g.runSynced = run.finished_at;
        const sent = (run.params && run.params.drafts) || {};
        const kept = (cell.params && cell.params.drafts) || {};
        let dropped = false;
        changedMarkers(g).forEach((m) => {
            Object.entries(g.p.drafts[m]).forEach(([img, d]) => {
                const was = sent[m] && sent[m][img];
                if (was && !(kept[m] && kept[m][img]) && Boolean(was.clear) === Boolean(d.clear) &&
                    (d.clear || Number(was.value) === Number(d.value))) {
                    delete g.p.drafts[m][img];
                    dropped = true;
                }
            });
            if (!Object.keys(g.p.drafts[m]).length) delete g.p.drafts[m];
        });
        return dropped;
    }

    /** The head's state for a Gate cells step: unsaved changes, or saved. */
    function pill(cell, ctx) {
        const g = state(cell, ctx);
        syncRun(g, cell);
        const k = changedMarkers(g).length;
        const saved = cell.run && cell.run.status === "done";
        const text = k ? k + " not applied yet" : saved ? "Applied" : "Nothing moved yet";
        const kind = k ? "outdated" : saved ? "done" : "idle";
        return h("span.sm-state.sm-state-" + kind + (k || saved ? "" : ".is-plain"), { "data-gate-pill": cell.id },
            k || saved ? h("span.sm-dot") : null, text);
    }

    function repill(view) {
        const section = view.node.closest("section");
        const old = section && section.querySelector("[data-gate-pill]");
        if (old) old.replaceWith(pill(view.cell, view.ctx));
    }

    // `pairs`: the second marker's rules, for the tests (tests/test_gate_pairs.py); `rules`, the
    // drafts and counts (tests/test_gate_page_rules.py).
    return { body, reload, pill, conflicts, draftCount, rules: { dropSaved, count, refusalLines, gmmFill, gmmPending, gmmTable, targets, splitGates, noteViewerMoves, settleConflicts, syncRun },
        pairs: { partnersIn, openingB, followB, yItems: (setup, p) => yItems({ setup, p }), pairOf: (setup, a, b) => pairOf({ setup }, a, b) } };
})();
