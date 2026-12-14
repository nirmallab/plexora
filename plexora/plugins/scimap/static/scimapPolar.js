// Cell polarization on the tissue map: what the arrows are, read from `polar.bin` (server/polar.py).
//
// Each cell that carries a vector comes as four bytes: its angle over the full turn in the image frame (x right,
// y down, so a (0, +1) vector points down the screen), its length (the vector with the image's median removed)
// over `length_max`, its strength over `strength_max`, and the cosine toward its neighbors carrying the pair's other feature over -1..1,
// 255 where the cell was not scored. Rows come in Morton order, so the cells of one part of the tissue sit
// together.
//
// Arrows are drawn as SCIMAP Pro's `pl.spatialPolarization(kind="vectors")` draws them: from the cell, a typical
// arrow (the 90th percentile of the lengths) spanning 0.9 of the spacing between arrows, coloured red toward the
// nearest target and blue away (RdBu_r), grey without one. Zoomed out, where one arrow per cell cannot be told
// apart, the mean vector of the cells in each square is drawn instead, on the same length scale (so averaging,
// which shortens a mean, is never scaled back up into a field), squares under three cells left out, as its
// `binField`.
//
// Nothing here touches the page: the embed (scimapEmbed.js) and the GPU program (scimapScatterGL.js) use it, and
// tests run it in Node.
(function (root) {
    "use strict";

    const ANGLE = 0, LENGTH = 1, STRENGTH = 2, TOWARD = 3;
    const NO_TARGET = 255;
    //: A typical arrow spans this share of the spacing between arrows (pl._vectors.REACH).
    const REACH = 0.9;
    //: Squares across the longer side of the cells' extent at the fitted zoom (pl.spatialPolarization.BINS_ALONG).
    const BINS_ALONG = 28;
    //: A square with fewer cells is not drawn (pl._vectors.binField's minCells).
    const MIN_CELLS = 3;
    //: One arrow per cell while the cells with a vector are at least this far apart on screen (CSS px) and at
    //: most CELLS_MOST of them are in view; the field below. Hysteresis keeps a zoom at the edge from flickering.
    const SPACING_PX = 14;
    const HYSTERESIS = 2;
    const CELLS_MOST = 30000;
    //: Grey for a cell with no target within reach (pl._theme.MISSING_COLOR).
    const NO_TARGET_RGB = [0xd9, 0xd9, 0xd9];

    // RdBu reversed (ColorBrewer, 11 classes): blue away, white across, red toward.
    const RDBU_R = ["#053061", "#2166ac", "#4393c3", "#92c5de", "#d1e5f0", "#f7f7f7", "#fddbc7", "#f4a582",
                    "#d6604d", "#b2182b", "#67001f"];
    // Viridis: strength, light where strong.
    const VIRIDIS = ["#440154", "#482878", "#3e4989", "#31688e", "#26828e", "#1f9e89", "#35b779", "#6ece58",
                     "#b5de2b", "#fde725"];

    // The Contacts layer: the marker on a stretch of outline that touches a target against the rest of the
    // cell's outline (log2). Blue dimmer, grey even, red brighter; a grey centre, so an even border still shows
    // over the image. Light grey (NO_TARGET_RGB): not measured on that side.
    const CONTACT = ["#2166ac", "#4f84b8", "#8a9bb0", "#8f8f8f", "#bd8d7d", "#d6604d", "#b2182b"];

    function rgb(hex) {
        const v = parseInt(hex.slice(1), 16);
        return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
    }

    /** 256 RGBA entries along `stops` (hex), for a texture or a lookup. */
    function ramp(stops) {
        const c = stops.map(rgb);
        const out = new Uint8Array(256 * 4);
        for (let i = 0; i < 256; i += 1) {
            const t = (i / 255) * (c.length - 1);
            const k = Math.min(c.length - 2, Math.floor(t));
            const f = t - k;
            for (let j = 0; j < 3; j += 1) out[i * 4 + j] = Math.round(c[k][j] + (c[k + 1][j] - c[k][j]) * f);
            out[i * 4 + 3] = 255;
        }
        return out;
    }

    const LUTS = {};
    /** The colour lookup of `color` ("toward", "strength" or "contact"). */
    function lut(color) {
        if (!LUTS[color]) LUTS[color] = ramp(color === "toward" ? RDBU_R : color === "contact" ? CONTACT : VIRIDIS);
        return LUTS[color];
    }

    /** CSS gradient of a colour lookup, for the key and the legend. */
    function gradient(color) {
        const stops = color === "toward" ? RDBU_R : color === "contact" ? CONTACT : VIRIDIS;
        return "linear-gradient(90deg, " + stops.join(", ") + ")";
    }

    /** One cell's numbers from its four bytes: `{u, v}` in vector units, its strength, and the cosine toward
     *  its nearest target (null without one). */
    function decode(pol, k, meta) {
        const a = (pol[k * 4 + ANGLE] / 256) * 2 * Math.PI;
        const len = (pol[k * 4 + LENGTH] / 255) * (meta.length_max || 1);
        const t = pol[k * 4 + TOWARD];
        return { u: len * Math.cos(a), v: len * Math.sin(a), length: len,
                 strength: (pol[k * 4 + STRENGTH] / 255) * (meta.strength_max || 1),
                 toward: t === NO_TARGET ? null : (t / 254) * 2 - 1 };
    }

    /** Four bytes for a vector `(u, v)` in vector units, as the server packs them. */
    function encode(u, v, strength, toward, meta, out, k) {
        const a = Math.atan2(v, u);
        const turn = a < 0 ? a + 2 * Math.PI : a;
        out[k * 4 + ANGLE] = Math.round((turn / (2 * Math.PI)) * 256) & 255;
        out[k * 4 + LENGTH] = Math.max(0, Math.min(255, Math.round((Math.hypot(u, v) / (meta.length_max || 1)) * 255)));
        out[k * 4 + STRENGTH] = Math.max(0, Math.min(255, Math.round((strength / (meta.strength_max || 1)) * 255)));
        out[k * 4 + TOWARD] = toward === null || toward !== toward ? NO_TARGET
            : Math.max(0, Math.min(254, Math.round(((toward + 1) / 2) * 254)));
    }

    /** The sources' positions (interleaved x, y) from every cell's `xy` and the rows, and their extent and mean
     *  spacing in data units. */
    function place(xy, rows) {
        const m = rows.length;
        const at = new Float32Array(m * 2);
        let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
        for (let k = 0; k < m; k += 1) {
            const r = rows[k] * 2;
            const x = xy[r], y = xy[r + 1];
            at[k * 2] = x;
            at[k * 2 + 1] = y;
            if (x === x && y === y) {
                if (x < x0) x0 = x;
                if (x > x1) x1 = x;
                if (y < y0) y0 = y;
                if (y > y1) y1 = y;
            }
        }
        if (!(x1 >= x0)) { x0 = 0; x1 = 1; y0 = 0; y1 = 1; }
        const area = Math.max((x1 - x0) * (y1 - y0), 1e-9);
        return { at, extent: [x0, x1, y0, y1], spacing: Math.sqrt(area / Math.max(1, m)), m };
    }

    /** Square side at a zoom: BINS_ALONG across the longer side at the fitted zoom, halved each octave in. */
    function binSize(extent, zoom) {
        const along = Math.max(extent[1] - extent[0], extent[3] - extent[2], 1e-9) / BINS_ALONG;
        const octave = Math.max(0, Math.floor(Math.log2(Math.max(1, zoom || 1))));
        return { size: along / Math.pow(2, octave), octave };
    }

    /**
     * The mean-direction field: squares of side `size` anchored at the sources' lowest x and y, as SCIMAP Pro's
     * `binField`. Each square drawn at the mean position of its cells, its vector the mean of theirs (median
     * removed), its strength their mean, its toward the mean cosine of the cells with a target (none: 255).
     * `{at, pol, cells}`, squares under MIN_CELLS left out. O(m).
     */
    //: cos and sin of each angle byte.
    const COS = new Float64Array(256), SIN = new Float64Array(256);
    for (let i = 0; i < 256; i += 1) { COS[i] = Math.cos((i / 256) * 2 * Math.PI); SIN[i] = Math.sin((i / 256) * 2 * Math.PI); }
    //: Up to this many squares a dense table holds them; past it (deep zooms of a large slide) a map.
    const DENSE_MOST = 1 << 22;

    function bin(placed, pol, meta, size) {
        const { at, extent, m } = placed;
        const nx = Math.max(1, Math.floor((extent[1] - extent[0]) / size) + 1);
        const ny = Math.max(1, Math.floor((extent[3] - extent[2]) / size) + 1);
        const key = new Int32Array(m);
        const dense = nx * ny <= DENSE_MOST ? new Int32Array(nx * ny).fill(-1) : null;
        const index = dense ? null : new Map();
        let count = 0;
        const x0 = extent[0], y0 = extent[2];
        for (let k = 0; k < m; k += 1) {
            const x = at[k * 2], y = at[k * 2 + 1];
            if (x !== x || y !== y) { key[k] = -1; continue; }
            const ix = Math.min(nx - 1, Math.floor((x - x0) / size));
            const iy = Math.min(ny - 1, Math.floor((y - y0) / size));
            const id = iy * nx + ix;
            let slot = dense ? dense[id] : index.get(id);
            if (slot === undefined || slot < 0) {
                slot = count;
                if (dense) dense[id] = slot; else index.set(id, slot);
                count += 1;
            }
            key[k] = slot;
        }
        const sx = new Float64Array(count), sy = new Float64Array(count), su = new Float64Array(count);
        const sv = new Float64Array(count), ss = new Float64Array(count), st = new Float64Array(count);
        const n = new Uint32Array(count), nt = new Uint32Array(count);
        const lenUnit = (meta.length_max || 1) / 255;
        const sUnit = (meta.strength_max || 1) / 255;
        for (let k = 0; k < m; k += 1) {
            const s = key[k];
            if (s < 0) continue;
            const q = k * 4;
            const a = pol[q + ANGLE];
            const len = pol[q + LENGTH] * lenUnit;
            sx[s] += at[k * 2];
            sy[s] += at[k * 2 + 1];
            su[s] += len * COS[a];
            sv[s] += len * SIN[a];
            ss[s] += pol[q + STRENGTH] * sUnit;
            const t = pol[q + TOWARD];
            if (t !== NO_TARGET) { st[s] += (t / 254) * 2 - 1; nt[s] += 1; }
            n[s] += 1;
        }
        let kept = 0;
        for (let s = 0; s < count; s += 1) if (n[s] >= MIN_CELLS) kept += 1;
        const outAt = new Float32Array(kept * 2);
        const outPol = new Uint8Array(kept * 4);
        const cells = new Uint32Array(kept);
        for (let s = 0, o = 0; s < count; s += 1) {
            if (n[s] < MIN_CELLS) continue;
            outAt[o * 2] = sx[s] / n[s];
            outAt[o * 2 + 1] = sy[s] / n[s];
            encode(su[s] / n[s], sv[s] / n[s], ss[s] / n[s], nt[s] ? st[s] / nt[s] : null, meta, outPol, o);
            cells[o] = n[s];
            o += 1;
        }
        return { at: outAt, pol: outPol, cells, size };
    }

    /**
     * Which to draw at a camera: "cells" (one arrow per cell) or "field". `px`: data units per CSS pixel; `view`:
     * the share of the sources' extent in view (0..1); `was`: what is drawn now, for the hysteresis.
     */
    function level(placed, px, view, was) {
        const spacing = placed.spacing / Math.max(px, 1e-12);
        const inView = placed.m * Math.max(0, Math.min(1, view));
        const edge = was === "cells" ? SPACING_PX - HYSTERESIS : SPACING_PX + HYSTERESIS;
        return spacing >= edge && inView <= CELLS_MOST ? "cells" : "field";
    }

    /** Data units a vector of length 1 spans: a typical arrow spans REACH of `step` (data units). */
    function lengthScale(meta, step) {
        return (REACH * step) / Math.max(meta.typical || 1, 1e-12);
    }

    //: From this many sources a level is binned on a Worker (scimapPolarWorker.js), off the frame: binning is
    //: O(m), about 4 ms at this size, 33 ms at two million (5M cells, 40% with a vector).
    const WORKER_FROM = 100000;
    //: Levels kept per binner; past it the one binned longest ago goes.
    const LEVELS_KEPT = 8;

    // This file's own URL, taken while it runs, for the Worker beside it (as videoEncoders.js does).
    const SCRIPT = (function () {
        if (typeof document === "undefined") return "";
        const current = document.currentScript && document.currentScript.src;
        if (current) return current;
        const found = Array.prototype.find.call(document.querySelectorAll("script[src]"),
                                                (s) => /\/scimapPolar\.js/.test(s.src));
        return found ? found.src : "";
    })();

    /** The Worker's URL: scimapPolarWorker.js beside this file, with this file's query (the cache-busting version). */
    function workerUrl() {
        return SCRIPT ? SCRIPT.replace(/scimapPolar\.js/, "scimapPolarWorker.js") : "";
    }

    /**
     * The mean-direction field of every level, binned once and kept. `get(octave, size)` answers a level at once
     * when it is binned; else it asks for it and answers undefined, and `onReady(octave)` runs when it comes, so
     * a draw never waits on a bin. Under WORKER_FROM sources, or without a Worker, a level is binned in place (a
     * few ms) and answered at once. `nearest(octave)` is the closest level binned, to stand in while one is
     * binned. After a level the draw asked for comes, the levels either side are binned too, so a zoom of one
     * octave finds its level ready. `opts.worker`: false bins in place whatever the size (tests); a function
     * makes the Worker (tests).
     */
    function binner(placed, pol, meta, onReady, opts) {
        const o = opts || {};
        const fields = new Map();
        const asked = new Set();
        let wanted = null;
        let worker = null;
        let closed = false;
        const make = typeof o.worker === "function" ? o.worker
            : () => (typeof Worker === "function" && workerUrl() ? new Worker(workerUrl()) : null);
        if (o.worker !== false && placed.m >= WORKER_FROM) {
            try { worker = make(); } catch (err) { worker = null; }
        }

        function keep(octave, field) {
            fields.set(octave, field);
            while (fields.size > LEVELS_KEPT) {
                const old = Array.from(fields.keys()).find((k) => k !== wanted);
                if (old === undefined) break;
                fields.delete(old);
            }
        }

        function ask(octave) {
            if (octave < 0 || fields.has(octave) || asked.has(octave)) return;
            asked.add(octave);
            worker.postMessage({ type: "bin", octave, size: binSize(placed.extent, Math.pow(2, octave)).size });
        }

        // The Worker failed (no script, an error inside): bin in place from here on.
        function fallBack() {
            if (worker) worker.terminate();
            worker = null;
            const missed = Array.from(asked);
            asked.clear();
            missed.forEach((octave) => { if (!closed && onReady) onReady(octave); });
        }

        if (worker) {
            worker.onmessage = (ev) => {
                const d = ev.data || {};
                if (closed) return;
                if (d.error) { fallBack(); return; }
                asked.delete(d.octave);
                keep(d.octave, { at: d.at, pol: d.pol, cells: d.cells, size: d.size });
                if (d.octave === wanted) { ask(wanted + 1); ask(wanted - 1); }
                if (onReady) onReady(d.octave);
            };
            worker.onerror = (ev) => { if (ev && ev.preventDefault) ev.preventDefault(); if (!closed) fallBack(); };
            // A copy: the page keeps the positions and bytes for the arrows of each cell and the hover.
            worker.postMessage({ type: "load", at: placed.at, extent: placed.extent, m: placed.m, pol, meta });
            // The fitted view's level, the one a whole slide opens at.
            wanted = 0;
            ask(0);
        }

        return {
            get worker() { return worker; },
            get(octave, size) {
                wanted = octave;
                const hit = fields.get(octave);
                if (hit) return hit;
                if (!worker) {
                    const field = bin(placed, pol, meta, size);
                    keep(octave, field);
                    return field;
                }
                ask(octave);
                return undefined;
            },
            nearest(octave) {
                let best, gap = Infinity;
                fields.forEach((field, k) => {
                    const g = Math.abs(k - octave);
                    if (g < gap) { gap = g; best = field; }
                });
                return best;
            },
            pending() { return asked.size; },
            destroy() {
                closed = true;
                if (worker) worker.terminate();
                worker = null;
                fields.clear();
                asked.clear();
            },
        };
    }

    /** Inside the Worker: keep what `load` sends and answer each `bin` with the level, its buffers handed over. */
    function serve(scope) {
        let held = null;
        scope.onmessage = (ev) => {
            const d = ev.data || {};
            if (d.type === "load") {
                held = { placed: { at: d.at, extent: d.extent, m: d.m }, pol: d.pol, meta: d.meta };
                return;
            }
            if (d.type !== "bin") return;
            try {
                const f = bin(held.placed, held.pol, held.meta, d.size);
                scope.postMessage({ octave: d.octave, at: f.at, pol: f.pol, cells: f.cells, size: f.size },
                                  [f.at.buffer, f.pol.buffer, f.cells.buffer]);
            } catch (err) {
                scope.postMessage({ octave: d.octave, error: String((err && err.message) || err) });
            }
        };
    }

    const api = { ANGLE, LENGTH, STRENGTH, TOWARD, NO_TARGET, REACH, BINS_ALONG, MIN_CELLS, SPACING_PX, CELLS_MOST,
                  WORKER_FROM, NO_TARGET_RGB, lut, gradient, decode, encode, place, binSize, bin, binner, serve,
                  level, lengthScale, workerUrl };
    if (typeof module === "object" && module.exports) module.exports = api;
    else root.ScimapPolar = api;
})(typeof window !== "undefined" ? window : this);
