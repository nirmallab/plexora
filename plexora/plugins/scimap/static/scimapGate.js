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
// The page (owner, 2026-12-24): what is gated and how, on top, with the two
// ways to gate; the markers on the left; for the marker open, every image as
// a row with its own histogram and gate, and the marker against a second one.
// Made for hundreds of markers and images: the lists draw only the rows in
// view, and a marker's cells are grouped by image once, so a moved line counts
// one image. Automatic gates (SCIMAP Pro's tl.gmmGate) come only from an Auto
// gate button, never from Apply.
//
// The histograms and counts are this page's, from each cell's value
// (server/embedding.py) and image (the embedding identity). The two-marker plot
// is SCIMAP Pro's densityPlot2D under this page's gate lines. Apply counts again
// in SCIMAP Pro.
//
// A gate moved in the viewer reaches this step within one poll of the
// notebook (`reload`): the later of the two gates is kept.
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
        gmm: new Map(), gmmWait: new Map() };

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

    /** How many markers' values stay in memory: 16, fewer on a table of many million cells. */
    function keepValues(cells) {
        return Math.max(3, Math.min(16, Math.floor(6e7 / Math.max(1, cells))));
    }

    /** One marker's values per cell, logged when asked, with their maximum (cached). */
    function values(marker, layer, log, stamp) {
        const key = [marker, layer, log ? 1 : 0, stamp].join("|");
        const kept = shared.values.get(key);
        if (kept) {                          // the last used stays longest
            shared.values.delete(key);
            shared.values.set(key, kept);
            return kept;
        }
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
            const most = keepValues(out.length);
            while (shared.values.size > most) shared.values.delete(shared.values.keys().next().value);
            return out;
        }).catch((err) => { shared.values.delete(key); throw err; }));
        return shared.values.get(key);
    }

    // -- gates a mixture fits (SCIMAP Pro's tl.gmmGate) ------------------------

    function gmmKey(g) {
        return [nbId(), g.p.layer || "", g.p.log ? 1 : 0, g.stamp || ""].join("|");
    }

    /** `{marker: {image: gate}}` fitted so far on the step's values. */
    function gmmTable(g) {
        const key = gmmKey(g);
        if (!shared.gmm.has(key)) {
            if (shared.gmm.size > 8) shared.gmm.delete(shared.gmm.keys().next().value);
            shared.gmm.set(key, {});
        }
        return shared.gmm.get(key);
    }

    /** SCIMAP Pro's fit of these markers in every image, once each. */
    async function fetchGmm(g, markers) {
        const key = gmmKey(g);
        const table = gmmTable(g);
        const waits = new Set();
        const wanted = markers.filter((m) => {
            if (m in table) return false;
            const busy = shared.gmmWait.get(key + "|" + m);
            if (busy) waits.add(busy);
            return !busy;
        });
        if (wanted.length) {
            const q = new URLSearchParams({ markers: wanted.join(","), log: g.p.log ? "1" : "0", cell: cellOf(g.stamp) });
            if (g.p.layer) q.set("layer", g.p.layer);
            const job = json("/gate/gmm?" + q.toString())
                .then((answer) => wanted.forEach((m) => { table[m] = (answer.gmm || {})[m] || {}; }))
                .finally(() => wanted.forEach((m) => shared.gmmWait.delete(key + "|" + m)));
            wanted.forEach((m) => shared.gmmWait.set(key + "|" + m, job));
            waits.add(job);
        }
        await Promise.all(waits);
    }

    // -- the step's state ------------------------------------------------------

    const plain = (v) => (v && typeof v === "object" && !Array.isArray(v) ? JSON.parse(JSON.stringify(v)) : {});

    function state(cell, ctx) {
        const local = ctx.local(cell.id);
        if (!local.gate) {
            const p = cell.params || {};
            local.gate = {
                p: {
                    // The images included: null is every image.
                    shown: Array.isArray(p.shown) && p.shown.length ? p.shown.slice() : null,
                    // The image the two-marker plot shows: null is all of them.
                    focus: p.focus || null,
                    layer: p.layer || null,
                    log: p.log === undefined ? null : Boolean(p.log),
                    marker: p.marker || null,
                    markerB: p.markerB || null,
                    // Whether the person chose the second marker. Until they do it follows the X
                    // marker's partner from the marker graph (setup.pairs). A notebook saved before
                    // this flag kept its second marker as chosen.
                    markerBHand: p.markerBHand === undefined ? Boolean(p.markerB) : Boolean(p.markerBHand),
                    drafts: plain(p.drafts),
                    // Automatic gates the person looked at and kept: `{marker: {image: value}}`.
                    checked: plain(p.checked),
                    quadrant: p.quadrant || null,
                },
                undo: [],
                redo: [],
                setup: null,
                setupKey: null,
                sel: new Set(),        // images ticked: what the row of actions and the top line move
                tab: "all", q: "", iq: "", only: "all", sort: "check",
                tick: 0,               // bumped where the rows may take a new order
                run: null,             // an Auto gate under way: {k, n, stop}
                said: null,            // what the last action did, until the next change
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
    /** The step's images, or the ones chosen in its settings. */
    function images(g) {
        const list = (g.setup && g.setup.images) || [];
        const key = g.p.shown || null;
        if (g._images && g._images.setup === list && g._images.key === key) return g._images.out;
        const chosen = key ? new Set(key) : null;
        const some = chosen ? list.filter((i) => chosen.has(i.name)) : list;
        const out = (some.length ? some : list).map((i) => i.name);
        g._images = { setup: list, key, out };
        return out;
    }

    /** `{image: [every image on its viewer project]}`: the pieces of a split image share one gate there. */
    function pieces(g) {
        const list = (g.setup && g.setup.images) || [];
        if (g._pieces && g._pieces.setup === list) return g._pieces.of;
        const by = new Map();
        list.forEach((i) => { if (!by.has(i.project)) by.set(i.project, []); by.get(i.project).push(i.name); });
        const of = new Map(list.map((i) => [i.name, by.get(i.project)]));
        g._pieces = { setup: list, of };
        return of;
    }

    /** The images a gate set on `names` goes to: the pieces of a split image move together, since the viewer
     *  keeps one gate for them (2026-12-11). */
    function targets(g, names) {
        const of = pieces(g);
        const out = new Set();
        names.forEach((name) => (of.get(name) || [name]).forEach((x) => out.add(x)));
        return [...out];
    }

    /** The images the top line and the row of actions work on: the ticked ones, else all. */
    function scope(g) {
        const all = images(g);
        if (!g.sel || !g.sel.size) return all;
        const key = [...g.sel].join("\u0001");
        if (g._scope && g._scope.all === all && g._scope.key === key) return g._scope.out;
        const some = all.filter((i) => g.sel.has(i));
        const out = some.length ? some : all;
        g._scope = { all, key, out };
        return out;
    }

    const picked = (g) => scope(g) !== images(g);

    /** `{marker, images}` of gates in force that differ between images on one viewer project, among those
     *  changed. Empty when every viewer project's images agree, which a save needs. */
    function splitGates(g, markers) {
        const groups = [...new Set(pieces(g).values())].filter((names) => names.length > 1);
        const out = [];
        markers.forEach((m) => groups.forEach((names) => {
            if (!names.some((img) => draft(g, m, img))) return;
            const vals = names.map((img) => gateOf(g, m, img));
            if (vals.some((v) => !((v === null && vals[0] === null) || same(v, vals[0])))) out.push({ marker: m, images: names });
        }));
        return out;
    }

    /** Whether the pieces of `img`'s split image hold different unsaved gates for `marker`: ones an earlier
     *  fit filled per piece, which the viewer refuses. */
    function piecesDiffer(g, marker, img) {
        const names = pieces(g).get(img) || [];
        if (names.length < 2) return false;
        const vals = names.map((i) => draft(g, marker, i)).filter(Boolean).map((d) => Number(d.value));
        return vals.length > 1 && vals.some((v) => !same(v, vals[0]));
    }

    function locked(g, marker) {
        const s = g.setup && g.setup.status && g.setup.status[marker];
        return s === "locked" || s === "approved" ? s : null;
    }

    /** Who set the gate in force: "hand", "auto" (a mixture), "ai", or null with none. */
    function setBy(g, marker, image) {
        const d = draft(g, marker, image);
        if (d) {
            if (d.clear) return null;
            // A fill from before fills said so: per piece, never moved by a person (those carry a time).
            if (d.gmm || (d.gmm === undefined && !d.at && d.base === null && piecesDiffer(g, marker, image))) return "auto";
            return "hand";
        }
        if (stored(g, marker, image) === null) return null;
        const s = g.setup.by && g.setup.by[marker];
        return (s && s[image]) || "hand";
    }

    // -- a marker's gates, counted -------------------------------------------------

    const median = (list) => {
        const s = list.slice().sort((a, b) => a - b);
        const k = s.length >> 1;
        return !s.length ? null : s.length % 2 ? s[k] : (s[k - 1] + s[k]) / 2;
    };

    /** Automatic gates far from the same marker's in the other images, of `list` `[{image, value, by, ok}]`:
     *  past 5.2 median absolute deviations, compared on a log scale (`logged`: the values already are).
     *  Needs 8 images with a gate; ones the person kept as they are (`ok`) are left out. */
    function outliers(list, logged) {
        if (list.length < 8) return [];
        const at = (v) => (logged ? v : Math.log1p(Math.max(v, 0)));
        const mid = median(list.map((x) => at(x.value)));
        const spread = Math.max(median(list.map((x) => Math.abs(at(x.value) - mid))), 0.015 * Math.abs(mid), 1e-9);
        return list.filter((x) => x.by === "auto" && !x.ok && Math.abs(at(x.value) - mid) > 5.2 * spread).map((x) => x.image);
    }

    /** One marker over the images shown: `{hand, auto, ai, none, fill, check}` -- gates by who set them, images
     *  without one, those of them a fit could still fill, and the ones to check. Kept until any of it changes. */
    function stat(g, m) {
        const imgs = images(g);
        const drafts = g.p.drafts[m];
        const checked = g.p.checked && g.p.checked[m];
        const fit = gmmTable(g)[m];
        g._stats = g._stats || new Map();
        const old = g._stats.get(m);
        if (old && old.setup === g.setup && old.imgs === imgs && old.drafts === drafts && old.checked === checked && old.fit === fit) return old;
        const s = { setup: g.setup, imgs, drafts, checked, fit, hand: 0, auto: 0, ai: 0, none: 0, fill: 0, check: new Set(), kind: "none" };
        const list = [];
        imgs.forEach((image) => {
            const by = setBy(g, m, image);
            if (by === null) {
                s.none += 1;
                if (!fit || number(fit[image])) s.fill += 1;
                return;
            }
            s[by] += 1;
            const value = gateOf(g, m, image);
            const ok = checked && checked[image] !== undefined && same(Number(checked[image]), value);
            list.push({ image, value, by, ok });
        });
        if (locked(g, m)) s.fill = 0;
        outliers(list, g.p.log || layerLogged(g, g.p.layer)).forEach((image) => s.check.add(image));
        s.kind = !list.length ? "none" : s.none ? "part" : s.auto || s.ai ? "auto" : "hand";
        g._stats.set(m, s);
        return s;
    }

    const number = (v) => typeof v === "number" && isFinite(v);

    /** Every marker's `stat`, summed. */
    function totals(g) {
        const t = { markers: 0, full: 0, fill: 0, hand: 0, auto: 0, ai: 0, none: 0, check: 0, checkMarkers: 0 };
        ((g.setup && g.setup.markers) || []).forEach((m) => {
            const s = stat(g, m);
            t.markers += 1;
            if (!s.none) t.full += 1;
            if (s.fill) t.fill += 1;
            t.hand += s.hand; t.auto += s.auto; t.ai += s.ai; t.none += s.none;
            t.check += s.check.size;
            if (s.check.size) t.checkMarkers += 1;
        });
        t.all = t.hand + t.auto + t.ai + t.none;
        return t;
    }

    function changedMarkers(g) {
        return Object.keys(g.p.drafts).filter((m) => Object.keys(g.p.drafts[m] || {}).length);
    }

    const sizes = new WeakMap();
    function draftCount(g) {
        return Object.values(g.p.drafts).reduce((sum, per) => {
            if (!per) return sum;
            if (!sizes.has(per)) sizes.set(per, Object.keys(per).length);
            return sum + sizes.get(per);
        }, 0);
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

    /** Put `per` back as `marker`'s changes; none left takes the marker out. A marker's changes are never edited
     *  in place: undo and the counts keep the ones before. */
    function keep(g, marker, per) {
        if (Object.keys(per).length) g.p.drafts[marker] = per;
        else delete g.p.drafts[marker];
    }

    /** The latest gate wins, never a question (owner, 2026-12-22): an unsaved change here whose viewer gate
     *  moved since is kept only when it was made after the page saw the viewer move, and dropped for the
     *  viewer's otherwise. Returns the markers whose change went to the viewer's. */
    function settleConflicts(g) {
        const dropped = [];
        conflicts(g).forEach((c) => {
            const d = draft(g, c.marker, c.image);
            if (!d) return;
            const per = Object.assign({}, g.p.drafts[c.marker]);
            const seen = (g.viewerAt || {})[c.marker + "\u0001" + c.image] || 0;
            // A conflict means the viewer moved after this change was made (its `base` is what the viewer held
            // then), so the viewer's is the later -- also when the move happened with this page closed (the
            // viewer opened in this tab, the usual way; the review of 2026-12-22 found the older change kept).
            // The change wins only when it was made after the page saw the viewer move.
            if (!(seen && d.at && d.at > seen)) {
                delete per[c.image];
                if (!dropped.includes(c.marker)) dropped.push(c.marker);
            } else {
                per[c.image] = Object.assign({}, d, { base: c.viewer });
            }
            keep(g, c.marker, per);
        });
        return dropped;
    }

    function settle(view) {
        const { g } = view;
        if (!conflicts(g).length) return;
        const dropped = settleConflicts(g);
        save(g, view.cell, view.ctx, ["drafts"]);
        if (dropped.length) view.ctx.toast("Kept the viewer's newer gate for " + names(dropped, 4) + ".");
    }

    /** "CD3, CD8 and 4 more". */
    function names(list, most) {
        if (list.length <= most) return list.length < 2 ? list.join("") : list.slice(0, -1).join(", ") + " and " + list[list.length - 1];
        return list.slice(0, most).join(", ") + " and " + (list.length - most) + " more";
    }

    /** Drop the unsaved changes the viewer now holds (a save that took on some
     *  images and not others keeps only the rest). True when any went. */
    function dropSaved(g) {
        let dropped = false;
        // An image the step's data does not hold (a subset none of its cells passed into): its change can never
        // be applied, so it is not "not applied yet" (2026-12-11).
        const held = new Set(((g.setup && g.setup.images) || []).map((i) => i.name));
        changedMarkers(g).forEach((m) => {
            const per = {};
            Object.entries(g.p.drafts[m]).forEach(([img, d]) => {
                const now = stored(g, m, img);
                if ((held.size && !held.has(img)) || (d.clear ? now === null : now !== null && same(now, Number(d.value)))) dropped = true;
                else per[img] = d;
            });
            keep(g, m, per);
        });
        return dropped;
    }

    // -- changing gates ------------------------------------------------------------

    const snapshot = (g) => ({ drafts: Object.assign({}, g.p.drafts), checked: Object.assign({}, g.p.checked) });

    function pushUndo(g) {
        g.undo.push(snapshot(g));
        if (g.undo.length > 200) g.undo.shift();
        g.redo = [];
        g.said = null;
    }

    function undoRedo(view, which) {
        const { g } = view;
        const from = which === "undo" ? g.undo : g.redo;
        const to = which === "undo" ? g.redo : g.undo;
        if (!from.length || g.run) return;
        to.push(snapshot(g));
        Object.assign(g.p, from.pop());
        g.said = null;
        g.tick += 1;
        window.PlexoraTelemetry?.friction("notebook.gate.set", which);
        commit(view);
    }

    /** One gate change made by hand, for the usage counts: a drag, a nudge held down and a typed value each once. */
    const counted = () => window.PlexoraTelemetry?.useOnce("notebook.gate.set", "manual");

    /** No gate, said to the viewer: a line above every cell (set_gate's `empty`). */
    function clearValue(view, marker) {
        const vals = view.vals && view.vals[marker];
        const max = vals && Number.isFinite(vals.max) ? vals.max : 1e6;
        return max + Math.max(1e-6, Math.abs(max) * 1e-4);
    }

    /** Set `marker`'s gate on `imgs` (and the pieces that go with them) to `valueOf(image)`: a number, null to
     *  clear it, undefined to leave it. */
    function setGate(view, marker, imgs, valueOf) {
        const { g } = view;
        if (locked(g, marker)) return;
        const per = Object.assign({}, g.p.drafts[marker]);
        const at = Date.now();
        targets(g, imgs).forEach((img) => {
            const value = valueOf(img);
            if (value === undefined) return;
            const now = stored(g, marker, img);
            const base = per[img] ? per[img].base : now;
            if (value === null) {
                if (now === null) delete per[img];
                else per[img] = { value: clearValue(view, marker), clear: true, base, at };
            } else if (now !== null && same(now, value)) {
                delete per[img];
            } else {
                per[img] = { value, base, at };
            }
        });
        keep(g, marker, per);
    }

    function commit(view) {
        const { g } = view;
        save(g, view.cell, view.ctx, ["drafts", "checked"]);
        update(view);
    }

    /** One change by a button: recorded for undo, kept, shown. */
    function act(view, change) {
        const { g } = view;
        pushUndo(g);
        change();
        g.tick += 1;
        commit(view);
    }

    // -- Auto gate -------------------------------------------------------------------

    /** Whether Auto gate may set `marker` in `image`. `which`: "none" fills what is not set, "redo" fits the
     *  automatic gates again too, "all" replaces every gate. Under the first two a gate set by hand, by AI or in
     *  the viewer stays. */
    function takes(g, which, marker, image) {
        if (which === "all") return true;
        const by = setBy(g, marker, image);
        if (by === null) return true;
        // Pieces of one image filled apart: the viewer refuses those, so they take the one fit.
        return by === "auto" && (which === "redo" || Boolean(draft(g, marker, image) && piecesDiffer(g, marker, image)));
    }

    /** The changes Auto gate makes from the fits in hand: `{marker: {image: draft}}`. A locked marker is never set. */
    function gmmFill(g, which, markers, imgs) {
        const table = gmmTable(g);
        const out = {};
        markers.forEach((m) => {
            const fit = table[m];
            if (!fit || locked(g, m)) return;
            targets(g, imgs).forEach((img) => {
                const value = fit[img];
                if (!number(value) || !takes(g, which, m, img)) return;
                const d = draft(g, m, img);
                const now = stored(g, m, img);
                if (d ? d.gmm && same(Number(d.value), value) : now !== null && same(now, value)) return;
                (out[m] = out[m] || {})[img] = { value, base: d ? d.base : now, gmm: true };
            });
        });
        return out;
    }

    /** The markers Auto gate has something to do for: ones not fitted yet, or with a fit it can use. */
    function gmmTodo(g, which, markers, imgs) {
        const table = gmmTable(g);
        return markers.filter((m) => !locked(g, m) &&
            imgs.some((img) => (!(m in table) || number(table[m][img])) && takes(g, which, m, img)));
    }

    /** Auto gate, a few markers at a time so the count moves and Stop is quick: every gate it sets is one undo.
     *  `only`: `{markers, images}`, the open marker's own button. */
    async function autoGate(view, which, only) {
        const { g, cell, ctx } = view;
        if (g.run || !g.setup) return;
        const imgs = only ? only.images : images(g);
        const markers = only ? only.markers : g.setup.markers || [];
        const todo = gmmTodo(g, which, markers, imgs);
        if (!todo.length) return;
        const key = gmmKey(g);
        const run = { k: 0, n: todo.length, stop: false, one: only ? markers[0] : null };
        g.run = run;
        g.said = null;
        update(view);
        let failed = "";
        try {
            while (run.k < todo.length && !run.stop) {
                await fetchGmm(g, todo.slice(run.k, run.k + 4));
                if (gmmKey(g) !== key) { g.run = null; return; }     // other values were chosen meanwhile
                run.k = Math.min(todo.length, run.k + 4);
                update(g.view || view);
            }
        } catch (err) {
            failed = err.message;
        }
        g.run = null;
        const did = todo.slice(0, run.k);
        const fill = gmmFill(g, which, did, imgs);
        const set = Object.keys(fill);
        if (set.length) {
            pushUndo(g);
            set.forEach((m) => { g.p.drafts[m] = Object.assign({}, g.p.drafts[m], fill[m]); });
        }
        const table = gmmTable(g);
        g.said = { failed, stopped: run.stop && run.k < todo.length, one: run.one, markers: set.length, images: imgs.length,
            gates: set.reduce((sum, m) => sum + Object.keys(fill[m]).length, 0),
            unfit: did.reduce((sum, m) => sum + imgs.filter((img) => !number((table[m] || {})[img])).length, 0),
            undo: set.length ? g.undo.length : 0 };
        g.tick += 1;
        if (set.length && !only) {
            // Where to look next: the first marker with a gate to check, else the first one just gated.
            const flagged = set.find((m) => stat(g, m).check.size);
            g.tab = flagged ? "check" : "auto";
            g.q = "";
            g.only = "all";
            g.sort = "check";
            g.p.marker = flagged || set[0];
            g.p.markerB = followB(g.setup, g.p);
            g.tabHeld = g.p.marker;
            g.reveal = true;
        }
        save(g, cell, ctx, ["drafts", "checked", "marker", "markerB"]);
        const now = g.view || view;
        if (set.length && !only) paint(now); else update(now);
    }

    // -- applying ---------------------------------------------------------------------

    /** The footer's button: apply every change; with none, count the applied gates again on data made anew. */
    async function applyGates(view) {
        if (!changedMarkers(view.g).length && refreshable(view)) return refreshGates(view);
        return saveGates(view, null);
    }

    /** Apply, and for a step opened from Cell types' Edit gates the way back: once the gates are applied (the
     *  run's end, `body`), this step folds and Cell types is recomputed. Nothing to apply goes back at once; a
     *  refusal stays here to be sorted. */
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
     *  gates were applied. The footer then counts the applied gates again on the data as it is; Keep as is would
     *  keep the old counts. */
    function refreshable(view) {
        const { g, cell } = view;
        return cell.state === "outdated" && Boolean(g.setup && g.setup.savable)
            && Object.keys((g.setup && g.setup.stored) || {}).length > 0;
    }

    function refreshGates(view) {
        const { g, cell, ctx } = view;
        ctx.setParams(cell.id, { drafts: {}, only: null, refresh: true, layer: g.p.layer,
            log: g.p.log, marker: g.p.marker, markerB: g.p.markerB, revisions: g.setup.revision || {} }, true);
        ctx.run(cell.id);
        return true;
    }

    // -- cells, grouped by image ----------------------------------------------------

    const BINS = 80;
    /** Past this many cells a line being dragged is counted from the histogram; letting go counts every cell. */
    const LIVE_CELLS = 4e6;

    /** Where each image's cells go once grouped: `{code, start, total}`, `code` each cell's place in the step's
     *  images (-1: none of them). */
    function layoutOf(view) {
        const { g, ident } = view;
        const list = (g.setup && g.setup.images) || [];
        if (g._layout && g._layout.ident === ident && g._layout.list === list) return g._layout;
        // Each row's own image value (a piece of a split image, `_s1`, is no project's name), else its project.
        const own = ident.meta.images && ident.arrays.image_codes;
        const called = (own ? ident.meta.images : ident.meta.projects) || [];
        const place = new Map(list.map((i, k) => [i.name, k]));
        const codeTo = called.map((nm) => (place.has(nm) ? place.get(nm) : -1));
        const codes = own ? ident.arrays.image_codes : ident.arrays.codes;
        const code = new Int16Array(codes.length);
        const start = new Int32Array(list.length + 1);
        for (let i = 0; i < codes.length; i += 1) {
            const c = codes[i];
            const k = c < codeTo.length ? codeTo[c] : -1;
            code[i] = k;
            if (k >= 0) start[k + 1] += 1;
        }
        for (let k = 0; k < list.length; k += 1) start[k + 1] += start[k];
        g._layout = { ident, list, code, start, place, total: start[list.length] };
        return g._layout;
    }

    const groupedOf = new WeakMap();

    /** A marker's values grouped by image, in the cells' own order, so two markers line up cell by cell. */
    function grouped(view, marker) {
        const vals = view.vals[marker];
        if (!vals || !view.ident) return null;
        const layout = layoutOf(view);
        const kept = groupedOf.get(vals);
        if (kept && kept.layout === layout) return kept;
        const data = new Float32Array(layout.total);
        const next = layout.start.slice();
        const { code } = layout;
        for (let i = 0; i < code.length; i += 1) {
            const k = code[i];
            if (k >= 0) { data[next[k]] = vals[i]; next[k] += 1; }
        }
        const made = { layout, data, seen: new Map(), paths: new Map(), range: null, bins: null };
        groupedOf.set(vals, made);
        return made;
    }

    /** The values a marker's plots span: its cells without the few most extreme, and every gate it has. */
    function fitRange(view, marker) {
        const { g } = view;
        const G = grouped(view, marker);
        if (!G) return null;
        if (!G.span) {
            const step = Math.max(1, Math.ceil(G.data.length / 200000));
            const some = [];
            for (let i = 0; i < G.data.length; i += step) if (!Number.isNaN(G.data[i])) some.push(G.data[i]);
            const sorted = Float32Array.from(some).sort();
            // Plain intensities have a long tail; on a log scale it is short.
            const cut = g.p.log || layerLogged(g, g.p.layer) ? 0.0005 : 0.005;
            const at = (q) => (sorted.length ? sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(q * (sorted.length - 1))))] : 0);
            G.span = [at(cut), at(1 - cut)];
            if (!(G.span[1] > G.span[0])) G.span = [G.span[0] - 0.5, G.span[0] + 0.5];
        }
        let [lo, hi] = G.span;
        (g.setup.images || []).forEach((i) => {
            const v = gateOf(g, marker, i.name);
            if (v !== null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
        });
        const pad = (hi - lo) * 0.02;
        const range = [lo - pad, hi + pad];
        if (!G.range || Math.abs(G.range[0] - range[0]) > 1e-9 || Math.abs(G.range[1] - range[1]) > 1e-9) {
            G.range = range;
            G.bins = null;
            G.paths.clear();
        }
        return G.range;
    }

    /** Each image's cells in `BINS` steps of the range. */
    function binned(G) {
        if (G.bins) return G.bins;
        const n = G.layout.list.length;
        const [lo, hi] = G.range;
        const bins = new Float32Array(n * BINS);
        const per = BINS / (hi - lo);
        for (let k = 0; k < n; k += 1) {
            for (let i = G.layout.start[k]; i < G.layout.start[k + 1]; i += 1) {
                const b = Math.floor((G.data[i] - lo) * per);
                if (b >= 0 && b < BINS) bins[k * BINS + b] += 1;
            }
        }
        G.bins = bins;
        return bins;
    }

    /** The histogram of `imgs` together, as an SVG path 100 wide and 40 high. */
    function shape(G, imgs, key) {
        const known = G.paths.get(key);
        if (known && known.imgs === imgs) return known.d;
        const bins = binned(G);
        const sum = new Float64Array(BINS);
        imgs.forEach((img) => {
            const k = G.layout.place.get(img);
            if (k !== undefined) for (let b = 0; b < BINS; b += 1) sum[b] += bins[k * BINS + b];
        });
        let top = 0;
        const y = Array.from(sum, (v, b) => {
            const s = ((sum[b - 1] || 0) + 2 * v + (sum[b + 1] || 0)) / 4;
            top = Math.max(top, s);
            return s;
        });
        const w = 100 / BINS;
        const d = !top ? "M0 40H100" : "M0 40" + y.map((v, b) => "L" + ((b + 0.5) * w).toFixed(2) + " " + (40 - (38 * v) / top).toFixed(1)).join("") + "L100 40Z";
        G.paths.set(key, { imgs, d });
        return d;
    }

    /** Cells of `img` above `gate`: every one compared, or read off the histogram while a line moves over a
     *  very large table (`rough`). */
    function above(G, img, gate, rough) {
        const k = G.layout.place.get(img);
        if (k === undefined) return 0;
        const kept = G.seen.get(k);
        if (kept && kept.gate === gate && (rough || !kept.rough)) return kept.n;
        let count = 0;
        const from = G.layout.start[k];
        const to = G.layout.start[k + 1];
        if (rough && G.range) {
            const bins = binned(G);
            const at = ((gate - G.range[0]) / (G.range[1] - G.range[0])) * BINS;
            const b = Math.max(0, Math.min(BINS - 1, Math.floor(at)));
            for (let i = b + 1; i < BINS; i += 1) count += bins[k * BINS + i];
            count = Math.round(count + bins[k * BINS + b] * Math.max(0, Math.min(1, b + 1 - at)));
        } else {
            const { data } = G;
            for (let i = from; i < to; i += 1) if (data[i] > gate) count += 1;
        }
        G.seen.set(k, { gate, n: count, rough: Boolean(rough) });
        return count;
    }

    /** Per image shown (or of `imgs`): cells, and positive for `marker` (null: no gate). The share is of the
     *  cells of the images that have a gate. */
    function count(view, marker, imgs, rough) {
        const { g } = view;
        const G = grouped(view, marker);
        if (!G) return null;
        const per = {};
        let total = 0;
        let positive = 0;
        let within = 0;
        let gated = false;
        (imgs || images(g)).forEach((img) => {
            const k = G.layout.place.get(img);
            const cells = k === undefined ? 0 : G.layout.start[k + 1] - G.layout.start[k];
            const gate = gateOf(g, marker, img);
            const pos = gate === null ? null : above(G, img, gate, rough);
            per[img] = { cells, positive: pos, gate };
            total += cells;
            if (gate !== null) { positive += pos; within += cells; gated = true; }
        });
        return { per, cells: gated ? within : total, positive: gated ? positive : null };
    }

    /** The four quadrants of A against B over the images of `imgs` with a gate for both:
     *  `{pp, pn, np, nn, cells}`, or null when none has. */
    function quadrants(view, markerA, markerB, imgs) {
        const { g } = view;
        const A = grouped(view, markerA);
        const B = grouped(view, markerB);
        if (!A || !B) return null;
        const q = { pp: 0, pn: 0, np: 0, nn: 0, cells: 0 };
        let any = false;
        imgs.forEach((img) => {
            const ga = gateOf(g, markerA, img);
            const gb = gateOf(g, markerB, img);
            const k = A.layout.place.get(img);
            if (ga === null || gb === null || k === undefined) return;
            any = true;
            const to = A.layout.start[k + 1];
            for (let i = A.layout.start[k]; i < to; i += 1) {
                if (A.data[i] > ga) { if (B.data[i] > gb) q.pp += 1; else q.pn += 1; } else if (B.data[i] > gb) q.np += 1; else q.nn += 1;
            }
            q.cells += to - A.layout.start[k];
        });
        return any ? q : null;
    }

    /** The chosen quadrant's cells over every row of the working file. */
    function quadrantRows(view, which) {
        const { g } = view;
        const a = view.vals[g.p.marker];
        const b = view.vals[g.p.markerB];
        const { code, list } = layoutOf(view);
        const shown = new Set(looked(g));
        const gate = (m) => list.map((i) => (shown.has(i.name) ? gateOf(g, m, i.name) : null));
        const ga = gate(g.p.marker);
        const gb = gate(g.p.markerB);
        const rows = new Uint8Array(code.length);
        for (let i = 0; i < code.length; i += 1) {
            const k = code[i];
            if (k < 0 || ga[k] === null || gb[k] === null) continue;
            if ((a[i] > ga[k] ? "p" : "n") + (b[i] > gb[k] ? "p" : "n") === which) rows[i] = 1;
        }
        return rows;
    }

    /** The images the two-marker plot shows: the one focused, else all. */
    function looked(g) {
        const all = images(g);
        if (!g.p.focus || !all.includes(g.p.focus)) return all;
        if (!g._looked || g._looked[0] !== g.p.focus) g._looked = [g.p.focus];
        return g._looked;
    }

    /** The gate in force for `marker` over `imgs`: the middle one, and whether they differ. */
    function level(g, marker, imgs) {
        const vals = imgs.map((img) => gateOf(g, marker, img)).filter((v) => v !== null);
        return { value: median(vals), n: vals.length, varies: vals.some((v) => !same(v, vals[0])) };
    }

    function pct(part, whole) {
        if (!whole || part === null) return "–";
        const v = (100 * part) / whole;
        return v.toFixed(v < 10 ? 2 : 1) + "%";
    }

    function fmt(v) {
        if (v === null || v === undefined || !Number.isFinite(v)) return "";
        const a = Math.abs(v);
        return a >= 1000 ? v.toFixed(0) : a >= 100 ? v.toFixed(1) : a >= 1 ? v.toFixed(2) : v.toPrecision(3);
    }

    const many = (k, word) => n(k) + " " + word + (k === 1 ? "" : "s");

    // -- the body ------------------------------------------------------------------

    function body(cell, ctx) {
        const g = state(cell, ctx);
        // A run that finished since: its gates are the viewer's now.
        const runId = cell.run && cell.run.status === "done" ? cell.run.run_id : null;
        if (runId && runId !== g.seenRun) {
            g.seenRun = runId;
            g.setupKey = null;
            g.p.drafts = plain((cell.params || {}).drafts);
            g.undo = [];
            g.redo = [];
            g.said = null;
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
        g.stamp = [view.cell.id, stamp, g.setup.data_stamp || ""].join("|");
        paint(view);
    }

    function paint(view) {
        const { node, g } = view;
        const before = view.refs;
        const scroll = { list: before.list ? before.list.scrollTop : 0, rows: before.rows ? before.rows.scrollTop : 0 };
        g.view = view;
        node.innerHTML = "";
        view.refs = {};
        settle(view);
        if (!g.p.marker) {
            node.append(h("div.sm-gate-loading.sm-muted", null, "This data has no markers to gate."));
            return;
        }
        // Notices a button opens (an unsaved gate before the viewer, a layer switch): a row in the step, where
        // the eye is, never a float that lands in a side panel.
        view.refs.notice = h("div.sm-gate-notice-slot", { "aria-live": "polite" });
        node.append(header(view), view.refs.notice,
            h("div.sm-gate-main", null, markerSide(view),
                h("div.sm-gate-work", null, markerHead(view), h("div.sm-gate-cols", null, imageColumn(view), g.p.markerB ? pairColumn(view) : null))));
        view.refs.foot = h("div.sm-gate-foot", { hidden: true });
        node.append(view.refs.foot, footer(view));
        keys(view);
        update(view);
        view.refs.list.scrollTop = scroll.list;
        view.refs.rows.scrollTop = scroll.rows;
        requestAnimationFrame(() => { if (view.refs.list) { revealActive(view); paintMarkers(view); paintRows(view); } });
        loadData(view);
        drawPair(view);
    }

    async function loadData(view) {
        const { g } = view;
        const wanted = [g.p.marker, g.p.markerB].filter(Boolean);
        try {
            const [ident, ...vals] = await Promise.all([identity(g.stamp),
                ...wanted.map((m) => values(m, g.p.layer, g.p.log, g.stamp))]);
            view.ident = ident;
            view.vals = {};
            wanted.forEach((m, i) => { view.vals[m] = vals[i]; });
            view.error = "";
        } catch (err) {
            view.error = err.message;
        }
        if (view.refs.head) update(view);
    }

    // -- the top: what is gated, and the two ways to gate -----------------------------

    const SCOPES = [["none", "Only what is not set"], ["redo", "Everything except set by hand"], ["all", "Everything"]];

    function header(view) {
        const { g } = view;
        const r = view.refs;
        r.headline = h("p.sm-gate-headline");
        r.barHand = h("i.is-hand");
        r.barAi = h("i.is-ai");
        r.barAuto = h("i.is-auto");
        r.legend = h("div.sm-gate-legend");
        r.auto = button("Auto gate", { class: "sm-gate-big sm-gate-autobtn", onclick: () => {
            const t = totals(g);
            if (t.fill) autoGate(view, "none"); else autoMenu(view, r.autoMore);
        } });
        r.autoMore = h("button.sm-btn.sm-gate-big.sm-gate-caret", { type: "button", "aria-haspopup": "menu", "aria-expanded": "false",
            "aria-label": "Choose what to auto gate", onclick: (e) => autoMenu(view, e.currentTarget) }, icon("chevD", "xs"));
        const viewer = button("Gate on the image", { icon: "image", class: "sm-gate-big", onclick: (e) => viewInViewer(view, e.currentTarget) });
        // Guided analysis points at it (scimapGuide.js, `gate.viewer`).
        viewer.setAttribute("data-guide", "gate.viewer");
        // The footer's Apply, in view here once every marker has a gate: the footer is a screen or two below.
        r.saveTop = button("Apply gates", { class: "sm-gate-big sm-btn-primary", icon: "check", onclick: () => done(view) });
        r.saveTop.hidden = true;
        r.say = h("div.sm-gate-say", { role: "status" });
        r.why = whyNotImages(view);
        r.head = h("div.sm-gate-top", null,
            h("div.sm-gate-sum", null, r.headline, h("div.sm-gate-meter", { "aria-hidden": "true" }, r.barHand, r.barAi, r.barAuto), r.legend),
            h("div.sm-gate-go", null, h("span.sm-gate-split", null, r.auto, r.autoMore), viewer, r.saveTop), r.say, r.why);
        return r.head;
    }

    /** Why the assistant's gates come from the values and not from the staining, and the way to change that. */
    function whyNotImages(view) {
        const { g, cell, ctx } = view;
        const why = cell.not_on_images;
        if (!why || !totals(g).auto) return null;
        const missing = (ctx.view && ctx.view.images_missing) || [];
        if (why.add && !missing.length) return null;
        return h("div.sm-gate-basis", null, h("span", null, "Fitted to the values, not checked on the staining: " + why.why + "."),
            why.add && window.ScimapWorkflow ? link("Add an image", () => window.ScimapWorkflow.linkImage(ctx.ws, missing[0])) : null);
    }

    /** What to auto gate, each with the gates it would set. */
    function autoMenu(view, anchor) {
        const { g } = view;
        const t = totals(g);
        const replaced = t.hand + t.ai;
        const say = {
            none: many(t.none, "gate") + ". Keeps every gate you have.",
            redo: many(t.none + t.auto, "gate") + ". Fits the automatic ones again.",
            all: many(t.all, "gate") + ". " + (replaced ? "Replaces " + n(replaced) + " set by hand" + (t.ai ? " or AI." : ".") : "None are set by hand."),
        };
        const off = { none: !t.fill, redo: !(t.none + t.auto), all: false };
        const menu = h("div.sm-gate-menu", { role: "menu", "aria-label": "Auto gate" }, SCOPES.map(([id, label]) =>
            h("button.sm-gate-item", { type: "button", role: "menuitem", disabled: off[id] ? true : null,
                onclick: () => { UI().close(); autoGate(view, id); } }, h("b", null, label), h("span", null, say[id]))));
        UI().float(anchor, menu, { width: 292, align: "end" });
    }

    const link = (label, onclick) => h("button.sm-gate-link", { type: "button", onclick }, label);

    function paintHead(view) {
        const { g } = view;
        const r = view.refs;
        const t = totals(g);
        const run = g.run;
        const left = t.markers - t.full;
        const none = t.none === t.all;
        r.headline.textContent = run && !run.one ? "Gating " + Math.min(run.n, run.k + 1) + " of " + many(run.n, "marker")
            : left ? n(t.full) + " of " + many(t.markers, "marker") + " gated" : "All " + many(t.markers, "marker") + " gated";
        const share = (v) => (t.all ? (100 * v) / t.all : 0) + "%";
        r.barHand.style.width = share(t.hand);
        r.barAi.style.width = share(t.ai);
        r.barAuto.style.width = share(Math.min(t.all - t.hand - t.ai, t.auto + (run && !run.one ? (t.none * run.k) / run.n : 0)));
        const key = (cls, k, word) => h("span", null, h("i.sm-gate-dot.is-" + cls, { "aria-hidden": "true" }), n(k) + " " + word);
        r.legend.replaceChildren(key("hand", t.hand, (t.hand === 1 ? "gate" : "gates") + " by hand"),
            ...(t.ai ? [key("ai", t.ai, "by AI")] : []), key("auto", t.auto, "automatic"), key("none", t.none, "not set"));
        label(r.auto, t.fill ? "Auto gate " + (t.fill === t.markers && none ? "all " : "") + many(t.fill, "marker") : "Auto gate again");
        r.auto.disabled = r.autoMore.disabled = Boolean(run);
        // One dark button at a time: this one while a marker has no gate, then the footer's.
        [r.auto, r.autoMore].forEach((b) => b.classList.toggle("sm-btn-primary", Boolean(t.fill)));
        r.say.replaceChildren(...sentence(view, t, none).map((x) => (x instanceof Node ? x : h("span", null, x))));
        return t;
    }

    function label(btn, text) {
        const span = btn.querySelector("span:not(.sm-ic)");
        if (span && span.textContent !== text) span.textContent = text;
    }

    /** The line under the buttons: what a press will do, or what the last one did. */
    function sentence(view, t, none) {
        const { g } = view;
        const { run, said } = g;
        const per = many(images(g).length, "image");
        const check = t.check ? many(t.check, "gate") + " in " + many(t.checkMarkers, "marker") + " to check" : "";
        if (view.error) return ["The cells could not be read: " + view.error, link("Try again", () => loadData(view))];
        if (run) {
            return [run.stop ? "Stopping after these markers…" : run.one ? "Fitting " + run.one + "…"
                : "Fitting each marker in " + (images(g).length === 1 ? "the image" : "each of " + per) + ". You can stop and keep what is done.",
            run.stop || run.one ? "" : link("Stop", () => { run.stop = true; paintHead(view); })];
        }
        if (said && said.text) return [said.text];
        if (said) {
            const out = [];
            if (said.failed) out.push("Auto gate stopped: " + said.failed.replace(/\.$/, "") + ".");
            const unfit = said.unfit ? many(said.unfit, "gate") + " could not be fitted (too few cells)." : "";
            if (said.markers) {
                out.push((said.one || many(said.markers, "marker")) + " gated in " + many(said.images, "image") + "." +
                    (!said.one && t.hand + t.ai ? " " + many(t.hand + t.ai, "gate") + " set by hand" + (t.ai ? " or AI" : "") + (t.hand + t.ai === 1 ? " was" : " were") + " kept." : ""));
                out.push(unfit || (check && !said.one ? check + "." : ""));
                if (said.undo && said.undo === g.undo.length) out.push(link("Undo", () => undoRedo(view, "undo")));
            } else if (!said.failed) out.push(unfit || "Nothing to change: these gates are what the fit gives.");
            return out.filter(Boolean);
        }
        if (none) return ["Auto gate sets a gate for every marker in each image. Gating on the image is more accurate."];
        if (t.fill) return ["Auto gate fills only what is not set. Gates you set by hand are kept."];
        if (check) return [check + ": far from the same marker in the other images."];
        const held = ((g.setup && g.setup.markers) || []).filter((m) => stat(g, m).none).length;
        if (held) return [many(held, "marker") + (held === 1 ? " has" : " have") + " no gate: locked in the viewer, or too few cells to fit."];
        return [changedMarkers(g).length ? "Every marker has a gate. Apply to use them." : "Every marker has a gate."];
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
     *  the marker (the reason as its tooltip), with the switch to values that can. */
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
        const { g } = view;
        const go = () => { g.logBefore = undefined; onValues(view, to.layer, Boolean(to.log)); };
        if (draftCount(g)) confirmPop(view, anchor, "Gates not applied yet are on " + g.p.layer + ". Switching drops them.", "Drop and switch", go);
        else go();
    }

    /** The step on other values: its unsaved gates were on the ones before, so they go. */
    function onValues(view, layer, log) {
        const { g, cell, ctx } = view;
        Object.assign(g.p, { layer, log, drafts: {}, checked: {} });
        g.undo = [];
        g.redo = [];
        g.said = null;
        save(g, cell, ctx, ["layer", "log", "drafts", "checked"]);
        g.setupKey = null;
        load(view).catch((err) => failed(view, err));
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
        const { g } = view;
        if (v === g.p.layer) return;
        const go = () => {
            // Onto log-scaled values Log turns off; back on others it is as it was.
            let log = g.p.log;
            if (layerLogged(g, v)) {
                if (g.logBefore === undefined) g.logBefore = log;
                log = false;
            } else if (g.logBefore !== undefined) {
                log = g.logBefore;
                g.logBefore = undefined;
            }
            onValues(view, v, log);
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
        const each = (table, fn) => Object.fromEntries(Object.entries(table || {}).map(([m, per]) =>
            [m, Object.fromEntries(Object.entries(per).map(([img, d]) => [img, fn(d)]))]));
        const convert = (s) => ({
            drafts: each(s.drafts, (d) => Object.assign({}, d, { value: to(Number(d.value)) },
                d.base !== null && d.base !== undefined ? { base: to(Number(d.base)) } : null)),
            checked: each(s.checked, (v) => to(Number(v))),
        });
        Object.assign(g.p, convert(g.p));
        g.undo = g.undo.map(convert);
        g.redo = g.redo.map(convert);
        g.p.log = on;
        save(g, cell, ctx, ["log", "drafts", "checked"]);
        g.setupKey = null;
        load(view).catch((err) => failed(view, err));
    }

    /** What the gates are read on, and which images are in: the marker head's right end. */
    function settings(view, anchor) {
        const { g, cell, ctx } = view;
        const all = (g.setup.images || []).map((i) => i.name);
        const shown = images(g);
        const layers = g.setup.layers || [];
        const parts = [h("span.sm-gate-set-k", null, "Values"),
            h("div.sm-gate-set-list", { role: "radiogroup", "aria-label": "Values" }, layers.map((l) =>
                h("button.sm-gate-set-row", { type: "button", role: "radio", "aria-checked": l.name === g.p.layer ? "true" : "false",
                    onclick: () => { UI().close(); changeLayer(view, anchor, l.name); } },
                h("span", null, l.label), h("small", null, [l.hint, l.savable === false ? "explore only" : ""].filter(Boolean).join(" · ")),
                l.name === g.p.layer ? icon("check", "xs") : null)))];
        // Values already log-scaled: Log is off and stays off (no log taken twice).
        const preLogged = layerLogged(g, g.p.layer) && !g.p.log;
        const log = UI().toggle({ label: "Log", on: g.p.log, disabled: preLogged ? "Already log-scaled" : null,
            onChange: (on) => { UI().close(); changeLog(view, on); } });
        parts.push(h("label.sm-gate-set-line", null, h("span", null, "Log", h("small", null, preLogged ? "already log-scaled" : "log(value + 1)")), log.node));
        if (all.length > 1) {
            parts.push(h("div.sm-gate-set-line", null, h("span", null, "Images"),
                button(shown.length === all.length ? "All " + all.length : shown.length + " of " + all.length, { onclick: () => {
                    UI().close();
                    UI().pickList(anchor, { title: "Images", noun: "images", multiple: true, items: all, value: shown,
                        reanchor: () => view.refs.set,
                        onChange: (v) => {
                            g.p.shown = v.length && v.length < all.length ? v : null;
                            g.sel = new Set();
                            g.tick += 1;
                            save(g, cell, ctx, ["shown"]);
                            update(view);
                            drawPair(view);
                        } });
                } })));
        }
        const k = draftCount(g);
        if (k) {
            parts.push(h("div.sm-gate-set-line", null, h("span", null, "Not applied yet"),
                button("Discard " + many(k, "change"), { onclick: () => { UI().close(); act(view, () => { g.p.drafts = {}; }); } })));
        }
        UI().float(anchor, h("div.sm-gate-set", { role: "dialog", "aria-label": "Gate settings" }, parts), { width: 280, align: "end" });
    }

    // -- the markers -----------------------------------------------------------------

    const MARKER_H = 28;
    const KINDS = { hand: "Set by hand", auto: "Some or all automatic", part: "Set in some images", none: "Not set" };

    function markerSide(view) {
        const { g } = view;
        const r = view.refs;
        const big = images(g).length >= 8;
        if (!big && g.tab === "check") g.tab = "all";
        const tabs = UI().segmented({ label: "Show markers", value: g.tab, className: "sm-gate-tabs",
            choices: [{ value: "all", label: "All" }, { value: "auto", label: "Auto", tip: "Markers with an automatic gate" },
                ...(big ? [{ value: "check", label: "Check", tip: "Markers with a gate far from the other images'" }] : []),
                { value: "none", label: "None", tip: "Markers with an image not gated" }],
            onChange: (v) => { g.tab = v; g.tabHeld = null; r.list.scrollTop = 0; paintMarkers(view); } });
        r.search = h("input.sm-gate-search-in", { type: "text", placeholder: "Search markers", "aria-label": "Search markers",
            autocomplete: "off", spellcheck: "false",
            oninput: () => { g.q = r.search.value; r.list.scrollTop = 0; paintMarkers(view); } });
        r.search.value = g.q;
        r.listSay = h("span.sm-gate-list-say");
        r.markerRows = new Map();
        r.list = h("div.sm-gate-markers", { role: "listbox", "aria-label": "Markers", onscroll: () => paintMarkers(view) });
        return h("div.sm-gate-side", null, tabs.node, h("label.sm-gate-search", null, icon("search", "xs"), r.search), r.listSay,
            h("div.sm-gate-list", null, r.list));
    }

    /** The markers the tab and the search leave, in panel order. The marker opened from a tab stays in it. */
    function seen(g) {
        const q = g.q.trim().toLowerCase();
        const has = { all: () => true, auto: (s) => s.auto > 0, check: (s) => s.check.size > 0, none: (s) => s.none > 0 }[g.tab] || (() => true);
        return ((g.setup && g.setup.markers) || []).filter((m) => (!q || m.toLowerCase().includes(q)) &&
            (g.tab === "all" || m === g.tabHeld || has(stat(g, m))));
    }

    /** Rows `[from, to)` of `total` at `height` px that `box` shows, a few more each side. */
    function windowed(box, total, height, extra) {
        const shown = Math.ceil((box.clientHeight || 400) / height);
        const from = Math.max(0, Math.min(Math.floor(box.scrollTop / height) - extra, total - shown - 2 * extra));
        return [from, Math.min(total, from + shown + 2 * extra)];
    }

    /** Only the rows in view are in the page; the padding keeps the scroll bar's length. */
    function fillWindow(box, nodes, from, to, total, height) {
        const top = h("div", { "aria-hidden": "true", style: { height: from * height + "px" } });
        const end = h("div", { "aria-hidden": "true", style: { height: (total - to) * height + "px" } });
        const now = [...box.children].slice(1, -1);
        if (now.length === nodes.length && now.every((x, i) => x === nodes[i])) {
            box.firstChild.style.height = top.style.height;
            box.lastChild.style.height = end.style.height;
            return;
        }
        const keepAt = box.scrollTop;
        box.replaceChildren(top, ...nodes, end);
        if (box.scrollTop !== keepAt) box.scrollTop = keepAt;
    }

    function paintMarkers(view) {
        const { g } = view;
        const r = view.refs;
        const list = seen(g);
        r.listSay.textContent = list.length ? many(list.length, "marker") : "No markers here";
        const [from, to] = windowed(r.list, list.length, MARKER_H, 6);
        const all = images(g).length;
        fillWindow(r.list, list.slice(from, to).map((m) => {
            let row = r.markerRows.get(m);
            if (!row) {
                const tag = h("span.sm-gate-tag");
                const dot = h("i.sm-gate-dot");
                row = h("button.sm-gate-mk", { type: "button", role: "option", tabindex: "-1",
                    onclick: (e) => (e.shiftKey ? pickY(view, m) : pickX(view, m)) },
                h("span.sm-gate-mk-name", null, called(g, m)), locked(g, m) ? icon("lock", "xs") : null, tag, dot);
                row.fill = () => {
                    const s = stat(g, m);
                    const k = s.check.size;
                    row.classList.toggle("is-x", m === g.p.marker);
                    row.setAttribute("aria-selected", m === g.p.marker ? "true" : "false");
                    tag.textContent = k ? String(k) : s.kind === "part" && all > 1 ? all - s.none + "/" + all : "";
                    tag.classList.toggle("is-check", k > 0);
                    dot.className = "sm-gate-dot is-" + s.kind;
                    row.title = m + " · " + (locked(g, m) ? "locked in the viewer" : KINDS[s.kind]) +
                        (k ? " · " + many(k, "gate") + " to check" : "") + "\nShift-click: the second marker";
                };
                r.markerRows.set(m, row);
            }
            row.fill();
            return row;
        }), from, to, list.length, MARKER_H);
    }

    /** The marker open scrolled into view, by the least movement. */
    function revealActive(view) {
        const { g } = view;
        const box = view.refs.list;
        const at = seen(g).indexOf(g.p.marker);
        if (!box || at < 0 || !box.clientHeight) return;
        const top = at * MARKER_H;
        if (top < box.scrollTop) box.scrollTop = Math.max(0, top - 4);
        else if (top + MARKER_H > box.scrollTop + box.clientHeight) box.scrollTop = top + MARKER_H - box.clientHeight + 4;
    }

    function pickX(view, m) {
        const { g, cell, ctx } = view;
        if (!m || m === g.p.marker) return;
        if (m === g.p.markerB) g.p.markerB = g.p.marker;
        g.p.marker = m;
        g.p.markerB = followB(g.setup, g.p);
        g.p.quadrant = null;
        g.tabHeld = m;
        save(g, cell, ctx, ["marker", "markerB", "markerBHand", "quadrant"]);
        navigate(view);
    }

    function pickY(view, m) {
        const { g, cell, ctx } = view;
        if (!m || m === g.p.markerB) return;
        if (m === g.p.marker) g.p.marker = g.p.markerB;
        g.p.markerB = m;
        g.p.markerBHand = true;
        g.p.quadrant = null;
        save(g, cell, ctx, ["marker", "markerB", "markerBHand", "quadrant"]);
        navigate(view);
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

    /** The next marker (by `step`) in the list as it is filtered. */
    function neighbour(g, from, step) {
        const listed = seen(g);
        const list = listed.length ? listed : g.setup.markers || [];
        const at = list.indexOf(from);
        return list[((at < 0 && step < 0 ? 0 : at) + step + list.length) % list.length] || from;
    }

    function swap(view) {
        const { g, cell, ctx } = view;
        if (!g.p.markerB) return;
        [g.p.marker, g.p.markerB] = [g.p.markerB, g.p.marker];
        g.p.quadrant = null;
        save(g, cell, ctx, ["marker", "markerB", "quadrant"]);
        navigate(view);
    }

    /** Another marker or second marker: the lists stay, their rows and the plot follow. */
    function navigate(view) {
        const { g } = view;
        if (!view.refs.head || Boolean(view.refs.two) !== Boolean(g.p.markerB)) { paint(view); return; }
        g.tick += 1;
        g.said = null;
        view.refs.rows.scrollTop = 0;
        update(view);
        revealActive(view);
        paintMarkers(view);
        loadData(view);
        drawPair(view);
    }

    // -- the marker open: every image, one row each ------------------------------------

    function markerHead(view) {
        const { g } = view;
        const r = view.refs;
        r.name = h("b.sm-gate-name");
        r.state = h("span.sm-gate-state");
        r.lock = h("span", { hidden: true, "data-tooltip": "Unlock it in the viewer to change its gate" }, icon("lock", "xs"));
        const step = (d, name, word) => h("button.sm-gate-chev", { type: "button", "aria-label": word, "data-tooltip": word + (d < 0 ? "  ↑" : "  ↓"),
            onclick: () => pickX(view, neighbour(g, g.p.marker, d)) }, icon(name, "xs"));
        r.set = h("button.sm-gate-setbtn", { type: "button", "aria-haspopup": "dialog", "aria-expanded": "false",
            "data-tooltip": "What the gates are read on", onclick: (e) => settings(view, e.currentTarget) },
        h("span", null, g.setup.scale_label || g.p.layer || "Values"), icon("sliders", "xs"));
        return h("div.sm-gate-mhead", null, h("i.sm-gate-swatch.is-x", { "aria-hidden": "true" }), r.name, r.lock,
            h("span.sm-gate-nav", null, step(-1, "chevL", "Previous marker"), step(1, "chevR", "Next marker")), r.state, h("span.sm-spacer"),
            g.setup.savable ? null : exploreOnly(view), r.set);
    }

    const ROW_H = 41;
    const FILTERS = [["all", "All"], ["check", "To check"], ["hand", "By hand"], ["auto", "Automatic"], ["none", "Not set"]];
    const SORTS = [["check", "To check first"], ["name", "Name"], ["gate", "Highest gate"], ["pos", "Most positive"]];

    /** A field that picks one of a few choices. */
    function choice(name, choices, get, set) {
        const word = () => choices.find(([v]) => v === get())[1];
        const f = UI().field({ label: name, text: word(), onOpen: (anchor) => {
            if (UI().isOpen(anchor)) { UI().close(); return; }
            UI().pickList(anchor, { title: name, noun: "choices", search: false, items: choices.map(([value, l]) => ({ value, label: l })),
                value: get(), onChange: (v) => { set(v); f.set(word()); } });
        } });
        return f.node;
    }

    function imageColumn(view) {
        const { g } = view;
        const r = view.refs;
        const redo = () => { g.tick += 1; r.rows.scrollTop = 0; paintImages(view); };
        r.scope = h("b");
        r.unpick = link("Deselect", () => { g.sel = new Set(); update(view); });
        r.acts = h("span.sm-gate-acts");
        r.all = h("input", { type: "checkbox", "aria-label": "Select the images shown", title: "Select the images shown", onchange: () => {
            const next = new Set(g.sel);
            order(view).forEach((img) => (r.all.checked ? next.add(img) : next.delete(img)));
            g.sel = next;
            update(view);
        } });
        r.hint = h("span");
        const many8 = images(g).length > 8;
        r.pool = pooledRow(view);
        r.rowOf = new Map();
        r.rows = h("div.sm-gate-rows" + (many8 ? "" : ".is-few"), { onscroll: () => paintRows(view) });
        r.ticks = h("div.sm-gate-ticks", { "aria-hidden": "true" });
        const find = many8 ? h("input.sm-gate-find", { type: "text", "aria-label": "Search images", autocomplete: "off", spellcheck: "false",
            placeholder: "Search " + n(images(g).length) + " images", oninput: () => { g.iq = find.value; redo(); } }) : null;
        if (find) find.value = g.iq; else { g.iq = ""; g.only = "all"; }
        return h("div.sm-gate-images" + (images(g).some((i) => i.length > 12) ? ".is-long" : ""), { "data-guide": "gate.plot:dist" },
            h("div.sm-gate-line1", null, r.scope, r.unpick, h("span.sm-spacer"), r.acts),
            h("div.sm-gate-r.sm-gate-cap", null, r.all, h("span"), r.hint, h("b", null, "Gate"), h("b", null, "Positive")),
            r.pool,
            many8 ? h("div.sm-gate-tools", null, find,
                choice("Show images", FILTERS, () => g.only, (v) => { g.only = v; redo(); }),
                choice("Sort images", SORTS, () => g.sort, (v) => { g.sort = v; redo(); })) : null,
            r.rows, h("div.sm-gate-r.sm-gate-axis", { "aria-hidden": "true" }, h("span"), h("span"), r.ticks, h("span"), h("span")),
            g.setup.shares ? h("p.sm-gate-small", null, g.setup.shares) : null);
    }

    /** The images listed, in order. Kept while a gate moves, so a row never leaves from under the pointer. */
    function order(view) {
        const { g } = view;
        const imgs = images(g);
        const ready = Boolean(grouped(view, g.p.marker));
        const key = [g.p.marker, g.iq, g.only, g.sort, g.tick, g.sort === "pos" ? ready : ""].join("\u0001");
        if (view.order && view.order.key === key && view.order.imgs === imgs) return view.order.out;
        const m = g.p.marker;
        const s = stat(g, m);
        const q = g.iq.trim().toLowerCase();
        const keepIt = { all: () => true, check: (i) => s.check.has(i), hand: (i) => ["hand", "ai"].includes(setBy(g, m, i)),
            auto: (i) => setBy(g, m, i) === "auto", none: (i) => setBy(g, m, i) === null }[g.only];
        const out = imgs.filter((i) => (!q || i.toLowerCase().includes(q)) && keepIt(i));
        const by = (f) => { const at = new Map(out.map((i) => [i, f(i)])); out.sort((a, b) => at.get(b) - at.get(a)); };
        if (g.sort === "check") by((i) => (s.check.has(i) ? 1 : 0));
        else if (g.sort === "name" && imgs.length > 8) out.sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
        else if (g.sort === "gate") by((i) => { const v = gateOf(g, m, i); return v === null ? -Infinity : v; });
        else if (g.sort === "pos" && ready) {
            const c = count(view, m);
            by((i) => (c.per[i].positive === null ? -1 : c.per[i].positive / Math.max(1, c.per[i].cells)));
        }
        view.order = { key, imgs, out };
        return out;
    }

    /** A histogram with its gate line. `imgs()`: the images it moves, together when several; `own`: its path's key. */
    function histogram(view, imgs, own, says) {
        const { g } = view;
        const svg = (cls) => {
            const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
            s.setAttribute("viewBox", "0 0 100 40");
            s.setAttribute("preserveAspectRatio", "none");
            s.setAttribute("class", cls);
            s.setAttribute("aria-hidden", "true");
            const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
            s.append(p);
            return [s, p];
        };
        const [base, basePath] = svg("sm-gate-h");
        const [pos, posPath] = svg("sm-gate-h is-pos");
        const line = h("span.sm-gate-bar", { role: "slider", tabindex: "0" }, h("i"));
        const node = h("div.sm-gate-hist", null, base, pos, line);
        const range = () => { const G = grouped(view, g.p.marker); return G && G.range; };
        const at = (e) => {
            const box = node.getBoundingClientRect();
            const [lo, hi] = range();
            const vals = view.vals[g.p.marker];
            const v = lo + (Math.max(0, Math.min(1, (e.clientX - box.left) / box.width))) * (hi - lo);
            return Number(Math.max(vals.min, v).toPrecision(5));
        };
        node.addEventListener("pointerdown", (e) => {
            const m = g.p.marker;
            if (e.button !== 0 || locked(g, m) || !range() || g.run) return;
            const now = level(g, m, imgs());
            const onLine = line.contains(e.target);
            if (now.value !== null && !onLine) return;      // a click beside the line changes nothing
            e.preventDefault();
            const start = now.value === null ? () => undefined : ((from) => (img) => from.get(img))(new Map(targets(g, imgs()).map((i) => [i, gateOf(g, m, i)])));
            const shift = onLine ? at(e) - now.value : 0;
            move(view, node, e, now.value === null, (ev) => {
                const v = at(ev) - shift;
                setGate(view, m, imgs(), (img) => {
                    if (now.value === null) return v;
                    const was = start(img);
                    return was === null ? undefined : now.varies ? was + v - now.value : v;
                });
            });
        });
        line.addEventListener("keydown", (e) => {
            if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
            e.preventDefault();
            e.stopPropagation();
            nudge(view, g.p.marker, imgs(), e.key === "ArrowRight" ? 1 : -1, e.shiftKey);
        });
        node.fill = (value) => {
            const G = grouped(view, g.p.marker);
            node.classList.toggle("is-wait", !G);
            node.classList.toggle("is-unset", value === null && !locked(g, g.p.marker));
            node.classList.toggle("is-locked", Boolean(locked(g, g.p.marker)));
            line.hidden = pos.style.display = "";
            if (!G || !G.range) { line.hidden = true; pos.style.display = "none"; return; }
            const list = imgs();
            const d = shape(G, list, own || (picked(g) ? "picked" : "all"));
            if (basePath.getAttribute("d") !== d) { basePath.setAttribute("d", d); posPath.setAttribute("d", d); }
            line.hidden = value === null;
            pos.style.display = value === null ? "none" : "";
            if (value === null) return;
            const x = Math.max(0, Math.min(100, (100 * (value - G.range[0])) / (G.range[1] - G.range[0])));
            line.style.left = x + "%";
            pos.style.clipPath = "inset(0 0 0 " + x + "%)";
            line.setAttribute("aria-label", says());
            line.setAttribute("aria-valuemin", fmt(G.range[0]));
            line.setAttribute("aria-valuemax", fmt(G.range[1]));
            line.setAttribute("aria-valuenow", fmt(value));
        };
        return node;
    }

    /** A drag from `e` on `node`: `to(event)` sets the gates, one undo step for the whole move. A press that does
     *  not move changes nothing, unless it sets a first gate (`now`). */
    function move(view, node, e, now, to) {
        const { g } = view;
        let moved = false;
        const go = (ev) => {
            if (!moved) {
                if (!now && Math.abs(ev.clientX - e.clientX) + Math.abs(ev.clientY - e.clientY) < 2) return;
                moved = true;
                g.live = true;
                pushUndo(g);
                node.classList.add("is-dragging");
            }
            to(ev);
            schedule(view);
        };
        const up = () => {
            node.removeEventListener("pointermove", go);
            node.removeEventListener("pointerup", up);
            node.removeEventListener("pointercancel", up);
            node.classList.remove("is-dragging");
            g.live = false;
            if (moved) { counted(); commit(view); }
        };
        try { node.setPointerCapture(e.pointerId); } catch (err) { /* the pointer is gone already */ }
        node.addEventListener("pointermove", go);
        node.addEventListener("pointerup", up);
        node.addEventListener("pointercancel", up);
        if (now) go(e);
    }

    function positiveCell() {
        const share = h("b");
        const cells = h("small");
        const node = h("span.sm-gate-num", null, share, cells);
        node.fill = (c) => {
            share.textContent = c && c.positive !== null ? pct(c.positive, c.cells) : "–";
            cells.textContent = c && c.positive !== null ? n(c.positive) : "";
        };
        return node;
    }

    /** The top row: the images together, a tick under the histogram for each one's gate. */
    function pooledRow(view) {
        const { g } = view;
        const list = () => scope(g);
        const name = h("button.sm-gate-who", { type: "button", "data-tooltip": "Show in the two-marker plot", onclick: () => focusOn(view, null) }, h("b"));
        const hist = histogram(view, list, null, () => g.p.marker + " gate, " + (picked(g) ? "the selected images" : "all images") + " together");
        const rug = h("div.sm-gate-rug", { "aria-hidden": "true" });
        const value = h("b.sm-gate-mono");
        const mid = h("small");
        const pos = positiveCell();
        const node = h("div.sm-gate-r.sm-gate-pool", null, h("span"), name, h("div.sm-gate-poolh", null, hist, rug), h("span.sm-gate-num", null, value, mid), pos);
        node.fill = (rough) => {
            const m = g.p.marker;
            const now = level(g, m, list());
            const G = grouped(view, m);
            name.firstChild.textContent = picked(g) ? "Selected" : images(g).length > 1 ? "Pooled" : images(g)[0];
            name.setAttribute("aria-pressed", g.p.focus ? "false" : "true");
            node.classList.toggle("is-on", !g.p.focus);
            hist.fill(now.value);
            value.textContent = now.value === null ? "–" : fmt(now.value);
            mid.textContent = now.n > 1 && now.varies ? "median" : "";
            pos.fill(count(view, m, list(), rough));
            const many1 = list().length > 1 && G && G.range;
            rug.hidden = !many1;
            if (!many1) return;
            const { check } = stat(g, m);
            const marks = (imgs) => imgs.map((img) => gateOf(g, m, img)).filter((v) => v !== null)
                .map((v) => (Math.max(0, Math.min(1000, (1000 * (v - G.range[0])) / (G.range[1] - G.range[0])))).toFixed(1));
            const path = (xs, a, b) => (xs.length ? xs.map((x) => "M" + x + " " + a + "V" + b).join("") : "M0 0");
            rug.innerHTML = '<svg viewBox="0 0 1000 10" preserveAspectRatio="none"><path class="is-all" d="' +
                path(marks(list().filter((i) => !check.has(i))), 2, 8) + '" stroke-opacity="' + (list().length > 60 ? 0.35 : 0.9) + '"/><path class="is-check" d="' +
                path(marks(list().filter((i) => check.has(i))), 0, 10) + '"/></svg>';
        };
        return node;
    }

    const HOW = { hand: "By hand", ai: "By AI", auto: "Automatic" };

    /** An image's or a marker's name for a narrow place: what tells it from the others stays in view. */
    function called(g, name) {
        const list = (g.setup && g.setup.images) || [];
        if (!g._cuts || g._cuts.of !== list) {
            g._cuts = { of: list, at: Object.assign(UI().apart((g.setup.markers || [])), UI().apart(list.map((i) => i.name))) };
        }
        return UI().nameParts(name, g._cuts.at[name] || 0);
    }

    function imageRow(view, img) {
        const { g } = view;
        const only = [img];
        const tick = h("input", { type: "checkbox", "aria-label": "Select " + img, onchange: () => {
            const next = new Set(g.sel);
            if (tick.checked) next.add(img); else next.delete(img);
            g.sel = next;
            update(view);
        } });
        const how = h("small");
        const who = h("button.sm-gate-who", { type: "button", "data-tooltip": img + " · Show in the two-marker plot",
            onclick: () => focusOn(view, g.p.focus === img ? null : img) }, called(g, img), how);
        const hist = histogram(view, () => only, "i:" + img, () => g.p.marker + " gate in " + img);
        const input = h("input.sm-gate-input", { type: "text", inputmode: "decimal", spellcheck: "false", autocomplete: "off", placeholder: "–" });
        const now = () => gateOf(g, g.p.marker, img);
        input.addEventListener("change", () => {
            const text = String(input.value).trim().replace(",", ".");
            const v = text === "" ? null : Number(text);
            const was = now();
            if ((v !== null && !Number.isFinite(v)) || v === was || (v !== null && was !== null && text === fmt(was))) { input.value = fmt(was); return; }
            pushUndo(g);
            setGate(view, g.p.marker, only, () => v);
            counted();
            commit(view);
        });
        input.addEventListener("keydown", (e) => {
            if (e.key === "Enter") { e.preventDefault(); input.blur(); return; }
            if (e.key === "Escape") { input.value = fmt(now()); input.blur(); return; }
            if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                e.preventDefault();
                nudge(view, g.p.marker, only, e.key === "ArrowUp" ? 1 : -1, e.shiftKey);
                input.value = fmt(now());
            }
        });
        const pos = positiveCell();
        const node = h("div.sm-gate-r.sm-gate-row", null, tick, who, hist, input, pos);
        node.fill = (rough) => {
            const m = g.p.marker;
            const value = now();
            const by = setBy(g, m, img);
            const flagged = stat(g, m).check.has(img);
            const d = draft(g, m, img);
            tick.checked = g.sel.has(img);
            node.classList.toggle("is-on", g.p.focus === img);
            node.classList.toggle("is-sel", g.sel.has(img));
            who.setAttribute("aria-pressed", g.p.focus === img ? "true" : "false");
            how.textContent = flagged ? "Check" : by ? HOW[by] : "Not set";
            how.classList.toggle("is-check", flagged);
            hist.fill(value);
            if (document.activeElement !== input) input.value = value === null ? "" : fmt(value);
            input.disabled = Boolean(locked(g, m));
            input.setAttribute("aria-label", m + " gate in " + img);
            input.classList.toggle("is-changed", Boolean(d));
            input.title = d ? "Not applied yet. In the viewer: " + (stored(g, m, img) === null ? "none" : fmt(stored(g, m, img))) : "";
            const c = count(view, m, only, rough);
            pos.fill(c && c.per[img]);
        };
        return node;
    }

    function paintRows(view, rough) {
        const r = view.refs;
        const list = order(view);
        const [from, to] = r.rows.classList.contains("is-few") ? [0, list.length] : windowed(r.rows, list.length, ROW_H, 4);
        const nodes = list.slice(from, to).map((img) => {
            if (!r.rowOf.has(img)) r.rowOf.set(img, imageRow(view, img));
            const row = r.rowOf.get(img);
            row.fill(rough);
            return row;
        });
        if (!list.length) { r.rows.replaceChildren(h("p.sm-gate-none", null, "No images here.")); return; }
        fillWindow(r.rows, nodes, from, to, list.length, ROW_H);
    }

    /** The row of actions over the images: on the ones ticked, else all. */
    function actions(view) {
        const { g } = view;
        const m = g.p.marker;
        const list = scope(g);
        const s = stat(g, m);
        const flagged = list.filter((i) => s.check.has(i));
        const now = level(g, m, list);
        const held = Boolean(locked(g, m)) || Boolean(g.run);
        const by = list.some((i) => ["hand", "ai"].includes(setBy(g, m, i)));
        const one = list.length === 1;
        const make = (text, tip, off, go) => { const b = button(text, { onclick: go }); b.disabled = off; b.setAttribute("data-tooltip", tip); return b; };
        return [flagged.length ? make("Looks right", "Keep " + many(flagged.length, "gate") + " as they are and clear the mark", held, () => act(view, () => {
            const mine = Object.assign({}, g.p.checked[m]);
            flagged.forEach((i) => { mine[i] = gateOf(g, m, i); });
            g.p.checked = Object.assign({}, g.p.checked, { [m]: mine });
        })) : null,
        make("Auto gate", "Fit " + m + " in " + (one ? "this image" : "these images") + (by ? ", replacing gates set by hand" : ""), held,
            () => autoGate(view, "all", { markers: [m], images: list })),
        one ? null : make("Same gate", "Give these images one gate, their median", held || now.value === null || (!now.varies && now.n === list.length),
            () => { counted(); act(view, () => setGate(view, m, list, () => now.value)); }),
        make("Clear", "Remove the " + m + " gate in " + (one ? "this image" : "these images"), held || now.value === null,
            () => { counted(); act(view, () => setGate(view, m, list, () => null)); })].filter(Boolean);
    }

    /** Round numbers across a range. */
    function ticksOf([lo, hi]) {
        const raw = (hi - lo) / (hi >= 100 ? 3 : 5);      // long numbers need more room each
        const ten = Math.pow(10, Math.floor(Math.log10(raw)));
        const step = [1, 2, 5, 10].map((k) => k * ten).find((k) => k >= raw) || ten * 10;
        const out = [];
        for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(Number(v.toPrecision(8)));
        return out;
    }

    function paintImages(view, rough) {
        const { g } = view;
        const r = view.refs;
        const m = g.p.marker;
        const s = stat(g, m);
        const list = scope(g);
        const all = (g.setup.images || []).length;
        const now = level(g, m, list);
        r.name.textContent = m;
        r.lock.hidden = !locked(g, m);
        r.state.textContent = locked(g, m) ? "Locked in the viewer" : [s.hand && n(s.hand) + " by hand", s.ai && n(s.ai) + " by AI",
            s.auto && n(s.auto) + " automatic", s.none && n(s.none) + " not set"].filter(Boolean).join(" · ");
        const inn = images(g).length;
        r.scope.textContent = picked(g) ? many(list.length, "image") + " selected" : inn < all ? n(inn) + " of " + many(all, "image")
            : inn > 1 ? "All " + many(inn, "image") : "1 image";
        r.unpick.hidden = !picked(g);
        if (!rough && !g.live) r.acts.replaceChildren(...actions(view));
        const listed = order(view);
        r.all.checked = listed.length > 0 && listed.every((i) => g.sel.has(i));
        r.all.disabled = inn < 2;
        r.hint.textContent = locked(g, m) ? "" : now.value === null ? "Click to set a gate" : list.length < 2 ? "Drag to move the gate"
            : picked(g) ? "Drag to move the selected" : "Drag to move all images";
        r.pool.fill(rough);
        paintRows(view, rough);
        const G = grouped(view, m);
        const key = G && G.range ? G.range.join() : "";
        if (r.ticks.__key !== key) {
            r.ticks.__key = key;
            r.ticks.replaceChildren(...(key ? ticksOf(G.range).map((v) => h("span", { style: { left: (100 * (v - G.range[0])) / (G.range[1] - G.range[0]) + "%" } }, String(v))) : []));
        }
    }

    function focusOn(view, img) {
        const { g, cell, ctx } = view;
        if ((g.p.focus || null) === img) return;
        g.p.focus = img;
        save(g, cell, ctx, ["focus"]);
        update(view);
        drawPair(view);
    }

    // -- the marker against a second one -------------------------------------------------

    function pairColumn(view) {
        const { g } = view;
        const host = h("div.sm-gate-fig");
        const overlay = h("div.sm-gate-ov");
        const note = h("p.sm-muted.sm-gate-drawing", null, "Drawing…");
        const wrap = h("div.sm-gate-figwrap.is-drawing", null, host, overlay, note);
        const against = h("b");
        const value = h("span.sm-gate-mono.sm-gate-second", { "data-tooltip": "Its gate" });
        const pair = h("span.sm-gate-rel", { hidden: true });
        const focus = h("span.sm-gate-focus");
        const pick = UI().field({ label: "Second marker", text: g.p.markerB, onOpen: (anchor) => {
            if (UI().isOpen(anchor)) { UI().close(); return; }
            UI().pickList(anchor, { title: "Against", noun: "markers", items: yItems(g), value: g.p.markerB, onChange: (v) => pickY(view, v) });
        } });
        const quads = h("div.sm-gate-quads", { role: "group", "aria-label": "Cells by the two gates" });
        view.refs.two = { host, overlay, note, wrap, pair, against, value, focus, pick, quads };
        // Guided analysis points at a plot by `gate.plot:dist` or `gate.plot:2d`.
        return h("div.sm-gate-two", { "data-guide": "gate.plot:2d" },
            h("div.sm-gate-line1", null, against, h("i.sm-gate-swatch.is-y", { "aria-hidden": "true" }), pick.node, value, pair, h("span.sm-spacer"),
                iconAct("swap", "Swap the axes  S", () => swap(view)), focus),
            h("div.sm-gate-twobody", null, wrap, quads));
    }

    /** Above this share of cells positive for both markers of a pair, the biplot says so. */
    const BOTH_SHARE = 0.05;

    /** The relation chip when X and Y are a pair from the marker graph ("Exclusive"), its tooltip
     *  the graph's reason, and the both-positive share (Computed) from the quadrant counts `q`. */
    function fillPair(view, q) {
        const { g } = view;
        const ref = view.refs.two;
        if (!ref) return;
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
    const PLOT_CONFIG = { displayModeBar: false, staticPlot: true, responsive: false };

    function figureOpts(g, marker, markerB) {
        return { marker, markerB, layer: g.p.layer, log: g.p.log, images: looked(g), byImage: false };
    }

    /** The server's figure for `opts` (SCIMAP Pro's plot), one request per figure. */
    function figureFor(g, opts) {
        const key = ["gate", nbId(), JSON.stringify(opts), g.stamp].join("|");
        if (!shared.figures.has(key)) {
            if (shared.figures.size > 40) shared.figures.delete(shared.figures.keys().next().value);
            shared.figures.set(key, json("/gate/draw", { method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ view: "two", opts, cell: cellOf(g.stamp) }) }).then((answer) => answer.figure)
                .catch((err) => { shared.figures.delete(key); throw err; }));
        }
        return shared.figures.get(key);
    }

    async function drawPair(view) {
        const { g } = view;
        const ref = view.refs.two;
        if (!ref) return;
        const seq = (ref.seq || 0) + 1;
        ref.seq = seq;
        const live = () => ref.seq === seq && ref.wrap.isConnected;
        ref.wrap.classList.add("is-drawing");
        const [a, b] = [g.p.marker, g.p.markerB];
        try {
            const [entry, ident, xv, yv, Plotly] = await Promise.all([figureFor(g, figureOpts(g, a, b)), identity(g.stamp),
                values(a, g.p.layer, g.p.log, g.stamp), values(b, g.p.layer, g.p.log, g.stamp), window.ScimapFigures.plotly()]);
            if (!live()) return;
            if (entry.error) { ref.note.textContent = entry.error; if (!ref.note.isConnected) ref.wrap.append(ref.note); return; }
            // The histograms' own ranges: a value sits at one place on both.
            const own = { g, ident, vals: { [a]: xv, [b]: yv } };
            const fig = squared(entry.figure, geometry(ref) || { width: 300, height: 290, margin: MARGIN }, fitRange(own, a), fitRange(own, b));
            if (!ref.div) {
                const div = h("div.sm-plotly");
                ref.host.append(div);
                await Plotly.newPlot(div, fig.data, fig.layout, PLOT_CONFIG);
                ref.div = div;
                div.on("plotly_afterplot", () => { if (view.refs.two === ref) schedule(view); });
                if (typeof ResizeObserver === "function") {
                    let last = ref.wrap.clientWidth;
                    new ResizeObserver(() => requestAnimationFrame(() => {
                        if (Math.abs(ref.wrap.clientWidth - last) >= 2) { last = ref.wrap.clientWidth; fit(ref); }
                        schedule(view);
                    })).observe(ref.wrap);
                }
                buildOverlay(view);
            } else {
                await Plotly.react(ref.div, fig.data, fig.layout, PLOT_CONFIG);
            }
            if (!live()) return;
            ref.drawn = [a, b];
            ref.note.remove();
            ref.wrap.classList.remove("is-drawing");
            update(view);
            prefetch(view);
        } catch (err) {
            if (!live()) return;
            ref.note.textContent = err.message;
            if (!ref.note.isConnected) ref.wrap.append(ref.note);
        }
    }

    /** The markers one step away, fetched while the user looks at this one. */
    function prefetch(view) {
        const { g } = view;
        const later = window.requestIdleCallback || ((fn) => setTimeout(fn, 200));
        if (!view.ident || layoutOf(view).total > 5e6) return;
        later(() => [1, -1].forEach((step) => {
            const x = neighbour(g, g.p.marker, step);
            if (x === g.p.marker) return;
            const y = followB(g.setup, Object.assign({}, g.p, { marker: x, markerB: x === g.p.markerB ? g.p.marker : g.p.markerB }));
            values(x, g.p.layer, g.p.log, g.stamp).catch(() => {});
            if (y) figureFor(g, figureOpts(g, x, y)).catch(() => {});
        }));
    }

    const MARGIN = { l: 26, r: 2, t: 4, b: 28, pad: 0 };
    const SIDE_MAX = 330;

    /** A square plot area as wide as the column gives, up to `SIDE_MAX`. */
    function geometry(ref) {
        const width = ref && ref.wrap ? ref.wrap.clientWidth : 0;
        if (width < 140) return null;
        const side = Math.min(width - MARGIN.l - MARGIN.r, SIDE_MAX);
        return { width: side + MARGIN.l + MARGIN.r, height: side + MARGIN.t + MARGIN.b, margin: MARGIN };
    }

    /** The server's figure at `geo` and on these ranges, its axes on fixed
     *  margins, without a colour bar. */
    // Few cells to many, in the step's own blues.
    const DENSITY = [[0, "#d5dee9"], [0.25, "#9dbdd2"], [0.5, "#5b9abb"], [0.75, "#2f6f95"], [1, "#1f4e79"]];

    function squared(figure, geo, xRange, yRange) {
        const layout = { ...(figure.layout || {}) };
        // A framed plot with only the two names on it: the gates' values are in the rows, and numbers beside the
        // plot crowded the names.
        const named = (t) => (t.length > 36 ? t.slice(0, 20) + "…" + t.slice(-14) : t);
        const axis = (a, range) => ({ ...(a || {}), automargin: false, showticklabels: false, ticks: "", showgrid: false, zeroline: false,
            showline: true, mirror: true, linecolor: "#dfe3ea", linewidth: 1,
            title: { ...((a && typeof a.title === "object") ? a.title : {}), standoff: 6,
                text: named(String((a && typeof a.title === "object" ? a.title.text : a && a.title) || "")), font: { size: 12, color: "#526075" } },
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
            if (t.colorscale) out.colorscale = DENSITY;
            if (t.marker && t.marker.colorscale) out.marker = { ...t.marker, showscale: false };
            return out;
        });
        return { ...figure, data, layout };
    }

    /** Hold the plot at its geometry after the column changed width. */
    function fit(ref) {
        const div = ref.div;
        const geo = geometry(ref);
        const full = div && div._fullLayout;
        if (!geo || !full || !window.Plotly || !div.isConnected || Math.abs(full.width - geo.width) < 2) return;
        Promise.resolve(window.Plotly.relayout(div, { width: geo.width, height: geo.height, margin: geo.margin })).catch(() => {});
    }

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

    function buildOverlay(view) {
        const { g } = view;
        const ref = view.refs.two;
        const line = (axis, name) => h("div.sm-gate-line.is-" + axis, { role: "slider", tabindex: "0", "aria-label": name },
            h("span.sm-gate-handle", null, icon(axis === "x" ? "chevL" : "up", "xs"), icon(axis === "x" ? "chevR" : "down", "xs")));
        ref.create = h("div.sm-gate-create", { title: "Click to set a gate" });
        ref.lineX = line("x", "Gate");
        ref.lineY = line("y", "Second gate");
        ref.overlay.replaceChildren(ref.create, ref.lineX, ref.lineY);
        const value = (axis, e) => {
            const f = frame(ref);
            const wrap = ref.wrap.getBoundingClientRect();
            const m = axis === "x" ? g.p.marker : g.p.markerB;
            const range = grouped(view, m) && grouped(view, m).range;
            const v = axis === "x" ? f.vx(e.clientX - wrap.left) : f.vy(e.clientY - wrap.top);
            const lo = view.vals[m] ? view.vals[m].min : -Infinity;
            return Number(Math.max(lo, range ? Math.max(range[0], Math.min(range[1], v)) : v).toPrecision(5));
        };
        /** Dragging a line moves its marker's gate in the image shown, or in every image by the same step. */
        const drag = (node, axis) => {
            node.addEventListener("pointerdown", (e) => {
                const m = axis === "x" ? g.p.marker : g.p.markerB;
                if (e.button !== 0 || locked(g, m) || g.run || !frame(ref)) return;
                e.preventDefault();
                e.stopPropagation();
                const list = looked(g);
                const now = level(g, m, list);
                const from = new Map(targets(g, list).map((i) => [i, gateOf(g, m, i)]));
                move(view, node, e, false, (ev) => {
                    const v = value(axis, ev);
                    setGate(view, m, list, (img) => (from.get(img) === null ? undefined : now.varies ? from.get(img) + v - now.value : v));
                });
            });
            node.addEventListener("keydown", (e) => {
                const dir = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key];
                if (!dir) return;
                e.preventDefault();
                e.stopPropagation();
                nudge(view, axis === "x" ? g.p.marker : g.p.markerB, looked(g), dir, e.shiftKey);
            });
        };
        drag(ref.lineX, "x");
        drag(ref.lineY, "y");
        ref.create.addEventListener("pointerdown", (e) => {
            if (e.button !== 0 || !frame(ref) || g.run) return;
            const list = looked(g);
            const open = [["x", g.p.marker], ["y", g.p.markerB]].filter(([, m]) => !locked(g, m) && level(g, m, list).value === null);
            if (!open.length) return;
            e.preventDefault();
            move(view, ref.create, e, true, (ev) => open.forEach(([axis, m]) => { const v = value(axis, ev); setGate(view, m, list, () => v); }));
        });
    }

    function paintPair(view, rough) {
        const { g } = view;
        const ref = view.refs.two;
        if (!ref) return;
        const [a, b] = [g.p.marker, g.p.markerB];
        const list = looked(g);
        const la = level(g, a, list);
        const lb = level(g, b, list);
        ref.against.replaceChildren(called(g, a), h("span", null, "\u00a0against"));
        ref.against.title = a;
        ref.pick.set(b);
        ref.value.textContent = lb.value === null ? "" : fmt(lb.value);
        const every = list.length === images(g).length && list.length > 1;
        ref.focus.replaceChildren(every ? (images(g).length < (g.setup.images || []).length ? list.length + " images" : "All images") : called(g, list[0]));
        ref.focus.title = every ? "" : list[0];
        // Counting every pair of cells again on each frame is too slow on a very large table: on letting go.
        if (!(rough && view.quads)) view.quads = quadrants(view, a, b, list);
        paintQuads(view, view.quads);
        fillPair(view, view.quads);
        const f = ref.lineX && ref.drawn && ref.drawn[0] === a && ref.drawn[1] === b ? frame(ref) : null;
        if (!f) return;
        const area = { left: f.left + "px", top: f.top + "px", width: f.width + "px", height: f.height + "px" };
        Object.assign(ref.create.style, area);
        ref.create.hidden = !((la.value === null && !locked(g, a)) || (lb.value === null && !locked(g, b)));
        ref.lineX.hidden = la.value === null;
        ref.lineY.hidden = lb.value === null;
        const within = (p, from, size) => Math.max(from, Math.min(from + size, p)) + "px";
        if (la.value !== null) Object.assign(ref.lineX.style, { left: within(f.px(la.value), f.left, f.width), top: area.top, height: area.height });
        if (lb.value !== null) Object.assign(ref.lineY.style, { top: within(f.py(lb.value), f.top, f.height), left: area.left, width: area.width });
        [[ref.lineX, a, la], [ref.lineY, b, lb]].forEach(([node, m, l]) => {
            node.classList.toggle("is-locked", Boolean(locked(g, m)));
            node.setAttribute("aria-label", m + " gate");
            node.setAttribute("aria-valuenow", fmt(l.value));
        });
    }

    /** The four groups two gates make, as shares; one can be picked for Gate on the image to open. */
    function paintQuads(view, q) {
        const { g, cell, ctx } = view;
        const { quads } = view.refs.two;
        const [a, b] = [g.p.marker, g.p.markerB];
        const pair = (x, y) => [[a, x], [b, y]].map(([m, sign]) => h("span", null, called(g, m), h("i", null, sign)));
        const box = (key, x, y) => h("button.sm-gate-quad" + (g.p.quadrant === key ? ".is-on" : ""), { type: "button",
            "aria-pressed": g.p.quadrant === key ? "true" : "false", disabled: q ? null : true,
            "data-tooltip": q ? n(q[key]) + " cells. Click to open them with Gate on the image" : null,
            onclick: () => { g.p.quadrant = g.p.quadrant === key ? null : key; save(g, cell, ctx, ["quadrant"]); paintQuads(view, view.quads); } },
        h("span.sm-gate-signs", { title: a + x + " " + b + y }, ...pair(x, y)), h("b", null, q ? pct(q[key], q.cells) : "–"));
        quads.replaceChildren(box("np", "−", "+"), box("pp", "+", "+"), box("nn", "−", "−"), box("pn", "+", "−"));
    }

    /** One step of a gate: a hundredth of the marker's range (a thousandth with Shift), on every image of `imgs` with one. */
    function nudge(view, marker, imgs, dir, fine) {
        const { g } = view;
        const G = grouped(view, marker);
        if (!G || !G.range || locked(g, marker) || g.run || level(g, marker, imgs).value === null) return;
        const by = dir * (G.range[1] - G.range[0]) * (fine ? 0.001 : 0.01);
        pushUndo(g);
        setGate(view, marker, imgs, (img) => { const v = gateOf(g, marker, img); return v === null ? undefined : Number((v + by).toPrecision(6)); });
        counted();
        commit(view);
    }

    // -- keyboard --------------------------------------------------------------------

    function keys(view) {
        const { node } = view;
        if (node.__smKeys) { node.__smKeys.view = view; return; }
        const hold = { view };
        node.__smKeys = hold;
        node.addEventListener("keydown", (e) => {
            const v = hold.view;
            if (e.target.closest("input:not([type=checkbox]), textarea, [contenteditable]")) return;
            const { g } = v;
            const mod = e.metaKey || e.ctrlKey;
            if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); undoRedo(v, e.shiftKey ? "redo" : "undo"); return; }
            if (mod || e.altKey) return;
            if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                e.preventDefault();
                pickX(v, neighbour(g, g.p.marker, e.key === "ArrowUp" ? -1 : 1));
                focusStep(v);
            } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
                e.preventDefault();
                nudge(v, g.p.marker, scope(g), e.key === "ArrowRight" ? 1 : -1, e.shiftKey);
            } else if (e.key === "s" || e.key === "S") {
                e.preventDefault();
                swap(v);
                focusStep(v);
            }
        });
        // A press on the step's own surface gives it the keys.
        node.addEventListener("pointerdown", (e) => {
            if (!e.target.closest("input, textarea, button, [role=slider]")) node.focus({ preventScroll: true });
        });
    }

    function focusStep(view) {
        requestAnimationFrame(() => { if (view.node.isConnected) view.node.focus({ preventScroll: true }); });
    }

    // -- one pass over everything that follows the gates --------------------------------

    function schedule(view) {
        if (view.pending) return;
        view.pending = requestAnimationFrame(() => { view.pending = null; update(view); });
    }

    function update(view) {
        const { g } = view;
        if (!view.refs.head || !g.setup) return;
        const keyed = view.node.contains(document.activeElement);
        const ready = view.ident && view.vals[g.p.marker];
        const rough = Boolean(g.live && ready && layoutOf(view).total > LIVE_CELLS);
        // The plots' range follows the gates, but never under a line being dragged.
        if (ready && !g.live) [g.p.marker, g.p.markerB].filter((m) => m && view.vals[m]).forEach((m) => fitRange(view, m));
        const t = paintHead(view);
        paintMarkers(view);
        paintImages(view, rough);
        paintPair(view, rough);
        paintFoot(view, t);
        fillFoot(view);
        if (!g.live) repill(view);
        // A button that did its work and went away (Undo, Deselect, Clear) leaves the keys with the step.
        const on = document.activeElement;
        if (keyed && (!view.node.contains(on) || !on.getClientRects().length)) view.node.focus({ preventScroll: true });
    }

    // -- the footer ------------------------------------------------------------------------

    /** The step's footer (`stepBar`): undo and redo, what changed, and Apply. */
    function footer(view) {
        const { cell, ctx } = view;
        const C = window.ScimapCells;
        const r = view.refs;
        r.undo = button("Undo", { kind: "quiet", title: "⌘Z", onclick: () => undoRedo(view, "undo") });
        r.redo = button("Redo", { kind: "quiet", title: "⇧⌘Z", onclick: () => undoRedo(view, "redo") });
        r.save = C.runButton("Apply gates", () => done(view), { icon: "check" });
        const bar = C.stepBar(cell, ctx, { quiet: [r.undo, r.redo], primary: r.save });
        r.hintFoot = bar.querySelector(".sm-hint");
        return bar;
    }

    function paintFoot(view, t) {
        const { g, cell, ctx } = view;
        const r = view.refs;
        const k = draftCount(g);
        const again = !k && refreshable(view);
        const back = ctx.local(cell.id).back || null;
        const busy = Boolean(g.run) || cell.state === "running" || cell.state === "queued";
        const set = t.all - t.none;
        label(r.save, back ? (k ? "Apply and update Cell types" : "Back to Cell types") : k ? "Apply gates" : again ? "Count again" : set ? "Applied" : "Apply gates");
        // On the way back to Cell types there is always a way on: with nothing to apply it just goes back.
        r.save.disabled = busy || (k ? !g.setup.savable : !again && !back);
        // Dark once every marker that can have a gate has one; until then Auto gate is.
        r.save.classList.toggle("sm-btn-primary", !t.fill || Boolean(back));
        r.save.setAttribute("data-tooltip", !g.setup.savable ? "Explore only: these values can't be applied"
            : k ? "Send the changed gates to the viewer and the next steps" : again ? "Count the applied gates on the data as it is now" : "Every change is applied");
        r.saveTop.hidden = r.save.disabled || Boolean(t.fill) || !(k || back);
        label(r.saveTop, r.save.textContent.trim());
        r.hintFoot.textContent = k ? many(k, "gate") + " changed" + (t.fill ? ". Cell types will auto gate what is not set." : "")
            : again ? "The data changed since these gates were applied" : set ? "Shared with the viewer and Cell types" : "No gates yet";
        r.undo.disabled = !g.undo.length || Boolean(g.run);
        r.redo.disabled = !g.redo.length || Boolean(g.run);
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
        // The viewer keeps one gate per marker for the images on one of its images: different gates for them
        // are said here, not sent to be refused (2026-12-11).
        const split = splitGates(g, wanted);
        if (split.length) {
            ctx.toast(split[0].marker + ": " + names(split[0].images, 4) + " are one image in the viewer, which " +
                "keeps one gate for them. Move the gate on one of them and the others follow.");
            return null;
        }
        // The viewer's revisions this step last read: a gate changed there
        // since is refused as a conflict, never written over.
        ctx.setParams(cell.id, { drafts: g.p.drafts, only: only || null, refresh: false, layer: g.p.layer, log: g.p.log,
            marker: g.p.marker, markerB: g.p.markerB, revisions: g.setup.revision || {} }, true);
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
        const listed = (g.setup && g.setup.images) || [];
        const projectOf = (img) => { const it = listed.find((i) => i.name === img); return it ? it.project : img; };
        // The image in the two-marker plot, else the first with a picture: another only offers to link one.
        const first = firstOf(listed.filter((i) => shown.includes(i.name)))[0];
        const target = shown.includes(g.p.focus) && listed.some((i) => i.name === g.p.focus && i.picture) ? g.p.focus : first;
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
        while (g.live) await new Promise((r) => setTimeout(r, 200));     // never under a line being dragged
        g.gatesStamp = String(Date.now());
        g.setupKey = null;
        const node = document.querySelector('.sm-gate[data-gate="' + cell.id + '"]');
        if (!node) return;
        const view = { node, g, cell, ctx, vals: {}, refs: {} };
        if (g.view && g.view.node === node) view.refs = g.view.refs;      // the lists keep their place
        try {
            await load(view);
        } catch (err) {
            return;
        }
        const after = g.setup.stored || {};
        const moved = [...new Set([...Object.keys(before), ...Object.keys(after)])]
            .filter((m) => JSON.stringify(before[m] || {}) !== JSON.stringify(after[m] || {}));
        if (!own && moved.length) {
            g.said = { text: names(moved, 3) + " changed in the viewer." };
            update(view);
        }
    }

    /** A finished run's applied changes leave this page's own copy of the drafts too. The server drops them
     *  from the step's params (`_drop_saved_drafts`), but the page keeps the copy it made when the step was
     *  first read, so a step folded by Apply kept saying "1 not applied yet" until it was opened (2026-12-22).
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
            const per = {};
            Object.entries(g.p.drafts[m]).forEach(([img, d]) => {
                const was = sent[m] && sent[m][img];
                if (was && !(kept[m] && kept[m][img]) && Boolean(was.clear) === Boolean(d.clear) &&
                    (d.clear || Number(was.value) === Number(d.value))) dropped = true;
                else per[img] = d;
            });
            keep(g, m, per);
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
    // drafts, the counts and Auto gate (tests/test_gate_page_rules.py).
    return { body, reload, pill, conflicts, draftCount, rules: { dropSaved, count, refusalLines, gmmFill, gmmTodo, gmmTable, targets,
        splitGates, noteViewerMoves, settleConflicts, syncRun, outliers, stat, totals, setBy, setGate, quadrants, undoRedo, pushUndo },
        pairs: { squared, partnersIn, openingB, followB, yItems: (setup, p) => yItems({ setup, p }), pairOf: (setup, a, b) => pairOf({ setup }, a, b) } };
})();
