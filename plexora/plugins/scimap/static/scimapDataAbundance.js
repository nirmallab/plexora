// View data > Abundance: how many cells are positive for a marker, or for a
// combination of markers, per image and per group of images.
//
// One bar of controls, as Distributions has: what to show (markers and
// combinations), what to split it by, the measure, a builder for combinations
// ("+ Combination"), "Combine" (every population on one plot, the name
// Distributions gives the same switch) and the kind of plot. Below, one card per population (or all on one plot),
// each with its numbers; an optional comparison of groups, one value per image or per patient.
//
// The cells come from the server once per data and gates (server/abundance.py:
// each cell's image, whether it is above each gated marker's gate by SCIMAP
// Pro's sc.classify against the viewer's gates, and its per-cell groups); the
// counting, the plots and the tests run here. Quick GMM saves the viewer's own
// automatic gate; the figure files are drawn by the server (abundfig.py).
//
// Public: ScimapDataAbundance.mount(host, shared) -> {destroy, shown}
window.ScimapDataAbundance = (function () {
    "use strict";
    const { h, icon } = window.ScimapDom;
    const fmt = (v) => (window.ScimapFormat ? window.ScimapFormat.count(v) : window.ScimapDom.n(v));
    const exact = (v) => (window.ScimapFormat ? window.ScimapFormat.exact(v) : window.ScimapDom.n(v));

    const KINDS = [{ value: "bar", label: "Bar" }, { value: "dot", label: "Dot" }, { value: "box", label: "Box" }, { value: "heat", label: "Heatmap" }, { value: "tissue", label: "Tissue" }];
    const MEASURES = [{ value: "pos", label: "% positive" }, { value: "neg", label: "% negative" }, { value: "count", label: "Cell count" }];
    const FALLBACK = ["#0072B2", "#C68800", "#009E73", "#CC79A7", "#4A9CCB", "#D55E00", "#9F9728", "#606060",
        "#1f77b4", "#E9730C", "#279e68", "#d62728", "#aa40fc", "#8c564b", "#D770B8", "#93994D"];
    const IMAGE = "__image__";
    const KEY = "plexora:scimap-dv-abund";
    const FOCUS_KEY = "plexora:scimap-focus";   // where the viewer opens, as the Spatial tab sets it
    const LIST_LIMIT = 300;
    /** Markers and columns asked of the server in one read. */
    const PARTS_AT_ONCE = 16;
    /** Columns named for the unit of replication, not a condition (as the server's tools._UNIT_NAME). */
    const UNIT_NAME = /patient|donor|subject|participant|individual|mouse|animal|case|^sample|_id$|^id$/i;

    function num(v, digits) {
        if (v === null || v === undefined || !Number.isFinite(v)) return "—";
        const a = Math.abs(v);
        const d = digits !== undefined ? digits : a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : 3;
        return v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 });
    }
    /** A share of cells: one decimal from 10% up, two below (0.92%, not 0.918%). */
    const pct = (v) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : num(v, Math.abs(v) >= 10 ? 1 : 2));
    const pv = (p) => (p === null || p === undefined ? "—" : p < 0.001 ? "<0.001" : p.toLocaleString(undefined, { maximumFractionDigits: 3, minimumFractionDigits: 2 }));
    const mean = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
    const median = (a) => { if (!a.length) return null; const s = a.slice().sort((x, y) => x - y); const m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
    const sd = (a) => { if (a.length < 2) return null; const m = mean(a); return Math.sqrt(a.reduce((x, y) => x + (y - m) * (y - m), 0) / (a.length - 1)); };
    const list = (names, most) => (names.length > (most || 4) ? names.slice(0, most || 4).join(", ") + " and " + (names.length - (most || 4)) + " more" : names.join(", "));

    // -- tests, one value per replicate, run here so every control answers at once ----------------------------
    // Each is checked against scipy.stats (rank-sum, Kruskal-Wallis, signed-rank, Friedman) on the same values.

    function ranks(values) {
        const order = values.map((v, i) => [v, i]).sort((a, b) => a[0] - b[0]);
        const r = new Array(values.length);
        for (let i = 0; i < order.length;) {
            let j = i;
            while (j + 1 < order.length && order[j + 1][0] === order[i][0]) j += 1;
            for (let k = i; k <= j; k += 1) r[order[k][1]] = (i + j) / 2 + 1;
            i = j + 1;
        }
        return r;
    }
    function choose(n, k) { let c = 1; for (let i = 1; i <= k; i += 1) c = (c * (n - k + i)) / i; return Math.round(c); }

    /** Wilcoxon rank-sum, two-sided, exact by counting every split of the images (a normal curve past 200,000). */
    function rankSum(a, b) {
        const r = ranks(a.concat(b)), n1 = a.length, n = r.length;
        const obs = r.slice(0, n1).reduce((x, y) => x + y, 0), mid = (n1 * (n + 1)) / 2, dev = Math.abs(obs - mid) - 1e-9;
        const total = choose(n, n1);
        if (total > 200000) {
            const z = (Math.abs(obs - mid) - 0.5) / Math.sqrt((n1 * (n - n1) * (n + 1)) / 12);
            return { p: Math.min(1, 2 * (1 - 0.5 * (1 + erf(z / Math.SQRT2)))), exact: false, least: null };
        }
        let hit = 0;
        (function walk(at, left, sum) {
            if (!left) { if (Math.abs(sum - mid) >= dev) hit += 1; return; }
            if (n - at < left) return;
            walk(at + 1, left - 1, sum + r[at]);
            walk(at + 1, left, sum);
        })(0, n1, 0);
        return { p: hit / total, exact: true, least: 2 / total };
    }
    function erf(x) {
        const t = 1 / (1 + 0.3275911 * Math.abs(x));
        const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x);
        return x >= 0 ? y : -y;
    }
    /** The upper regularized incomplete gamma Q(a, x): a series below a + 1, a continued fraction above. */
    function gammaQ(a, x) {
        if (x <= 0) return 1;
        const lnG = (z) => {
            const c = [76.18009172947146, -86.50532032941677, 24.01409824083091, -1.231739572450155, 0.1208650973866179e-2, -0.5395239384953e-5];
            let y = z, s = 1.000000000190015;
            const t = z + 5.5 - (z + 0.5) * Math.log(z + 5.5);
            c.forEach((ci) => { y += 1; s += ci / y; });
            return -t + Math.log((2.5066282746310005 * s) / z);
        };
        const front = Math.exp(-x + a * Math.log(x) - lnG(a));
        if (x < a + 1) {
            let sum = 1 / a, del = sum, ap = a;
            for (let i = 0; i < 300 && Math.abs(del) > Math.abs(sum) * 1e-14; i += 1) { ap += 1; del *= x / ap; sum += del; }
            return Math.max(0, 1 - sum * front);
        }
        let b = x + 1 - a, c = 1e300, d = 1 / b, f = d;
        for (let i = 1; i < 300; i += 1) {
            const an = -i * (i - a);
            b += 2;
            d = an * d + b; if (Math.abs(d) < 1e-300) d = 1e-300;
            c = b + an / c; if (Math.abs(c) < 1e-300) c = 1e-300;
            d = 1 / d;
            const del = d * c;
            f *= del;
            if (Math.abs(del - 1) < 1e-14) break;
        }
        return f * front;
    }
    /** Kruskal-Wallis across several groups, exact by counting every assignment when there are few enough. */
    function kruskal(groups) {
        const all = groups.flat(), r = ranks(all), n = all.length;
        const stat = (sums) => sums.reduce((x, s, g) => x + (s * s) / groups[g].length, 0);
        const sums = []; let at = 0;
        groups.forEach((g) => { sums.push(r.slice(at, at + g.length).reduce((x, y) => x + y, 0)); at += g.length; });
        const obs = stat(sums) - 1e-9;
        let total = 1, left = n;
        groups.forEach((g) => { total *= choose(left, g.length); left -= g.length; });
        if (total > 200000) {
            // Too many assignments to count: H against chi-square on k - 1 degrees of freedom, corrected for ties
            // (as scipy.stats.kruskal).
            const counts = {};
            all.forEach((v) => { counts[v] = (counts[v] || 0) + 1; });
            const ties = 1 - Object.values(counts).reduce((x, t) => x + t * t * t - t, 0) / (n * n * n - n);
            const H = ((12 / (n * (n + 1))) * stat(sums) - 3 * (n + 1)) / (ties || 1);
            return { p: Math.min(1, gammaQ((groups.length - 1) / 2, Math.max(0, H) / 2)), exact: false };
        }
        let hit = 0;
        const room = groups.map((g) => g.length), acc = groups.map(() => 0);
        (function walk(i) {
            if (i === n) { if (stat(acc) >= obs) hit += 1; return; }
            for (let g = 0; g < room.length; g += 1) {
                if (!room[g]) continue;
                room[g] -= 1; acc[g] += r[i];
                walk(i + 1);
                room[g] += 1; acc[g] -= r[i];
            }
        })(0);
        return { p: hit / total, exact: true };
    }
    /** Wilcoxon signed-rank on paired values (one pair per image), two-sided. Zero differences are left out
     *  (as scipy's default); exact by counting every assignment of signs to the ranks (ties kept as midranks),
     *  a normal curve past 50 pairs. `r`: the matched-pairs rank-biserial correlation, (W+ - W-) / (W+ + W-). */
    function signedRank(a, b) {
        const d = a.map((x, i) => x - b[i]).filter((x) => x !== 0);
        const n = d.length;
        if (!n) return { p: 1, exact: true, least: null, r: 0, n: 0 };
        const rk = ranks(d.map(Math.abs));
        const total = (n * (n + 1)) / 2;
        const plus = d.reduce((s, x, i) => s + (x > 0 ? rk[i] : 0), 0);
        const r = (plus - (total - plus)) / total;
        const mid = total / 2, dev = Math.abs(plus - mid) - 1e-9;
        if (n > 50) {
            const ties = {}; rk.forEach((v) => { ties[v] = (ties[v] || 0) + 1; });
            const varW = (n * (n + 1) * (2 * n + 1)) / 24 - Object.values(ties).reduce((s, c) => s + (c * c * c - c), 0) / 48;
            const z = Math.abs(plus - mid) / Math.sqrt(varW);
            return { p: Math.min(1, 2 * (1 - 0.5 * (1 + erf(z / Math.SQRT2)))), exact: false, least: null, r, n };
        }
        // Counts of each sum of positive ranks, in half-rank steps (midranks are halves).
        const twice = rk.map((v) => Math.round(v * 2)), top = twice.reduce((s, v) => s + v, 0);
        let ways = new Float64Array(top + 1); ways[0] = 1;
        twice.forEach((v) => {
            const next = new Float64Array(top + 1);
            for (let s = 0; s <= top; s += 1) if (ways[s]) { next[s] += ways[s]; if (s + v <= top) next[s + v] += ways[s]; }
            ways = next;
        });
        let hit = 0;
        for (let s = 0; s <= top; s += 1) if (ways[s] && Math.abs(s / 2 - mid) >= dev) hit += ways[s];
        const all = Math.pow(2, n);
        return { p: Math.min(1, hit / all), exact: true, least: 2 / all, r, n };
    }
    /** Friedman across groups measured in the same images (`blocks`: one row per image, one value per group),
     *  ranked within each image, corrected for ties, against chi-square on k - 1 degrees of freedom (as
     *  scipy.stats.friedmanchisquare). */
    function friedman(blocks) {
        const n = blocks.length, k = blocks[0].length;
        const sums = new Array(k).fill(0);
        let tie = 0;
        blocks.forEach((row) => {
            const rk = ranks(row);
            rk.forEach((v, j) => { sums[j] += v; });
            const c = {}; rk.forEach((v) => { c[v] = (c[v] || 0) + 1; });
            tie += Object.values(c).reduce((s, x) => s + (x * x * x - x), 0);
        });
        const corr = 1 - tie / (n * k * (k * k - 1));
        const Q = ((12 / (n * k * (k + 1))) * sums.reduce((s, x) => s + x * x, 0) - 3 * n * (k + 1)) / (corr || 1);
        return { p: Math.min(1, gammaQ((k - 1) / 2, Math.max(0, Q) / 2)), exact: false };
    }
    function cliff(a, b) { let d = 0; a.forEach((x) => b.forEach((y) => { d += x > y ? 1 : x < y ? -1 : 0; })); return d / (a.length * b.length); }
    /** Benjamini-Hochberg over the p values given (nulls stay null). */
    function adjust(ps) {
        const at = ps.map((p, i) => [p, i]).filter((x) => x[0] !== null).sort((a, b) => a[0] - b[0]);
        const out = ps.map(() => null); let floor = 1;
        for (let k = at.length - 1; k >= 0; k -= 1) { floor = Math.min(floor, (at[k][0] * at.length) / (k + 1)); out[at[k][1]] = floor; }
        return out;
    }

    // -- the data: the server's cells, counted here ------------------------------------------------------

    /** The cells of the data open in View data (server/abundance.py): each cell's image, read once per data
     *  and gates; then, only for what is shown, whether each cell is above a marker's gate (SCIMAP Pro's
     *  sc.classify against the viewer's gates; one bit a cell) and its group in a per-cell column. A panel of
     *  a hundred markers on millions of cells sends only the markers looked at. Counting, splitting and the
     *  tests run here, on those. */
    function makeProvider(shared) {
        const base = () => "/api/notebooks/" + encodeURIComponent(shared.nbId) + "/dataview/abundance/";
        const dataQ = () => "?data=" + encodeURIComponent(shared.dataId || "main");
        let D = null;                 // {meta, image, none, bits: {marker: Uint8Array}, cols: {name: {categories, codes, none}}, gated, names, index}
        const failed = {};            // Quick GMM's last refusals, by marker (this page only)
        const P = {
            images: [], sampleColumns: [], cellColumns: [], replicate: null, revision: null, note: "",
            get ready() { return Boolean(D); },
        };
        const natural = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true });

        function take(packed) {
            const meta = packed.meta, image = packed.arrays.image;
            const gated = {};
            meta.markers.forEach((m) => { gated[m.name] = new Set(m.gated); });
            const names = meta.images.map((i) => i.name);
            counted.clear();
            D = { meta, image, none: image instanceof Uint8Array ? 255 : 0xFFFF, bits: {}, cols: {}, gated, names,
                index: Object.fromEntries(names.map((n, k) => [n, k])),
                groupsOf: Object.fromEntries(meta.cell.map((c) => [c.name, c.groups])) };
            P.images = meta.images.map((i) => ({ name: i.name, n: i.n, project: i.project || null }));
            P.sampleColumns = meta.sample.map((c) => ({ name: c.name, of: c.of, groups: Array.from(new Set(Object.values(c.of))).sort(natural) }));
            P.cellColumns = meta.cell.map((c) => ({ name: c.name, groups: c.groups }));
            P.replicate = meta.replicate || null;
            P.revision = meta.revision;
            P.note = meta.note || "";
        }
        async function binary(path, body) {
            const response = await fetch(window.ScimapApi.url(base() + path), body === undefined ? {}
                : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
            if (!response.ok) {
                let message = "The server answered " + response.status;
                try { message = (await response.json()).message || message; } catch (_) { /* keep */ }
                throw new Error(message);
            }
            return window.ScimapEmbed.unpack(await response.arrayBuffer());
        }
        /** Makes sure the positivity of `markers` and the codes of the cell `columns` are here, fetching only what
         *  is missing (a few at a time: the server computes each once). */
        let pending = Promise.resolve();
        P.need = (markers, columns) => {
            pending = pending.catch(() => null).then(async () => {
                if (!D) return;
                const at = D;
                const ms = Array.from(new Set(markers || [])).filter((m) => at.gated[m] && at.gated[m].size && !at.bits[m]);
                const cs = Array.from(new Set(columns || [])).filter((c) => at.groupsOf[c] && !at.cols[c]);
                for (let i = 0; i < Math.max(ms.length, cs.length); i += PARTS_AT_ONCE) {
                    const got = await binary("parts", { data: shared.dataId || "main", markers: ms.slice(i, i + PARTS_AT_ONCE), columns: cs.slice(i, i + PARTS_AT_ONCE) });
                    if (D !== at) return;          // read again meanwhile: these belong to the old gates
                    Object.entries(got.arrays).forEach(([name, arr]) => {
                        if (name.startsWith("m:")) at.bits[name.slice(2)] = arr;
                        else if (name.startsWith("c:")) at.cols[name.slice(2)] = { categories: at.groupsOf[name.slice(2)], codes: arr, none: arr instanceof Uint8Array ? 255 : 0xFFFF };
                    });
                }
            });
            return pending;
        };
        /** Reads the cells again when the data or the gates changed since (or the first time). True when it did. */
        P.load = async function (force) {
            if (D && !force) {
                const a = await shared.call("GET", base() + "revision" + dataQ());
                if (a.revision === P.revision) return false;
            }
            const response = await fetch(window.ScimapApi.url(base() + "cells" + dataQ()));
            if (!response.ok) {
                let message = "The server answered " + response.status;
                try { message = (await response.json()).message || message; } catch (_) { /* keep */ }
                throw new Error(message);
            }
            take(window.ScimapEmbed.unpack(await response.arrayBuffer()));
            return true;
        };

        P.markers = () => (D ? D.meta.markers.map((m) => ({ name: m.name, gated: D.names.filter((i) => D.gated[m.name].has(i)),
            missing: D.names.filter((i) => !D.gated[m.name].has(i)), gmm: m.gmm.slice(), failed: failed[m.name] || null })) : []);
        /** Whether `marker`'s positivity is here (or there is none to fetch: no gate anywhere). */
        P.has = (marker) => !D || !D.gated[marker] || !D.gated[marker].size || Boolean(D.bits[marker]);
        P.anyGate = () => Boolean(D) && D.meta.markers.some((m) => m.gated.length);
        /** Does cell `i` match the rule? */
        const EMPTY = new Uint8Array(0);
        function matcher(pop) {
            // A marker not fetched (no gate anywhere) reads as negative everywhere; usable() leaves its images out.
            const terms = pop.terms.map((t) => [D.bits[t.marker] || EMPTY, t.pos ? 1 : 0]);
            const at = (i, [bits, want]) => (((bits[i >> 3] || 0) >> (i & 7)) & 1) === want;
            if (pop.logic === "or") return (i) => terms.some((t) => at(i, t));
            return (i) => terms.every((t) => at(i, t));
        }
        /** The images where every marker of the population (and of what it is relative to) has a gate. */
        P.usable = (pop, ref) => {
            const need = pop.terms.map((t) => t.marker).concat(ref ? ref.terms.map((t) => t.marker) : []);
            return D.names.filter((img) => need.every((mk) => D.gated[mk] && D.gated[mk].has(img)));
        };
        const okCodes = (images) => { const ok = new Uint8Array(Math.max(D.none, D.names.length) + 1); images.forEach((i) => { ok[D.index[i]] = 1; }); return ok; };
        /** `{image: {group: {pos, ref}}}` over the usable images; `by` a per-cell column, or null (one group). */
        // Counts kept until the cells are read again: a resize, a new measure or another plot kind counts nothing.
        const counted = new Map();
        const keyOf = (pop, ref, by) => JSON.stringify([pop.logic, pop.terms, ref ? [ref.logic, ref.terms] : null, by || null]);
        P.count = (pop, ref, by) => {
            const key = keyOf(pop, ref, by);
            if (counted.has(key)) return counted.get(key);
            const out = countNow(pop, ref, by);
            const complete = [pop, ref].filter(Boolean).every((x) => x.terms.every((t) => P.has(t.marker))) && (!by || D.cols[by]);
            if (!complete) return out;           // never keep a count made before its markers arrived
            if (counted.size > 200) counted.clear();
            counted.set(key, out);
            return out;
        };
        const countNow = (pop, ref, by) => {
            const ok = okCodes(P.usable(pop, ref));
            const is = matcher(pop), inRef = ref ? matcher(ref) : null;
            const col = by ? D.cols[by] : null;
            const out = {}, n = D.image.length;
            for (let i = 0; i < n; i += 1) {
                const im = D.image[i];
                if (!ok[im] || (inRef && !inRef(i))) continue;
                const code = col ? col.codes[i] : 0;
                if (col && code === col.none) continue;
                const img = D.names[im], g = col ? col.categories[code] : "";
                const slot = (out[img] = out[img] || {});
                const c = (slot[g] = slot[g] || { pos: 0, ref: 0 });
                c.ref += 1;
                if (is(i)) c.pos += 1;
            }
            return out;
        };
        /** The rows (cells) of a population in some images, and in one group of a per-cell column. */
        P.rows = (pop, ref, images, by, group) => {
            const ok = okCodes(images);
            const is = matcher(pop), inRef = ref ? matcher(ref) : null, col = by ? D.cols[by] : null;
            const want = col ? col.categories.indexOf(group) : -1;
            const out = [];
            for (let i = 0; i < D.image.length; i += 1) {
                const im = D.image[i];
                if (!ok[im] || (inRef && !inRef(i)) || !is(i)) continue;
                if (col && col.codes[i] !== want) continue;
                out.push(i);
            }
            return Int32Array.from(out);
        };
        /** Every cell's place in a population, for the map: 0 in it, 1 the other cells it is counted among,
         *  2 outside those (when it is relative to something); 0xFFFF in an image that misses a gate. */
        P.membership = (pop, ref) => {
            const ok = okCodes(P.usable(pop, ref));
            const is = matcher(pop), inRef = ref ? matcher(ref) : null;
            const n = D.image.length, values = new Uint16Array(n), counts = ref ? [0, 0, 0] : [0, 0];
            let missing = 0;
            for (let i = 0; i < n; i += 1) {
                const im = D.image[i];
                if (!ok[im]) { values[i] = 0xFFFF; missing += 1; continue; }
                const c = inRef && !inRef(i) ? 2 : is(i) ? 0 : 1;
                values[i] = c; counts[c] += 1;
            }
            return { values, counts, missing };
        };
        /** Quick GMM: the viewer's automatic gate, fitted and saved per marker, then the cells read again. */
        P.gmm = async (pairs, onStep) => {
            for (const [marker, images] of pairs) {
                onStep(marker, "running");
                let row = null;
                try {
                    const a = await shared.call("POST", base() + "gmm", { data: shared.dataId || "main", markers: { [marker]: images } });
                    row = (a.gmm || {})[marker] || null;
                } catch (err) {
                    row = { done: [], failed: (err && err.message) || "the gate could not be saved" };
                }
                if (row && row.failed && !(row.done || []).length) failed[marker] = row.failed; else delete failed[marker];
                if (row && row.failed && (row.done || []).length) failed[marker] = row.failed;
                onStep(marker, failed[marker] ? "failed" : "done");
            }
            await P.load(true);
        };
        return P;
    }

    // -- the tab ------------------------------------------------------------------------------------------

    function mount(host, shared) {
        const root = h("div.sm-dvd.sm-dva");
        host.append(root);
        let alive = true;
        const P = makeProvider(shared);
        const key = KEY + ":" + shared.nbId;
        let kept = {};
        try { kept = JSON.parse(localStorage.getItem(key) || "{}") || {}; } catch (_) { kept = {}; }
        const st = Object.assign({ show: null, combos: [], by: IMAGE, measure: "pos", kind: "bar", one: false, compare: false, table: false }, kept);
        st.opts = Object.assign({ order: "data", center: "mean", err: "sd", dots: true, zero: true, pvals: true, colors: "groups", heat: "values", ylabel: "", w: 180, hgt: 120 }, kept.opts || {});
        const save = () => { try { localStorage.setItem(key, JSON.stringify(st)); } catch (_) { /* private mode */ } };

        const bar = h("div.sm-dvd-bar");
        const out = h("div.sm-dvd-out");
        root.append(bar, out);
        let viewer = null; // the Tissue kind's map: {embed}
        // Another data object chosen in View data: its cells, read again. A gate changed elsewhere is caught when
        // the tab is shown again (`refresh`).
        const off = shared.on((what) => { if (what === "data") refresh(true); });

        // -- populations: a marker alone, or a combination --

        const markerPop = (name) => ({ id: "m:" + name, name, marker: true, logic: "and", terms: [{ marker: name, pos: true }], ref: null });
        const autoName = (c) => c.terms.map((t) => t.marker + (t.pos ? "+" : "−")).join(c.logic === "or" ? " or " : " ");
        const comboName = (c) => (c.name && c.name.trim()) || autoName(c);
        function popOf(id) {
            if (String(id).startsWith("m:")) return markerPop(String(id).slice(2));
            const c = st.combos.find((x) => x.id === id);
            return c ? Object.assign({}, c, { name: comboName(c) }) : null;
        }
        const refOf = (pop) => (pop && pop.ref ? popOf(pop.ref) : null);
        const refName = (pop) => { const r = refOf(pop); return r ? (r.marker ? r.name + "+ cells" : r.name) : "all cells"; };
        function shown() {
            const state = Object.fromEntries(P.markers().map((x) => [x.name, x]));
            return (st.show || []).map(popOf).filter((p) => p && p.terms.length && p.terms.every((t) => state[t.marker] && state[t.marker].gated.length));
        }
        function firstShow() {
            const ok = P.markers().filter((x) => x.gated.length).map((x) => x.name);
            const liked = ["CD3e", "CD8a", "PD-1"].filter((x) => ok.includes(x));
            st.show = (liked.length ? liked : ok.slice(0, 3)).map((x) => "m:" + x);
        }

        // -- what Split by offers --

        /** A column worth splitting by: some value holds several images (a patient id with one image each is the
         *  image again), and it is not a measurement such as a follow-up time (as the server's tools._tallies). */
        function groupsImages(c) {
            const per = {};
            Object.values(c.of).forEach((v) => { per[v] = (per[v] || 0) + 1; });
            if (!Object.values(per).some((n) => n > 1)) return false;
            return !(c.groups.length > 3 && c.groups.every((g) => g !== "" && Number.isFinite(Number(g))));
        }
        function splits() {
            return [{ value: IMAGE, label: "Image · " + P.images.length + " images", level: "image" }]
                .concat(P.sampleColumns.filter(groupsImages).map((c) => ({ value: c.name, label: c.name + " · " + c.groups.length + " groups of images", level: "sample", col: c })))
                .concat(P.cellColumns.map((c) => ({ value: c.name, label: c.name + " · " + c.groups.length + " groups of cells", level: "cell", col: c })))
                .concat([{ value: "", label: "Nothing (every image together)", level: "none" }]);
        }
        const splitOf = () => splits().find((s) => s.value === (st.by || "")) || splits()[0];

        // -- what counts once in a comparison: the image, or a column that groups images (a patient) --

        /** Columns of images that can be the unit a comparison counts once: some value holds several images, and,
         *  when groups of images are compared, each value sits inside one group (a patient inside a condition). */
        function unitChoices() {
            const s = splitOf();
            if (s.level !== "sample" && s.level !== "cell") return [];
            return P.sampleColumns.filter((c) => {
                if (c.name === s.value || !(c.name === P.replicate || UNIT_NAME.test(c.name))) return false;
                const of = {};
                P.images.forEach((im) => { const u = c.of[im.name]; if (u !== undefined && u !== null && u !== "") (of[u] = of[u] || []).push(im.name); });
                const units = Object.values(of);
                if (!units.some((u) => u.length > 1)) return false;
                return s.level === "cell" || units.every((u) => new Set(u.map((im) => s.col.of[im])).size === 1);
            });
        }
        /** The column a comparison counts once, or null for the image. Until the person chooses, the notebook's own rule
         *  (server: tools.replicate_for), when it applies to this comparison. */
        function unitOf() {
            return st.compare ? comparedUnit() : null;   // a unit is the comparison's: the plots alone show each image
        }
        /** ... and the one it would count, said on the button before it is pressed. */
        function comparedUnit() {
            if (compareBlock()) return null;
            const choices = unitChoices();
            const want = st.unit === undefined || st.unit === null ? P.replicate : st.unit;
            return choices.find((c) => c.name === want) || null;
        }
        /** "12 images", "5 patients": `n` of the unit. */
        const unitWord = () => units(2).replace(/^2 /, "");
        /** One of a unit: "patient", "mock patient" (`u`: a column, or the one in use). */
        const unitOne = (u) => units(1, u === undefined ? unitOf() : u).replace(/^1 /, "");
        function units(n, u) {
            const name = u === undefined ? (unitOf() || {}).name : (u || {}).name;
            if (!name) return n + (n === 1 ? " image" : " images");
            // A plain name reads as a word (patient_id: "patient ids"); anything else is named as it is.
            const word = /^[a-z][a-z0-9 _-]*$/i.test(name) ? name.replace(/[_-]+/g, " ").trim() : null;
            if (!word) return n + " × " + name;
            return n + " " + word + (n === 1 || /s$/i.test(word) ? "" : "s");
        }
        /** One item per unit: its images' cells together for a share, the mean of its images for a count. */
        function byUnit(items, u, value) {
            const at = {};
            items.forEach((x) => {
                const key = u.of[x.image] || x.image;
                const one = (at[key] = at[key] || { image: key, images: [], pos: 0, ref: 0, counts: [] });
                one.images.push(x.image); one.pos += x.pos; one.ref += x.ref; one.counts.push(x.v);
            });
            return Object.values(at).map((x) => ({ image: x.image, images: x.images, pos: x.pos, ref: x.ref,
                v: st.measure === "count" ? mean(x.counts.filter((v) => v !== null)) : value(x) }));
        }
        const colorFor = (column) => (shared.ws && shared.ws.colorOf ? shared.ws.colorOf(column) : (c, i) => FALLBACK[i % FALLBACK.length]);

        /** One population, counted and grouped: `{pop, groups: [{name, color, items: [{image, v, pos, ref}]}], left}`. */
        function read(pop) {
            const split = splitOf(), ref = refOf(pop);
            const raw = P.count(pop, ref, split.level === "cell" ? split.value : null);
            const usable = P.usable(pop, ref);
            const value = (c) => (st.measure === "count" ? c.pos : c.ref ? ((st.measure === "neg" ? c.ref - c.pos : c.pos) / c.ref) * 100 : null);
            const item = (image, c) => ({ image, pos: c.pos, ref: c.ref, v: value(c) });
            let groups;
            if (split.level === "image") {
                const col = colorFor("imageid");
                groups = P.images.map((im, k) => ({ name: im.name, color: col(im.name, k), items: raw[im.name] ? [item(im.name, raw[im.name][""])] : [], none: !usable.includes(im.name) }));
            } else if (split.level === "sample") {
                const col = colorFor(split.value);
                groups = split.col.groups.map((g, k) => ({ name: g, color: col(g, k),
                    items: usable.filter((im) => split.col.of[im] === g && raw[im]).map((im) => item(im, raw[im][""])),
                    of: P.images.filter((im) => split.col.of[im.name] === g).length }));
            } else if (split.level === "cell") {
                const col = colorFor(split.value);
                groups = split.col.groups.map((g, k) => ({ name: g, color: col(g, k),
                    items: usable.filter((im) => raw[im] && raw[im][g]).map((im) => item(im, raw[im][g])) }));
            } else {
                groups = [{ name: "All images", color: "#3d6a9e", items: usable.filter((im) => raw[im]).map((im) => item(im, raw[im][""])) }];
            }
            const u = split.level === "sample" || split.level === "cell" ? unitOf() : null;
            groups.forEach((g) => {
                g.items = g.items.filter((x) => x.v !== null);
                if (u) g.items = byUnit(g.items, u, value).filter((x) => x.v !== null);
                const vs = g.items.map((x) => x.v);
                g.n = vs.length; g.mean = mean(vs); g.median = median(vs); g.sd = sd(vs);
                g.min = vs.length ? Math.min(...vs) : null; g.max = vs.length ? Math.max(...vs) : null;
                g.pos = g.items.reduce((a, x) => a + x.pos, 0); g.ref = g.items.reduce((a, x) => a + x.ref, 0);
                g.center = st.opts.center === "median" ? g.median : g.mean;
            });
            if (st.opts.order === "value" && split.level !== "image") groups.sort((a, b) => (b.center === null ? -1 : b.center) - (a.center === null ? -1 : a.center));
            if (st.opts.order === "value" && split.level === "image") groups.sort((a, b) => (b.center === null ? -1 : b.center) - (a.center === null ? -1 : a.center));
            return { pop, groups, usable, left: P.images.map((i) => i.name).filter((i) => !usable.includes(i)), split, unit: u };
        }

        // -- the bar --------------------------------------------------------------------------------------

        function chip(label, value, onclick, tip) {
            return h("button.sm-dvd-chip", { type: "button", onclick, "data-tooltip": tip || null },
                h("span.sm-dvd-chip-k", null, label), h("span.sm-dvd-chip-v", null, value), icon("chevD", "xs"));
        }
        function toggleBtn(label, ic, on, tip, onclick, disabled) {
            return h("button.sm-dvd-only" + (on ? ".is-on" : ""), { type: "button", "aria-pressed": String(Boolean(on)), disabled: disabled ? true : null,
                "data-tooltip": disabled || tip, onclick }, icon(ic, "xs"), label);
        }
        /** Why groups cannot be compared now, or null. */
        function compareBlock() {
            const s = splitOf();
            if (s.level === "image" || s.level === "none") return "Split by a column that groups the images (such as " + ((P.sampleColumns.filter(groupsImages)[0] || {}).name || "a condition") + ") to compare groups.";
            return null;
        }

        function paintBar() {
            bar.innerHTML = "";
            if (!P.ready) return;
            if (!P.anyGate()) return;
            const pops = shown();
            const names = pops.map((p) => p.name);
            const showLabel = names.length > 2 ? names.slice(0, 2).join(", ") + " +" + (names.length - 2) : names.join(", ") || "Choose";
            const what = chip("Show", showLabel, (e) => openShow(e.currentTarget));
            const by = chip("Split by", splitOf().level === "image" ? "Image" : splitOf().level === "none" ? "Nothing" : splitOf().value,
                (e) => window.ScimapUi.pickList(e.currentTarget, { title: "Split by", noun: "columns", items: splits().map((s) => ({ value: s.value, label: s.label })),
                    value: st.by || "", onChange: (v) => { st.by = v; if (compareBlock()) st.compare = false; save(); paintBar(); draw(); } }));
            const measure = chip("Measure", MEASURES.find((x) => x.value === st.measure).label, (e) => window.ScimapUi.pickList(e.currentTarget, {
                title: "Measure", noun: "measures", search: false, items: MEASURES, value: st.measure, onChange: (v) => { st.measure = v; save(); paintBar(); draw(); } }));
            const combine = h("button.sm-dvd-only.sm-dva-combine", { type: "button", "data-tooltip": "Count the cells that are positive or negative for several markers at once",
                onclick: (e) => openBuilder(e.currentTarget, null) }, icon("plus", "xs"), "Combination");
            const block = compareBlock();
            // Always there; where it cannot be done (split by image, or not split), off with the reason on hover.
            const compare = toggleBtn("Compare groups", "compare", st.compare && !block, splitOf().level === "cell"
                ? "Test whether the groups differ, within the " + units(2, comparedUnit()).replace(/^2 /, "") + " (paired: one value per " + unitOne(comparedUnit()) + " and group)" : "Test whether the groups differ, one value per " + unitOne(comparedUnit()),
                () => { st.compare = !st.compare; save(); paintBar(); draw(); }, block);
            const flat = st.kind === "heat" || st.kind === "tissue";
            const tissue = st.kind === "tissue";
            const one = pops.length > 1 && !flat ? toggleBtn("Combine", "layers", st.one, "Every population on one plot, as in Distributions", () => { st.one = !st.one; save(); paintBar(); draw(); }) : null;
            const single = splitOf().level === "image" && !tissue;
            const kinds = window.ScimapUi.segmented({ label: "Plot", className: "sm-dvd-kinds", fit: true,
                choices: KINDS.map((k) => ({ value: k.value, label: k.label,
                    disabled: single && (k.value === "box" || k.value === "dot") ? "Each image is one value here. Split by a column that groups the images to see their spread." : null })),
                value: single && (st.kind === "box" || st.kind === "dot") ? "bar" : st.kind,
                onChange: (v) => { st.kind = v; save(); paintBar(); draw(); } });
            const customize = h("button.sm-icon-btn", { type: "button", "aria-label": "Customize", "data-tooltip": "Customize", onclick: (e) => openCustomize(e.currentTarget) }, icon("sliders"));
            const download = h("button.sm-icon-btn", { type: "button", "aria-label": "Download", "data-tooltip": "Download", onclick: (e) => openDownload(e.currentTarget) }, icon("download"));
            // On the tissue the split, the measure and the comparison have nothing to say: the map's own Color by
            // lists what is shown here, and its own list chooses the image.
            bar.append(...(tissue ? [what, combine, h("span.sm-spacer"), kinds.node]
                : [what, by, measure, combine, compare, h("span.sm-spacer"), one, kinds.node, customize, download]).filter(Boolean));
        }

        // -- Show: markers and combinations, with where each is gated --------------------------------------

        function openShow(anchor) {
            let query = "";
            let openRow = null;        // the marker whose missing gates are spelled out
            const running = {};        // marker -> "running"
            const count = h("span.sm-ui-pop-count");
            const input = h("input", { type: "text", placeholder: "Search markers and combinations", "aria-label": "Search markers and combinations", autocomplete: "off", spellcheck: "false" });
            const listNode = h("div.sm-ui-pop-list.sm-dva-list", { role: "listbox", "aria-multiselectable": "true", "aria-label": "Show" });
            const foot = h("div.sm-dva-foot");
            const node = h("div.sm-ui-picker.sm-dva-show", { role: "dialog", "aria-label": "Show" },
                h("div.sm-ui-pop-head", null, h("strong", null, "Show"), count,
                    h("button.sm-ui-pop-x", { type: "button", "aria-label": "Close", onclick: () => window.ScimapUi.close(true) }, icon("x", "xs"))),
                h("label.sm-ui-search", null, icon("search", "xs"), input), listNode, foot);
            input.addEventListener("input", () => { query = input.value.trim().toLowerCase(); paint(); });
            const picked = () => new Set(st.show || []);
            function flip(id) {
                const set = picked();
                if (set.has(id)) set.delete(id); else set.add(id);
                // In the order of the list: combinations, then markers.
                const order = st.combos.map((c) => c.id).concat(P.markers().map((x) => "m:" + x.name));
                st.show = order.filter((x) => set.has(x));
                save(); paintBar(); draw(); paint();
            }
            async function quick(pairs) {
                pairs.forEach(([mk]) => { running[mk] = "waiting"; });
                paint();
                try {
                    await P.gmm(pairs, (mk, state) => { if (state === "running") running[mk] = "running"; else delete running[mk]; if (alive) paint(); });
                } catch (err) {
                    pairs.forEach(([mk]) => { delete running[mk]; });
                    if (alive) { paint(); shared.ws.toast("The gates were saved, but the cells could not be read again: " + ((err && err.message) || err)); }
                    return;
                }
                if (!alive) return;
                paint(); paintBar(); draw();
                const made = pairs.filter(([mk]) => !P.markers().find((x) => x.name === mk).failed);
                const lost = pairs.filter(([mk]) => P.markers().find((x) => x.name === mk).failed).map(([mk]) => mk);
                shared.ws.toast((made.length ? "GMM gates saved for " + list(made.map(([mk, im]) => mk + " (" + im.length + (im.length === 1 ? " image)" : " images)"))) + ". " : "") +
                    (lost.length ? "No gate for " + list(lost) + ": " + P.markers().find((x) => x.name === lost[0]).failed + "." : ""));
            }
            function statusOf(x) {
                const total = P.images.length;
                if (running[x.name]) return h("span.sm-dva-st.is-run", null, h("span.sm-spin"), running[x.name] === "running" ? "Fitting…" : "Waiting");
                const gmmTag = x.gmm.length ? h("span.sm-dva-tag", { "data-tooltip": "Gated by GMM in " + list(x.gmm, 6) + ". Saved with the other gates; review them in the gating view." }, "GMM") : null;
                if (!x.missing.length) return gmmTag ? h("span.sm-dva-st", null, gmmTag) : null;
                const open = openRow === x.name;
                return h("button.sm-dva-st" + (x.gated.length ? ".is-part" : ".is-none") + (open ? ".is-open" : ""), { type: "button", "aria-expanded": String(open),
                    "data-tooltip": open ? null : "See which images have no gate", onclick: (e) => { e.stopPropagation(); openRow = open ? null : x.name; paint(); } },
                gmmTag, x.failed ? icon("warning", "xs") : null, x.gated.length ? x.gated.length + " of " + total + " images" : "Not gated", icon(open ? "chevD" : "chevR", "xs"));
            }
            function detail(x) {
                const some = x.gated.length > 0;
                return h("div.sm-dva-miss", null,
                    h("p", null, some ? "No gate in " : "No gate in any image. ", some ? h("span.sm-dva-imgs", null, x.missing.map((i) => h("code", null, i))) : null,
                        some ? h("span", null, " These images are left out of " + x.name + "; they are never counted as zero.") : "It cannot be shown until it has one."),
                    x.failed ? h("p.sm-dva-failed", null, icon("warning", "xs"), "Quick GMM did not gate it: " + x.failed + "." + (/not tied to a project/.test(x.failed) ? "" : " Set this gate by hand.")) : null,
                    h("div.sm-dva-miss-acts", null,
                        h("button.sm-btn.sm-btn-sm", { type: "button", disabled: running[x.name] ? true : null, onclick: () => quick([[x.name, x.missing]]) }, icon("wand", "xs"),
                            x.failed ? "Try GMM again" : "Quick GMM for " + (x.missing.length === 1 ? "1 image" : x.missing.length + " images")),
                        h("button.sm-ui-link", { type: "button", onclick: () => shared.ws.openViewer({ tool: "gating", marker: x.name,
                            project: ((P.images.find((im) => im.name === x.missing[0]) || {}).project) || null }) }, "Gate by hand"),
                        h("span.sm-dva-keep", null, "Gates already set are kept.")));
            }
            function paint() {
                const set = picked();
                const state = P.markers();
                listNode.textContent = "";
                const combos = st.combos.filter((c) => !query || comboName(c).toLowerCase().includes(query));
                if (combos.length) {
                    listNode.append(h("div.sm-ui-pop-group", { role: "presentation" }, "Combinations"));
                    combos.forEach((c) => {
                        const pop = popOf(c.id);
                        const ok = pop.terms.every((t) => (state.find((x) => x.name === t.marker) || { gated: [] }).gated.length);
                        const usable = ok ? P.usable(pop, refOf(pop)).length : 0;
                        const row = h("div.sm-ui-opt.sm-dva-row" + (set.has(c.id) ? ".is-on" : "") + (ok ? "" : ".is-off"), { role: "option", "aria-selected": String(set.has(c.id)),
                            onclick: () => { if (ok) flip(c.id); } }, window.ScimapUi.mark(), h("span.sm-ui-opt-name", { title: pop.name }, pop.name),
                        h("span.sm-dva-rel", null, pop.ref ? "of " + refName(pop) : ""),
                        usable === P.images.length ? null : h("span.sm-dva-st.is-part", null, ok ? usable + " of " + P.images.length + " images" : "Not gated"),
                        h("span.sm-dva-acts", null,
                            h("button.sm-dva-act", { type: "button", "aria-label": "Edit", "data-tooltip": "Edit", onclick: (e) => { e.stopPropagation(); openBuilder(bar.querySelector(".sm-dva-combine"), c.id); } }, icon("pen", "xs")),
                            h("button.sm-dva-act", { type: "button", "aria-label": "Duplicate", "data-tooltip": "Duplicate", onclick: (e) => {
                                e.stopPropagation();
                                const copy = Object.assign({}, JSON.parse(JSON.stringify(c)), { id: "c:" + Date.now().toString(36), name: comboName(c) + " copy" });
                                st.combos.push(copy); save(); paint();
                            } }, icon("copy", "xs")),
                            h("button.sm-dva-act", { type: "button", "aria-label": "Remove", "data-tooltip": "Remove", onclick: (e) => {
                                e.stopPropagation();
                                st.combos = st.combos.filter((x) => x.id !== c.id);
                                st.combos.forEach((x) => { if (x.ref === c.id) x.ref = null; });
                                st.show = (st.show || []).filter((x) => x !== c.id);
                                save(); paintBar(); draw(); paint();
                            } }, icon("trash", "xs"))));
                        listNode.append(row);
                    });
                }
                const matches = state.filter((x) => !query || x.name.toLowerCase().includes(query));
                if (matches.length) listNode.append(h("div.sm-ui-pop-group", { role: "presentation" }, "Markers"));
                matches.slice(0, LIST_LIMIT).forEach((x) => {
                    const id = "m:" + x.name, ok = x.gated.length > 0;
                    const row = h("div.sm-ui-opt.sm-dva-row" + (set.has(id) && ok ? ".is-on" : "") + (ok ? "" : ".is-off"), { role: "option", "aria-selected": String(set.has(id) && ok),
                        "aria-disabled": ok ? null : "true", onclick: () => { if (ok) flip(id); else { openRow = openRow === x.name ? null : x.name; paint(); } } },
                    window.ScimapUi.mark(), h("span.sm-ui-opt-name", null, x.name), statusOf(x));
                    listNode.append(row);
                    if (openRow === x.name && x.missing.length) listNode.append(detail(x));
                });
                if (matches.length > LIST_LIMIT) listNode.append(h("div.sm-ui-pop-empty", { role: "presentation" }, "First " + LIST_LIMIT + " of " + exact(matches.length) + " · type to narrow"));
                if (!matches.length && !combos.length) listNode.append(h("div.sm-ui-pop-empty", null, "Nothing matches"));
                count.textContent = (st.show || []).length + " shown";
                const need = state.filter((x) => x.missing.length && !x.failed);
                foot.textContent = "";
                foot.hidden = !need.length;
                if (need.length) {
                    const busy = Object.keys(running).length > 0;
                    foot.append(h("span", null, need.length === 1 ? "1 marker misses a gate somewhere." : need.length + " markers miss a gate somewhere."),
                        h("button.sm-btn.sm-btn-sm", { type: "button", disabled: busy ? true : null,
                            "data-tooltip": "Fits a two-group model per image and saves the gate where there is none. Gates already set are kept.",
                            onclick: () => quick(need.map((x) => [x.name, x.missing])) }, icon("wand", "xs"), busy ? "Fitting…" : "Quick GMM for all"));
                }
            }
            paint();
            if (window.ScimapUi.float(anchor, node, { maxHeight: 560, width: 400, reanchor: () => bar.querySelector(".sm-dvd-chip") })) requestAnimationFrame(() => input.focus());
        }

        // -- Combine: the builder -----------------------------------------------------------------------------

        function openBuilder(anchor, editId) {
            const editing = editId ? st.combos.find((c) => c.id === editId) : null;
            const draft = editing ? JSON.parse(JSON.stringify(editing)) : { id: "c:" + Date.now().toString(36), name: "", logic: "and", terms: [], ref: null };
            let query = "";
            const state = () => P.markers();
            const chips = h("div.sm-dva-terms");
            const options = h("div.sm-dva-add-list", { role: "listbox", "aria-label": "Markers to add" });
            const preview = h("p.sm-dva-preview");
            const nameBox = window.ScimapKit.input({ placeholder: "Name", label: "Name of the combination", value: draft.name || "" });
            const add = window.ScimapKit.input({ icon: "search", placeholder: "Add a marker", label: "Add a marker", clearable: true });
            const go = h("button.sm-btn.sm-btn-primary", { type: "button", onclick: () => commit() }, editing ? "Done" : "Add to plot");
            const logic = window.ScimapUi.segmented({ label: "How the markers combine", className: "sm-dva-logic",
                choices: [{ value: "and", label: "AND", tip: "A cell must match every marker" }, { value: "or", label: "OR", tip: "A cell must match at least one marker" }],
                value: draft.logic, onChange: (v) => { draft.logic = v; paint(); } });
            const rel = h("select.sm-dva-select", { "aria-label": "Relative to", onchange: (e) => { draft.ref = e.target.value || null; paint(); } });
            // Asked once there is something to name: what the share is of, and a name of the person's own.
            const more = h("div.sm-dva-more-fields", { hidden: true }, h("label.sm-dva-field", null, h("span", null, "Relative to"), rel),
                h("label.sm-dva-field", null, h("span", null, "Name"), nameBox.node));
            const node = h("div.sm-ui-picker.sm-dva-builder", { role: "dialog", "aria-label": "Combine markers" },
                h("div.sm-ui-pop-head", null, h("strong", null, editing ? "Edit combination" : "Combine markers"),
                    h("button.sm-ui-pop-x", { type: "button", "aria-label": "Close", onclick: () => window.ScimapUi.close(true) }, icon("x", "xs"))),
                h("div.sm-dva-b", null, logic.node, chips, add.node, options,
                    more, preview, h("div.sm-dva-b-foot", null, go)));
            add.input.addEventListener("input", () => { query = add.input.value.trim().toLowerCase(); paintOptions(); });
            add.input.addEventListener("keydown", (e) => {
                if (e.key !== "Enter") return;
                const first = options.querySelector("button:not(:disabled)");
                if (first) first.click();
            });
            nameBox.input.addEventListener("input", () => { draft.name = nameBox.input.value; });
            function commit() {
                if (!draft.terms.length) return;
                draft.name = (nameBox.input.value || "").trim() === autoName(draft) ? "" : (nameBox.input.value || "").trim();
                if (editing) Object.assign(editing, draft); else { st.combos.push(draft); st.show = (st.show || []).concat([draft.id]); }
                // Combinations first in the list, in the order they were made.
                const set = new Set(st.show || []);
                st.show = st.combos.map((c) => c.id).concat(P.markers().map((x) => "m:" + x.name)).filter((x) => set.has(x));
                save(); window.ScimapUi.close(true); paintBar(); draw();
            }
            function paintOptions() {
                options.textContent = "";
                const used = new Set(draft.terms.map((t) => t.marker));
                const all = state().filter((x) => !used.has(x.name) && (!query || x.name.toLowerCase().includes(query)));
                all.slice(0, query ? 40 : 12).forEach((x) => {
                    const ok = x.gated.length > 0;
                    options.append(h("button.sm-dva-opt", { type: "button", role: "option", disabled: ok ? null : true,
                        "data-tooltip": ok ? (x.missing.length ? "Gated in " + x.gated.length + " of " + P.images.length + " images" : null) : "Not gated yet",
                        onclick: () => { draft.terms.push({ marker: x.name, pos: true }); add.input.value = ""; query = ""; paint(); add.input.focus(); } },
                    x.name, x.missing.length && ok ? h("i", null, x.gated.length + "/" + P.images.length) : null));
                });
                if (!query && all.length > 12) options.append(h("span.sm-dva-more", null, "+" + exact(all.length - 12) + " more, type to find"));
                else if (all.length > 40) options.append(h("span.sm-dva-more", null, "First 40 of " + exact(all.length)));
                if (!all.length) options.append(h("span.sm-dva-more", null, query ? "No marker matches" : "Every marker is in the combination"));
            }
            function paint() {
                chips.textContent = "";
                more.hidden = !draft.terms.length;
                if (!draft.terms.length) chips.append(h("span.sm-dva-hint", null, "Pick markers. Click one to switch between + and −."));
                draft.terms.forEach((t, k) => {
                    if (k) chips.append(h("span.sm-dva-join", null, draft.logic));
                    chips.append(h("span.sm-dva-term" + (t.pos ? ".is-pos" : ".is-neg"), null,
                        h("button.sm-dva-term-b", { type: "button", "aria-label": t.marker + (t.pos ? " positive" : " negative") + ". Click to switch.",
                            "data-tooltip": t.pos ? "Positive. Click for negative." : "Negative. Click for positive.",
                            onclick: () => { t.pos = !t.pos; paint(); } }, t.marker, h("b", null, t.pos ? "+" : "−")),
                        h("button.sm-dva-term-x", { type: "button", "aria-label": "Remove " + t.marker, onclick: () => { draft.terms.splice(k, 1); paint(); } }, icon("x", "xs"))));
                });
                rel.textContent = "";
                rel.append(h("option", { value: "" }, "All cells"));
                const inUse = new Set(draft.terms.map((t) => t.marker));
                const others = st.combos.filter((c) => c.id !== draft.id && c.ref !== draft.id);
                if (others.length) rel.append(h("optgroup", { label: "Combinations" }, others.map((c) => h("option", { value: c.id }, comboName(c)))));
                rel.append(h("optgroup", { label: "Positive for" }, state().filter((x) => x.gated.length && !inUse.has(x.name)).map((x) => h("option", { value: "m:" + x.name }, x.name + "+ cells"))));
                rel.value = draft.ref || "";
                if (rel.value !== (draft.ref || "")) { draft.ref = null; rel.value = ""; }
                nameBox.input.placeholder = draft.terms.length ? autoName(draft) : "Name";
                go.disabled = !draft.terms.length;
                preview.textContent = "";
                if (draft.terms.length) {
                    const pop = Object.assign({}, draft, { name: comboName(draft) });
                    const ref = refOf(pop), usable = P.usable(pop, ref);
                    const missing = [pop, ref].filter(Boolean).flatMap((x) => x.terms.map((t) => t.marker)).filter((m) => !P.has(m));
                    if (missing.length) {
                        preview.append(h("span.sm-spin"), " Counting…");
                        P.need(missing).then(() => { if (alive && node.isConnected) paint(); }, () => { preview.textContent = "The cells could not be counted."; });
                        paintOptions();
                        return;
                    }
                    const raw = P.count(pop, ref, null);
                    const pos = usable.reduce((a, im) => a + ((raw[im] && raw[im][""]) || { pos: 0 }).pos, 0);
                    const of = usable.reduce((a, im) => a + ((raw[im] && raw[im][""]) || { ref: 0 }).ref, 0);
                    preview.append(h("b", null, exact(pos)), " of " + exact(of) + " " + (ref ? refName(pop) : "cells") + (of ? " · " + num((pos / of) * 100, 1) + "%" : ""),
                        h("span", null, usable.length === P.images.length ? " · every image" : " · " + usable.length + " of " + P.images.length + " images have every gate"));
                }
                paintOptions();
            }
            paint();
            if (window.ScimapUi.float(anchor, node, { maxHeight: 620, width: 380, reanchor: () => bar.querySelector(".sm-dva-combine") })) requestAnimationFrame(() => add.input.focus());
        }

        // -- Customize and Download ------------------------------------------------------------------------------

        function openCustomize(anchor) {
            const row = (label, control) => h("div.sm-dva-set", null, h("span", null, label), control);
            const seg = (name, choices) => window.ScimapUi.segmented({ label: name, className: "sm-dva-setseg", choices, value: st.opts[name],
                onChange: (v) => { st.opts[name] = v; save(); draw(); } }).node;
            const sw = (name, disabled) => window.ScimapUi.toggle({ on: st.opts[name] && !disabled, disabled, label: name, onChange: (v) => { st.opts[name] = v; save(); draw(); } }).node;
            const size = (name, label) => {
                const box = window.ScimapKit.input({ type: "number", label, value: String(st.opts[name]) });
                box.node.classList.add("sm-dva-size");
                box.input.addEventListener("change", () => { st.opts[name] = Math.max(40, Math.min(400, Number(box.input.value) || 120)); save(); });
                return box.node;
            };
            const label = window.ScimapKit.input({ placeholder: yTitle(shown()[0] || null), label: "Axis label", value: st.opts.ylabel || "" });
            label.input.addEventListener("change", () => { st.opts.ylabel = label.input.value.trim(); save(); draw(); });
            const node = h("div.sm-ui-picker.sm-dva-custom", { role: "dialog", "aria-label": "Customize" },
                h("div.sm-ui-pop-head", null, h("strong", null, "Customize"),
                    h("button.sm-ui-pop-x", { type: "button", "aria-label": "Close", onclick: () => window.ScimapUi.close(true) }, icon("x", "xs"))),
                h("div.sm-dva-sets", null, ...[
                    row("Order", seg("order", [{ value: "data", label: "As in the data" }, { value: "value", label: "By value" }])),
                    row("Colors", seg("colors", [{ value: "groups", label: "Group colors" }, { value: "one", label: "One color" }])),
                    st.kind === "heat" ? row("Heatmap colors", seg("heat", [{ value: "values", label: "Values", tip: "One scale for every square" }, { value: "rows", label: "Each row scaled", tip: "Each population against its own mean: shows where it is high or low, whatever its size" }])) : null,
                    st.kind === "heat" ? null : row("Error bars", seg("err", [{ value: "sd", label: "SD" }, { value: "sem", label: "SEM" }, { value: "none", label: "None" }])),
                    st.kind === "heat" ? null : row("A dot per " + unitOne(), sw("dots")),
                    st.compare && !compareBlock() && st.kind !== "heat" ? row("p values on the plot", sw("pvals")) : null,
                    row("Axis label", label.node),
                    row("Figure size, mm", h("span.sm-dva-sizes", null, size("w", "Width in mm"), "×", size("hgt", "Height in mm")))].filter(Boolean)),
                h("p.sm-dva-setnote", null, "Group colors are the notebook's own. The figure size is the downloaded file's."));
            window.ScimapUi.float(anchor, node, { maxHeight: 560, width: 360, align: "end" });
        }

        function csv(rows) {
            const cell = (v) => (v === null || v === undefined ? "" : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v));
            return rows.map((r) => r.map(cell).join(",")).join("\n") + "\n";
        }
        function valuesCsv() {
            const rows = [["population", "relative_to", "group", (unitOf() || {}).name || "image", "cells", "positive", MEASURES.find((x) => x.value === st.measure).label]];
            shown().map(read).forEach((r) => r.groups.forEach((g) => g.items.forEach((x) => rows.push([r.pop.name, refName(r.pop), g.name, x.image, x.ref, x.pos, x.v === null ? "" : Number(x.v.toFixed(4))]))));
            return csv(rows);
        }
        function statsCsv() {
            const rows = [["population", "comparison", "test", unitWord().replace(/ /g, "_"), "difference", "effect", "effect_measure", "p", "p_adjusted"]];
            compared(shown().map(read)).forEach((c) => rows.push([c.pop, c.label, c.test, c.nAll || c.n, c.diff === null ? "" : Number(c.diff.toFixed(4)),
                c.delta === null ? "" : Number(c.delta.toFixed(3)), c.overall ? "" : c.paired ? "rank-biserial r" : "Cliff's delta", c.p, c.q]));
            return csv(rows);
        }
        function openDownload(anchor) {
            const file = (name, text) => window.ScimapPlots.download(name, new Blob([text], { type: "text/csv" }));
            const picture = async (fmt) => {
                try {
                    const response = await fetch(window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(shared.nbId) + "/dataview/abundance/figure." + fmt),
                        { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(figureSpec()) });
                    if (!response.ok) {
                        let message = "The figure could not be drawn.";
                        try { message = (await response.json()).message || message; } catch (_) { /* not JSON */ }
                        throw new Error(message);
                    }
                    window.ScimapPlots.download("abundance." + fmt, await response.blob());
                } catch (err) { shared.ws.toast(err.message || "The figure could not be drawn."); }
            };
            const items = [{ label: "Abundance, as shown, at journal size", heading: true },
                { label: "PNG, 300 dpi", icon: "download", onSelect: () => picture("png") },
                { label: "PDF", icon: "download", onSelect: () => picture("pdf") },
                { label: "SVG", icon: "download", onSelect: () => picture("svg") },
                { sep: true },
                { label: "Values, one row per " + unitOne() + " (CSV)", icon: "fileTable", onSelect: () => file("abundance-values.csv", valuesCsv()) }];
            if (st.compare && !compareBlock()) items.push({ label: "Group comparison (CSV)", icon: "fileTable", onSelect: () => file("abundance-comparison.csv", statsCsv()) });
            shared.ws.menu(anchor, items);
        }

        // -- comparing groups --------------------------------------------------------------------------------------

        /** The pairs compared among `names` (the groups with images, in order): every pair, each against one group,
         *  or the pairs chosen (`st.pick`: null, {ref}, {pairs: ["a\u0001b"]}). A choice the groups no longer allow
         *  (another Split by) falls back to every pair. Against one group, that group is the second of each pair,
         *  so a difference reads as the other group minus it. */
        const PAIR = "\u0001";
        /** Past this many groups, only the overall test runs until pairs are chosen. */
        const MAX_ALL_GROUPS = 6;
        /** The most pairs "All pairs" tests (25 groups); past it, choose pairs or one group to compare against. */
        const MAX_ALL_PAIRS = 300;
        function allPairs(names) {
            const out = [];
            for (let a = 0; a < names.length; a += 1) for (let b = a + 1; b < names.length; b += 1) out.push([names[a], names[b]]);
            return out;
        }
        function chosenPairs(names) {
            const all = allPairs(names);
            const p = st.pick || (names.length > MAX_ALL_GROUPS ? { none: true } : null);
            if (p && p.ref && names.includes(p.ref)) {
                return { mode: "ref", ref: p.ref, all: all.length, pairs: names.filter((n) => n !== p.ref).map((n) => [n, p.ref]) };
            }
            if (p && p.pairs) {
                const set = new Set(p.pairs);
                const got = all.filter(([a, b]) => set.has(a + PAIR + b) || set.has(b + PAIR + a));
                if (got.length) return { mode: "pick", all: all.length, pairs: got };
            }
            // Past a few groups every pair is hundreds of tests and a heavy correction: the overall test alone,
            // until pairs are asked for. All of them can still be asked for, up to MAX_ALL_PAIRS.
            if ((p && p.none) || all.length > MAX_ALL_PAIRS) return { mode: "none", all: all.length, pairs: [] };
            return { mode: "all", all: all.length, pairs: all };
        }

        /** Group sizes, each while they are few; past that their range, so forty groups read as one line. */
        function sizesText(ns) {
            if (ns.length <= 6) return ns.join(" / ");
            const lo = Math.min(...ns), hi = Math.max(...ns);
            return ns.length + " groups, " + (lo === hi ? lo : lo + "–" + hi) + " each";
        }

        /** Groups of cells (cell types, clusters) share their images: each image gives a value to every group it
         *  has, so the groups are compared within images. Friedman across the groups, on the images that have
         *  every one of them; Wilcoxon signed-rank for a pair, on the images that have both. */
        function pairedRows(r, gs, rows) {
            const at = gs.map((g) => Object.fromEntries(g.items.map((x) => [x.image, x.v])));
            const images = Array.from(new Set(gs.flatMap((g) => g.items.map((x) => x.image))));
            if (gs.length > 2) {
                const full = images.filter((im) => at.every((m) => im in m));
                const f = full.length >= 3 ? friedman(full.map((im) => at.map((m) => m[im]))) : { p: null };
                rows.push({ pop: r.pop.name, label: "Any difference between the " + gs.length + " groups", test: "Friedman", n: units(full.length),
                    diff: null, delta: null, p: f.p, exact: f.exact !== false, overall: true, paired: true,
                    why: full.length >= 3 ? null : "Fewer than 3 " + unitWord() + " have all " + gs.length + " groups: " + full.length });
            }
            const idx = Object.fromEntries(gs.map((g, i) => [g.name, i]));
            chosenPairs(gs.map((g) => g.name)).pairs.forEach(([an, bn]) => {
                const ma = at[idx[an]], mb = at[idx[bn]];
                const both = images.filter((im) => im in ma && im in mb);
                const A = both.map((im) => ma[im]), B = both.map((im) => mb[im]);
                const ok = both.length >= 3;
                const t = ok ? signedRank(A, B) : { p: null };
                rows.push({ pop: r.pop.name, label: an + " vs " + bn, test: "Wilcoxon signed-rank", n: units(both.length),
                    diff: both.length ? median(A.map((x, i) => x - B[i])) : null, delta: ok ? t.r : null, p: t.p, exact: t.exact !== false,
                    least: t.least || null, paired: true, why: ok ? null : "Fewer than 3 " + unitWord() + " have both", pair: [an, bn] });
            });
        }

        /** Rows of the comparison table for the populations read: an overall test past two groups, then each pair. */
        function compared(reads) {
            const rows = [];
            reads.forEach((r) => {
                const gs = r.groups.filter((g) => g.n >= 1);
                if (r.split.level === "cell") { pairedRows(r, gs, rows); return; }
                const vals = (g) => g.items.map((x) => x.v);
                const few = gs.filter((g) => g.n < 3).map((g) => g.name);
                if (gs.length > 2) {
                    const k = few.length ? { p: null } : kruskal(gs.map(vals));
                    rows.push({ pop: r.pop.name, label: "Any difference between the " + gs.length + " groups", test: "Kruskal-Wallis", n: sizesText(gs.map((g) => g.n)), nAll: gs.map((g) => g.n).join(" / "),
                        diff: null, delta: null, p: k.p, exact: k.exact !== false, overall: true, why: few.length ? "Fewer than 3 " + unitWord() + " in " + list(few) : null });
                }
                // Only the pairs chosen are tested, so the correction below counts only them.
                const byName = Object.fromEntries(gs.map((g) => [g.name, g]));
                chosenPairs(gs.map((g) => g.name)).pairs.forEach(([an, bn]) => {
                    const A = vals(byName[an]), B = vals(byName[bn]);
                    const ok = A.length >= 3 && B.length >= 3;
                    const t = ok ? rankSum(A, B) : { p: null };
                    rows.push({ pop: r.pop.name, label: an + " vs " + bn, test: "Wilcoxon rank-sum", n: A.length + " / " + B.length,
                        diff: median(A) - median(B), delta: ok ? cliff(A, B) : null, p: t.p, exact: t.exact !== false, least: t.least || null,
                        why: ok ? null : "Fewer than 3 " + unitWord() + " in a group", pair: [an, bn] });
                });
            });
            // One correction over every overall test, one over every pair tested: what is shown is what was tested.
            const over = rows.filter((x) => x.overall), pairs = rows.filter((x) => !x.overall);
            adjust(over.map((x) => x.p)).forEach((q, i) => { over[i].q = q; });
            adjust(pairs.map((x) => x.p)).forEach((q, i) => { pairs[i].q = q; });
            return rows;
        }

        // -- drawing -------------------------------------------------------------------------------------------------

        const unit = () => (st.measure === "count" ? "" : "%");
        const yTitle = (pop) => st.opts.ylabel || (st.measure === "count" ? "Cells" : "% " + (st.measure === "neg" ? "negative" : "positive") + " of " + (pop ? refName(pop) : "the reference"));
        const errOf = (g) => (st.opts.err === "none" || g.n < 2 || g.sd === null ? 0 : st.opts.err === "sem" ? g.sd / Math.sqrt(g.n) : g.sd);
        const esc = (t) => String(t).replace(/&/g, "&amp;").replace(/</g, "&lt;");
        const CHAR = 6.3;   // px a letter of the plot's type takes, near enough to give a label its room

        /** A name over several lines, broken at its spaces and underscores: a long one wraps, it is never cut. */
        function wrap(name, width) {
            const lines = [];
            let cur = "";
            String(name).split(/(?<=[ _])/).forEach((part) => {
                if (cur && (cur + part).trimEnd().length > width) { lines.push(cur.trimEnd()); cur = part; } else cur += part;
            });
            if (cur.trim()) lines.push(cur.trimEnd());
            return lines.length ? lines : [String(name)];
        }
        /** The width a plot gets, known before it is on the page (the cards sit side by side when there is room). */
        function plotWidth(cards) {
            const w = out.clientWidth || 1100;
            const cols = cards ? Math.max(1, Math.floor((w + 16) / 536)) : 1;
            return Math.max(240, (w - 16 * (cols - 1)) / cols - 30);
        }
        const baseLayout = (height) => {
            const font = { family: "Inter, system-ui, sans-serif", size: 11, color: "#475467" };
            const axis = { gridcolor: "#eef0f4", zerolinecolor: "#e4e7ee", linecolor: "#d0d5dd", tickfont: font, automargin: true };
            return { margin: { l: 56, r: 12, t: 12, b: 44 }, height, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)", font, hovermode: "closest",
                showlegend: false, legend: { orientation: "h", x: 0, xanchor: "left", y: 1, yanchor: "bottom", font },
                xaxis: Object.assign({}, axis, { zeroline: false, showgrid: false }), yaxis: Object.assign({}, axis, { rangemode: st.opts.zero ? "tozero" : "normal" }), annotations: [], shapes: [] };
        };
        /** A name cut to `n` letters in its middle: the end that tells images apart (…core_289) stays. */
        function cut(name, n) {
            const t = String(name);
            if (t.length <= n) return t;
            const a = Math.ceil((n - 1) * 0.55);
            return t.slice(0, a) + "…" + t.slice(t.length - (n - 1 - a));
        }
        /** The labels along x: each on as many lines as it needs under its own group; slanted once they are too many.
         *  Slanted, a label gets the lines its slot has room for, else one line cut in its middle; past a slot of
         *  20 px every k-th name is shown and the axis says so. Every name stays whole in the hover. */
        function xLabels(layout, cats, width) {
            const slot = (width - 70) / cats.length;
            const fit = Math.floor(slot / CHAR) - 1, room = Math.max(4, fit);
            const lines = cats.map((c) => wrap(c, room));
            const deep = Math.max(...lines.map((l) => l.length));
            // Level while every name has its room on one line; else wrapped under its group, or slanted when they are many.
            const slant = !cats.every((c) => c.length <= fit) && (cats.length > 8 || deep > 3 || lines.some((l) => l.some((x) => x.length > room + 1)));
            if (!slant) {
                Object.assign(layout.xaxis, { tickmode: "array", tickvals: cats.map((_, i) => i), ticktext: lines.map((l) => l.map(esc).join("<br>")), tickangle: 0 });
                layout.height += (deep - 1) * 14;
                return;
            }
            const step = Math.max(1, Math.ceil(20 / slot));
            // Slanted at 40°, adjacent labels sit slot·sin 40° apart: 13 px a line.
            const most = Math.max(1, Math.min(3, Math.floor((slot * step * 0.64) / 13)));
            const shown = cats.map((c, i) => {
                if (i % step) return [];
                const l = wrap(c, 26);
                return l.length <= most ? l.map((x) => cut(x, 30)) : [cut(c, 30)];
            });
            Object.assign(layout.xaxis, { tickmode: "array", tickvals: cats.map((_, i) => i), ticktext: shown.map((l) => l.map(esc).join("<br>")), tickangle: -40 });
            if (step > 1) {
                const nth = step === 2 ? "other" : step + (step % 10 === 3 && step % 100 !== 13 ? "rd" : step % 10 === 2 && step % 100 !== 12 ? "nd" : "th");
                layout.xaxis.title = { text: cats.length + " names, every " + nth + " shown · hover for each", font: { size: 10, color: "#98a2b3" }, standoff: 6 };
            }
            // The plot keeps its own height: what the labels need is added under it.
            const longest = Math.max(1, ...shown.flat().map((x) => x.length));
            layout.height += Math.min(120, Math.round(longest * CHAR * 0.64)) + (step > 1 ? 16 : 0);
        }
        /** The axis title, wrapped to the axis it runs along. */
        function yLabel(layout, text) {
            const lines = wrap(text, Math.max(14, Math.floor((layout.height - 90) / CHAR)));
            layout.yaxis.title = { text: lines.map(esc).join("<br>"), font: layout.font, standoff: 8 };
            layout.margin.l = 56 + (lines.length - 1) * 15;
        }

        /** Bars, dots or boxes for categories along x and series within each: `slot(ci, si)` is a counted group. */
        function grouped(cats, sers, slot, colorOf, height, plotW) {
            const layout = baseLayout(height);
            const data = [];
            const nS = sers.length, width = 0.8 / nS;
            const x0 = (ci, si) => ci - 0.4 + width * (si + 0.5);
            const kind = st.kind;
            const tops = {};   // "ci:si" -> the highest thing drawn there
            sers.forEach((s, si) => {
                const gs = cats.map((_, ci) => slot(ci, si));
                const xs = cats.map((_, ci) => x0(ci, si));
                const colors = cats.map((_, ci) => colorOf(ci, si));
                const hover = cats.map((c, ci) => (nS > 1 ? esc(s) + " · " : "") + esc(c) + (gs[ci] && gs[ci].n > 1 ? "<br>" + st.opts.center + " of " + units(gs[ci].n) : ""));
                gs.forEach((g, ci) => {
                    if (!g || !g.n) return;
                    tops[ci + ":" + si] = Math.max(g.max, kind === "bar" ? (g.center || 0) + errOf(g) : g.max);
                });
                if (kind === "bar") {
                    data.push({ type: "bar", x: xs, y: gs.map((g) => (g ? g.center : null)), width: width * (nS > 1 ? 0.86 : cats.length < 6 ? 0.62 : 0.8), name: s, legendgroup: s, showlegend: nS > 1,
                        marker: { color: colors, opacity: 0.88, line: { width: 0 } }, customdata: cats.map((_, ci) => [ci, si]), text: hover, textposition: "none",
                        error_y: { type: "data", symmetric: false, array: gs.map((g) => (g ? errOf(g) : 0)),
                            // A share of cells cannot go under zero: the lower arm stops there.
                            arrayminus: gs.map((g) => (g ? Math.min(errOf(g), Math.max(0, g.center || 0)) : 0)), visible: st.opts.err !== "none" && gs.some((g) => g && errOf(g) > 0), color: "#344054", thickness: 1.2, width: 3 },
                        hovertemplate: "%{text}<br><b>%{y:.3g}" + unit() + "</b><extra></extra>" });
                } else if (kind === "box") {
                    gs.forEach((g, ci) => {
                        if (!g || !g.n) return;
                        data.push({ type: "box", x: g.items.map(() => xs[ci]), y: g.items.map((x) => x.v), width: width * 0.7, name: s, legendgroup: s, showlegend: nS > 1 && ci === 0,
                            boxpoints: st.opts.dots ? "all" : false, jitter: 0.45, pointpos: 0, marker: { color: colors[ci], size: 5 }, line: { color: colors[ci], width: 1.4 },
                            fillcolor: colors[ci] + "33", meta: [ci, si], text: g.items.map((x) => x.image), hovertemplate: "%{text}: %{y:.3g}" + unit() + "<extra>" + hover[ci].split("<br>")[0] + "</extra>" });
                    });
                } else {
                    // Dot: one dot per image, a line at the median.
                    gs.forEach((g, ci) => {
                        if (!g || g.median === null) return;
                        layout.shapes.push({ type: "line", x0: xs[ci] - width * 0.32, x1: xs[ci] + width * 0.32, y0: g.median, y1: g.median, line: { color: "#1d2939", width: 2 } });
                    });
                }
                if (kind === "dot" || (kind === "bar" && st.opts.dots)) {
                    const px = [], py = [], pt = [], pc = [], cd = [];
                    gs.forEach((g, ci) => {
                        if (!g || (kind === "bar" && g.n < 2)) return;
                        g.items.forEach((x, k) => {
                            px.push(xs[ci] + (g.n > 1 ? (k / (g.n - 1) - 0.5) * width * 0.5 : 0)); py.push(x.v); pt.push(x.image); cd.push([ci, si]);
                            pc.push(colors[ci]);
                        });
                    });
                    data.push({ type: "scatter", mode: "markers", x: px, y: py, text: pt, customdata: cd, name: s, legendgroup: s, showlegend: kind === "dot" && nS > 1,
                        marker: kind === "dot" ? { color: pc, size: 8, opacity: 0.9, line: { color: "#fff", width: 1 } } : { color: "#fff", size: 5.5, line: { color: "#1d2939", width: 1.1 } },
                        hovertemplate: "%{text}: <b>%{y:.3g}" + unit() + "</b><extra></extra>" });
                }
                // No gate anywhere in the group: said, never a zero. Too thin a slot for the words: the note over
                // the plots names those images.
                const roomy = ((plotW - 70) / cats.length) * width >= 12;
                gs.forEach((g, ci) => {
                    if (!roomy || (g && g.n)) return;
                    layout.annotations.push({ x: xs[ci], y: 0, yref: "paper", yanchor: "bottom", text: "no gate", textangle: -90, showarrow: false, font: { size: 10, color: "#98a2b3" } });
                });
            });
            layout.xaxis.range = [-0.6, cats.length - 0.4];
            xLabels(layout, cats, plotW);
            layout.showlegend = nS > 1;
            if (nS > 1) {
                // The legend sits over the plot, on as many rows as its names need: the plot starts under it.
                const widths = sers.map((s) => s.length * CHAR + 46), room = plotW - 70;
                const rows = widths.reduce((a, b) => a + b, 0) <= room ? 1 : Math.ceil(nS / Math.max(1, Math.floor(room / Math.max(...widths))));
                layout.margin.t = 10 + rows * 21;
                layout.height += (rows - 1) * 21;
            }
            layout.barmode = "overlay";
            return { data, layout, x0, tops, top: Math.max(0, ...Object.values(tops)), plotW, cats: cats.length };
        }

        // -- p values on the plot: a bracket over the two groups compared --

        const pText = (p) => "p<sub>adj</sub> " + (p.startsWith("<") ? "&lt; " + p.slice(1) : "= " + p);
        /** The pairs of a population to draw: those chosen, all of them; with every pair, all up to three groups
         *  and past that the ones that differ. */
        // With every pair tested, past this many that differ the plot draws none (a wall of brackets hides the
        // data): the control says how many differ, the table lists them, chosen pairs are always drawn.
        const MAX_BRACKETS = 6;
        function differOf(r) { return cmp.filter((c) => c.pop === r.pop.name && c.pair && c.q !== null && c.q !== undefined && c.q < 0.05).length; }
        function pairsOf(r) {
            if (!st.compare || !st.opts.pvals || compareBlock()) return [];
            const names = r.groups.filter((g) => g.n).map((g) => g.name);
            const every = names.length <= 3 || chosenPairs(names).mode !== "all";
            if (!every && differOf(r) > MAX_BRACKETS) return [];
            return cmp.filter((c) => c.pop === r.pop.name && c.pair && c.q !== null && c.q !== undefined && (every || c.q < 0.05))
                .map((c) => ({ a: c.pair[0], b: c.pair[1], p: pv(c.q), sig: c.q < 0.05 }));
        }
        /** Between a card's title and its plot, while groups are compared: what the statistics are. On the left,
         *  which pairs are tested (past two groups); on the right, the test across all of them. Its own row, so
         *  nothing sits over the plot or its brackets; every card of a comparison has it, so a row of cards stays level. */
        function statRow(control, overall) {
            const unit = unitControl();
            if (!st.compare || !st.opts.pvals || compareBlock() || (!unit && !control && !overall && !cmp.some((c) => c.overall))) return null;
            const right = overall ? h("span.sm-dva-stat-all" + (overall.q < 0.05 ? ".is-sig" : ""), { "data-tooltip": overall.test + " across every group, adjusted across the populations shown" },
                overall.test + " ", h("i", null, "p"), h("sub", null, "adj"), " " + (pv(overall.q).startsWith("<") ? "< " + pv(overall.q).slice(1) : "= " + pv(overall.q))) : null;
            return h("div.sm-dva-statrow", null, h("span.sm-dva-stat-k", null, "Statistics"), unit, control, h("span.sm-spacer"), right);
        }
        /** Which unit counts once, when the data has a column that groups images (a patient): quiet, as the pairs
         *  control, and marked when images of one patient are counted as if independent. */
        function unitControl() {
            const choices = unitChoices();
            if (!st.compare || !choices.length) return null;
            const u = unitOf();
            const named = choices.find((c) => c.name === P.replicate) || choices[0];
            const warn = !u;
            const label = "Each " + unitOne(u) + " once";
            const tip = u ? "Each " + unitOne(u) + "'s images are taken together, so images of one " + unitOne(u) + " are not counted as independent."
                : "Images of one " + unitOne(named) + " are not independent: counting each image once makes the p values too small. Choose " + named.name + ".";
            return h("button.sm-dva-pairs" + (warn ? ".is-warn" : ""), { type: "button", "data-tooltip": tip, "aria-label": "Counted once: " + label,
                onclick: (e) => window.ScimapUi.pickList(e.currentTarget, { title: "Counted once", noun: "choices", search: false, wrap: true,
                    items: [{ value: IMAGE, label: "Each image" }].concat(choices.map((c) => ({ value: c.name, label: "Each " + unitOne(c) + (c.name === P.replicate ? " (the notebook's unit)" : "") }))),
                    value: u ? u.name : IMAGE, onChange: (v) => { st.unit = v; save(); draw(); } }) },
                warn ? icon("warning", "xs") : null, h("span", null, label), icon("chevD", "xs"));
        }
        /** Top left of a plot, opposite the overall test, quiet: which pairs are compared, past two groups.
         *  One choice for every plot, since every plot splits by the same groups. */
        function pairControl(names, differ) {
            if (!st.compare || !st.opts.pvals || compareBlock() || names.length < 3) return null;
            const c = chosenPairs(names);
            const many = c.mode === "all" && names.length > 3 && differ > MAX_BRACKETS;
            const label = c.mode === "ref" ? "Each vs " + c.ref
                : c.mode === "none" ? "Overall only · choose pairs"
                : c.mode === "pick" ? c.pairs.length + " of " + c.all + " pairs"
                : "All " + c.all + " pairs" + (many ? " · " + differ + " differ" : "");
            const tip = (many ? "Too many pairs differ to draw them all: the table lists them. Choose pairs to see them on the plot. "
                : c.mode === "all" && names.length > 3 ? "Every pair is tested; brackets show the pairs that differ. " : "")
                + "Choose the pairs to test: fewer tests, less correction for multiple testing. Applies to every plot.";
            // A long group name is cut on the plot, never hidden: the whole of it opens the tip.
            return h("button.sm-dva-pairs", { type: "button", "data-tooltip": "Compared: " + label + ". " + tip, "aria-label": "Pairs compared: " + label,
                onclick: (e) => openPairs(e.currentTarget, names) }, h("span", null, label), icon("chevD", "xs"));
        }
        function openPairs(anchor, names) {
            const c = chosenPairs(names);
            const apply = (pick) => { st.pick = pick; save(); draw(); };
            // As wide as the longest name needs, within reason; past that a name is cut and its row's tip has it.
            const widthOf = (labels) => Math.round(Math.min(460, Math.max(280, 70 + 6.6 * Math.max(...labels.map((l) => l.length)))));
            const items = [{ value: "none", label: "Overall test only" }]
                .concat(c.all <= MAX_ALL_PAIRS ? [{ value: "all", label: "All " + c.all + " pairs" + (c.all > 15 ? " (a heavy correction)" : "") }] : [])
                .concat(names.map((n) => ({ value: "ref" + PAIR + n, label: "Each vs " + n })),
                    // Pairs already chosen: a row of their own, so "Choose pairs…" always opens the list again.
                    c.mode === "pick" ? [{ value: "pick", label: "Chosen: " + c.pairs.length + " of " + c.all + " pairs" }] : [],
                    [{ value: "choose", label: "Choose pairs…" }]);
            window.ScimapUi.pickList(anchor, { title: "Pairs compared", noun: "choices", search: items.length > 8, wrap: true, width: widthOf(items.map((it) => it.label)),
                items, value: c.mode === "ref" ? "ref" + PAIR + c.ref : c.mode,
                onChange: (v) => {
                    if (v === "none") apply(names.length > MAX_ALL_GROUPS ? null : { none: true });
                    else if (v === "all") apply(names.length > MAX_ALL_GROUPS ? { all: true } : null);
                    else if (v.startsWith("ref" + PAIR)) apply({ ref: v.slice(4) });
                    else if (v === "choose") {
                        // The pairs one by one, in the same place, in the list's own order (each vs one group reads "B vs A").
                        const keys = c.pairs.map(([a, b]) => (names.indexOf(a) < names.indexOf(b) ? a + PAIR + b : b + PAIR + a));
                        const pairs = allPairs(names).map(([a, b]) => ({ value: a + PAIR + b, label: a + " vs " + b }));
                        setTimeout(() => window.ScimapUi.pickList(anchor, { title: "Choose pairs", noun: "pairs", multiple: true, wrap: true,
                            width: widthOf(pairs.map((it) => it.label)), items: pairs, value: c.mode === "all" ? null : keys,
                            onChange: (values, every) => apply(every ? (names.length > MAX_ALL_GROUPS ? { all: true } : null) : values.length ? { pairs: values } : { none: true }) }), 0);
                    }
                } });
        }
        const overallOf = (r) => {
            const o = st.compare && st.opts.pvals ? cmp.find((c) => c.pop === r.pop.name && c.overall) : null;
            return o && o.q !== null && o.q !== undefined ? o : null;
        };
        /** Brackets with their p value, the short ones lowest, none through another or through a label;
         *  `clusters`: [{base, pairs: [{xa, xb, p, sig}]}], one per set of groups compared with each other. */
        function brackets(fig, clusters) {
            if (!clusters.some((c) => c.pairs.length)) return;
            const span = fig.top || 1, step = span * 0.13, pad = span * 0.06, tick = span * 0.025;
            const perUnit = (fig.plotW - 70) / (fig.cats + 0.2);
            let roof = span;
            clusters.forEach((c) => {
                const placed = [];
                c.pairs.slice().sort((a, b) => Math.abs(a.xb - a.xa) - Math.abs(b.xb - b.xa)).forEach((p) => {
                    const inset = Math.abs(p.xb - p.xa) * 0.04;
                    const lo = Math.min(p.xa, p.xb) + inset, hi = Math.max(p.xa, p.xb) - inset, mid = (lo + hi) / 2;
                    // The room it takes: its own span, or its label's where that is wider.
                    const half = Math.max((hi - lo) / 2, ((p.p.length + 7) * CHAR * 0.5) / perUnit);
                    let level = 0;
                    while (placed.some((q) => q.level === level && mid - half < q.hi && q.lo < mid + half)) level += 1;
                    placed.push({ level, lo: mid - half, hi: mid + half });
                    const y = c.base + pad + level * step;
                    fig.layout.shapes.push({ type: "path", path: "M" + lo + "," + (y - tick) + "L" + lo + "," + y + "L" + hi + "," + y + "L" + hi + "," + (y - tick), line: { color: "#667085", width: 1 } });
                    fig.layout.annotations.push({ x: mid, y, yanchor: "bottom", showarrow: false, text: pText(p.p), font: { size: 10.5, color: p.sig ? "#1d2939" : "#667085" } });
                    roof = Math.max(roof, y + step * 0.8);
                });
            });
            Object.assign(fig.layout.yaxis, { range: [0, roof * 1.02], autorange: false });
        }

        let pops = [];   // what the last draw read
        let cmp = [];

        /** The markers and the cell column the shown populations read, fetched before anything is counted. */
        function needed() {
            const markers = [];
            shown().forEach((pop) => [pop, refOf(pop)].forEach((x) => { if (x) x.terms.forEach((t) => markers.push(t.marker)); }));
            const s = splitOf();
            return { markers, columns: s.level === "cell" ? [s.value] : [] };
        }
        let drawTicket = 0;
        async function draw() {
            if (!P.ready) return;
            if (!alive) return;
            const ticket = ++drawTicket;
            if (P.anyGate()) {
                if (st.show === null) { firstShow(); save(); paintBar(); }
                const want = needed();
                const slow = setTimeout(() => { if (ticket === drawTicket) out.classList.add("is-busy"); }, 150);
                try {
                    await P.need(want.markers, want.columns);
                } catch (err) {
                    if (alive && ticket === drawTicket) { out.innerHTML = ""; out.append(h("div.sm-dva-empty", null, h("h3", null, "The cells could not be read"), h("p", null, (err && err.message) || String(err)))); }
                    return;
                } finally {
                    clearTimeout(slow);
                    out.classList.remove("is-busy");
                }
                if (!alive || ticket !== drawTicket) return;   // a newer draw took over
            }
            if (st.kind === "tissue" && P.anyGate() && shown().length) { drawTissue(); return; }
            if (viewer) { viewer.embed.destroy(); viewer = null; }
            out.classList.remove("is-tissue");
            if (window.Plotly) out.querySelectorAll(".sm-dvd-plot").forEach((d) => { try { window.Plotly.purge(d); } catch (_) { /* gone */ } });
            out.innerHTML = "";
            out.classList.remove("is-two");
            if (!P.anyGate()) { out.append(emptyState()); return; }
            if (st.show === null) { firstShow(); save(); paintBar(); }
            pops = shown().map(read);
            if (!pops.length) { out.append(h("p.sm-dvd-empty", null, "Choose a marker or a combination to show.")); return; }
            const Plotly = await window.ScimapFigures.plotly();
            if (!alive || ticket !== drawTicket) return;
            const can = st.compare && !compareBlock();
            cmp = can ? compared(pops) : [];
            out.append(note());
            const kind = splitOf().level === "image" && (st.kind === "box" || st.kind === "dot") ? "bar" : st.kind;
            const was = st.kind; st.kind = kind;
            if (kind === "heat") out.append(heatPanel(Plotly));
            else if (st.one && pops.length > 1) out.append(onePanel(Plotly));
            else { out.classList.toggle("is-two", pops.length > 1); pops.forEach((r) => out.append(panel(r, Plotly))); }
            st.kind = was;
            if (can) out.append(comparePanel());
            drawnAt = out.clientWidth;
        }
        // Labels are fitted to the width the plots have: fitted again when that changes.
        let drawnAt = 0, refit = null;
        const watcher = typeof ResizeObserver === "function" ? new ResizeObserver(() => {
            if (!alive || st.kind === "tissue" || !drawnAt || Math.abs(out.clientWidth - drawnAt) < 48) return;
            clearTimeout(refit);
            refit = setTimeout(() => { if (alive && out.clientWidth) draw(); }, 180);
        }) : null;
        if (watcher) watcher.observe(out);

        function note() {
            const s = splitOf();
            const lead = st.measure === "count" ? "Cells above each gate" : "Share of cells " + (st.measure === "neg" ? "below" : "above") + " each gate";
            const how = s.level === "image" ? ", image by image." : s.level === "cell" ? " within each group of cells; one value per " + unitOne() + "." : "; one value per " + unitOne() + ".";
            const left = pops.filter((r) => r.left.length).map((r) => r.pop.name + " (" + list(r.left, 3) + ")");
            return h("p.sm-dvd-note", null, lead + how + " Click a bar to see its cells in the tissue.",
                left.length ? h("span.sm-dva-left", null, " ", icon("info", "xs"), " No gate, so left out (never counted as zero): " + left.join("; ") + ".") : null);
        }

        function emptyState() {
            return h("div.sm-dva-empty", null, h("span.sm-dva-empty-ic", null, icon("grouped")),
                h("h3", null, "Nothing is gated yet"),
                h("p", null, "Abundance counts the cells above each marker's gate. Gate one marker to begin."),
                h("div.sm-dva-empty-acts", null,
                    h("button.sm-btn.sm-btn-primary", { type: "button", onclick: (e) => openShow(e.currentTarget) }, icon("wand", "xs"), "Quick GMM…"),
                    h("button.sm-btn", { type: "button", onclick: () => shared.ws.openViewer({ tool: "gating" }) }, "Open gating")));
        }

        function subOf(r) {
            const n = r.usable.length, all = P.images.length;
            return MEASURES.find((x) => x.value === st.measure).label + (st.measure === "count" ? "" : " · of " + refName(r.pop)) + " · " + (n === all ? all + " images" : n + " of " + all + " images");
        }

        function plotInto(plot, fig, Plotly, onPoint) {
            plot.style.minHeight = fig.layout.height + "px";
            requestAnimationFrame(() => {
                if (!plot.isConnected) return;
                Plotly.newPlot(plot, fig.data, fig.layout, { displaylogo: false, displayModeBar: false, responsive: true }).then(() => {
                    plot.on("plotly_click", (ev) => {
                        const pt = ev && ev.points && ev.points[0];
                        if (!pt) return;
                        const at = pt.customdata || (pt.data && pt.data.meta) || null;
                        if (at) onPoint(at[0], at[1]);
                    });
                });
            });
        }

        // -- Tissue: the map, coloured by what the plots show ----------------------------------------------------------

        // The map's Color by lists Labels, Samples and metadata, and Markers; this adds a group of its own, first:
        // the populations shown here. Each colours its cells with its colour in the plots, the other cells grey,
        // and an image that misses a gate as "no value", never as negative.
        const EXTRA = "abundance:";
        const popLabel = (p) => p.name + (p.marker ? "+" : "");
        // A population's colour: the one given to it on the map (kept, and used in its plots too), else its place's.
        const colorOfPop = (id) => (st.colors && st.colors[id]) || FALLBACK[Math.max(0, shown().findIndex((p) => p.id === id)) % FALLBACK.length];
        const GREYS = [null, "#aeb6c4", "#e4e7ec"];
        const extraColors = {
            title: "Abundance",
            items: () => shown().map((p) => ({ value: EXTRA + p.id, label: popLabel(p) })),
            owns: (column) => String(column || "").startsWith(EXTRA),
            read: async (column) => {
                const pop = popOf(String(column).slice(EXTRA.length)) || shown()[0];
                const ref = refOf(pop), m = P.membership(pop, ref);
                // The legend's title carries the name, however long; its rows stay short.
                const categories = [pop.marker ? pop.name + "+" : "These cells", ref ? "Other " + refName(pop) : pop.marker ? pop.name + "−" : "Other cells"].concat(ref ? ["Not " + refName(pop)] : []);
                return { meta: { kind: "category", column, title: popLabel(pop), missingLabel: "No gate", categories, colors: [colorOfPop(pop.id), (st.greys || [])[1] || GREYS[1], (st.greys || [])[2] || GREYS[2]].slice(0, categories.length),
                    counts: m.counts, missing: m.missing, n: m.values.length }, arrays: { values: m.values } };
            },
            // A colour changed in the map's legend: the population's own everywhere, the greys for every population.
            recolor: (column, code, hex) => {
                if (code === 0) st.colors = Object.assign({}, st.colors, { [String(column).slice(EXTRA.length)]: hex });
                else { st.greys = (st.greys || []).slice(); st.greys[code] = hex; }
                save();
            },
        };
        /** To the image viewer on a cell, as the Spatial tab goes (scimapDataSpatial.js). */
        function openInViewer(cell) {
            const ws = shared.ws, context = ws.view.notebook.context || {};
            const project = cell.project || (context.kind === "dataset" ? cell.image : (context.projects || [])[0]);
            if (!project) return;
            if (ws.askImageFirst && ws.askImageFirst(project)) return;
            if (Number.isFinite(cell.x) && Number.isFinite(cell.y)) {
                try { sessionStorage.setItem(FOCUS_KEY, JSON.stringify({ project, x: cell.x, y: cell.y, width: 200, t: Date.now() })); } catch (_) { /* private mode */ }
            }
            ws.leaveReturn();
            ws.go(ws.viewerHref(project));
        }
        /** What the map is coloured by now: the person's choice while it stands, else the first population shown. */
        function tissueNow() {
            const list = shown(), want = st.tissue || {};
            const mine = extraColors.owns(want.color);
            const color = mine ? (list.some((p) => EXTRA + p.id === want.color) ? want.color : list.length ? EXTRA + list[0].id : null) : want.color || (list.length ? EXTRA + list[0].id : null);
            const pop = mine || !want.color ? popOf(String(color || "").slice(EXTRA.length)) : null;
            const images = pop ? P.usable(pop, refOf(pop)) : P.images.map((i) => i.name);
            const picked = window.ScimapImagePick && window.ScimapImagePick.get ? window.ScimapImagePick.get() : null;
            const image = [want.image, picked].find((i) => i && P.images.some((x) => x.name === i)) || images[0] || P.images[0].name;
            return { color, pop, images, image };
        }

        function drawTissue(fromMap) {
            const t = tissueNow();
            if (window.Plotly) out.querySelectorAll(".sm-dvd-plot").forEach((d) => { try { window.Plotly.purge(d); } catch (_) { /* gone */ } });
            if (!t.color || !window.ScimapEmbed) { out.innerHTML = ""; out.append(h("p.sm-dvd-empty", null, "Choose a marker or a combination to show.")); return; }
            let said;
            if (t.pop) {
                const here = (P.count(t.pop, refOf(t.pop), null)[t.image] || {})[""] || null;
                said = here ? [h("b", null, popLabel(t.pop)), " in " + t.image + ": ", h("b", null, exact(here.pos)), " of " + exact(here.ref) + " " + refName(t.pop) + (here.ref ? " · " + pct((here.pos / here.ref) * 100) + "%" : "") + "."]
                    : [h("b", null, popLabel(t.pop)), " has no gate in " + t.image + ", so its cells are not colored there. It has one in " + list(t.images, 4) + "."];
            } else said = ["Colored by " + t.color + "."];
            const line = h("p.sm-dvd-note.sm-dva-tissue-note", null, ...said, h("span.sm-dva-left", null, " Color by lists everything shown in the plots, under Abundance."));
            if (!viewer || !out.classList.contains("is-tissue")) {
                out.innerHTML = "";
                out.classList.remove("is-two");
                out.classList.add("is-tissue");
                if (viewer) viewer.embed.destroy();
                // The same map as the Spatial tab's, with the same things kept: point size, opacity, colour map,
                // cells alone or over the image, the selection shared with the sheet, a cell opened in the viewer.
                const keep = (patch) => { st.tissue = Object.assign({}, st.tissue, patch); save(); };
                const scatter = { key: "spatial", image: t.image, color: t.color, points: (st.tissue || {}).points || 1 };
                if ((st.tissue || {}).opacity) scatter.opacity = st.tissue.opacity;
                if ((st.tissue || {}).cmap) scatter.cmap = st.tissue.cmap;
                // Cells as dots, outlines or fills, and image or cells alone: kept as set on the map's bottom bar.
                const look = {};
                if ((st.tissue || {}).mask) look.mask = st.tissue.mask;
                if ((st.tissue || {}).show) look.show = st.tissue.show;
                if ((st.tissue || {}).mode === "overlay") scatter.overlay = look; else scatter.overlay_off = look;
                viewer = { embed: window.ScimapEmbed.create({ notebookId: shared.nbId, dataId: shared.dataId, theme: "light", readOnly: true, outlines: true, inspect: true, dock: true,
                    scatter, imageToggle: true, countImage: true, extraColors,
                    // The map's own Color by: kept, and said over the map.
                    onColor: (column) => { if ((st.tissue || {}).color === column) return; keep({ color: column, image: tissueNow().image }); drawTissue(true); },
                    onPoints: (points) => keep({ points }), onOpacity: (opacity) => keep({ opacity }), onCmap: (cmap) => keep({ cmap }),
                    onImageMode: (mode) => keep({ mode }),
                    onOverlay: (key, value) => { if (key === "mask" || key === "show") keep({ [key]: value }); },
                    onSelection: (sel) => { if (sel && sel.changed) shared.setSelection(sel.count ? { rows: sel.rows, count: sel.count } : null); },
                    onOpenInViewer: (cell) => openInViewer(cell) }) };
                shared.clearSelection = () => { if (viewer) viewer.embed.clear(); shared.setSelection(null); };
                out.append(line, h("div.sm-dvs.sm-dva-tissue", null, viewer.embed.root));
                requestAnimationFrame(() => { if (viewer) viewer.embed.resize(); });
                return;
            }
            out.firstChild.replaceWith(line);
            // What is shown may have changed (a combination added or edited): listed again, and drawn again.
            if (!fromMap) viewer.embed.refreshColors();
            const now = viewer.embed.scatter || {};
            if (now.image !== t.image || now.color !== t.color) viewer.embed.setScatter(Object.assign({}, now, { image: t.image, color: t.color }));
        }
        // The image list on the map is the notebook's own (ScimapImagePick): the map follows it.
        const unwatch = window.ScimapImagePick && window.ScimapImagePick.watch ? window.ScimapImagePick.watch(() => {
            if (!alive || !viewer || st.kind !== "tissue") return;
            const image = window.ScimapImagePick.get();
            if (!image || image === (viewer.embed.scatter || {}).image) return;
            st.tissue = Object.assign({}, st.tissue, { image });
            save(); drawTissue();
        }) : null;

        /** One click on a bar, a dot or a square: to the Tissue kind, coloured by that population, on that image. */
        function toTissue(r, g) {
            if (!g || !g.n) return;
            st.kind = "tissue";
            st.tissue = Object.assign({}, st.tissue, { color: EXTRA + r.pop.id, image: (g.items[0].images || [g.items[0].image])[0] });
            save(); paintBar(); draw();
        }

        function panel(r, Plotly) {
            const plot = h("div.sm-dvd-plot", { "data-name": r.pop.name });
            const own = colorOfPop(r.pop.id);
            // An image is not a group to tell apart by colour: one colour per population there.
            if (st.opts.colors === "one" || r.split.level === "image" || r.split.level === "none") r.groups.forEach((g) => { g.color = own; });
            const fig = grouped(r.groups.map((g) => g.name), [r.pop.name], (ci) => r.groups[ci], (ci) => r.groups[ci].color, 290, plotWidth(pops.length > 1));
            yLabel(fig.layout, yTitle(r.pop));
            const at = Object.fromEntries(r.groups.map((g, ci) => [g.name, ci]));
            brackets(fig, [{ base: fig.top, pairs: pairsOf(r).map((p) => Object.assign({ xa: at[p.a], xb: at[p.b] }, p)) }]);
            plotInto(plot, fig, Plotly, (ci) => toTissue(r, r.groups[ci]));
            return h("section.sm-dvd-panel", null,
                h("header.sm-dvd-panel-head", null, h("h3", null, r.pop.name), h("span.sm-dvd-panel-sub", null, subOf(r))),
                statRow(pairControl(r.groups.filter((g) => g.n).map((g) => g.name), differOf(r)), overallOf(r)), plot, summary([r]));
        }

        function onePanel(Plotly) {
            const plot = h("div.sm-dvd-plot", { "data-name": "all" });
            const byImage = pops[0].split.level === "image";
            const names = pops[0].groups.map((g) => g.name);
            const find = (r, name) => r.groups.find((g) => g.name === name);
            const width = plotWidth(false);
            // Split by image: the images along x, a colour per population; else the populations along x, a colour per group.
            const fig = byImage
                ? grouped(names, pops.map((r) => r.pop.name), (ci, si) => find(pops[si], names[ci]), (_ci, si) => colorOfPop(pops[si].pop.id), 360, width)
                : grouped(pops.map((r) => r.pop.name), names, (ci, si) => find(pops[ci], names[si]), (ci, si) => (st.opts.colors === "one" ? FALLBACK[si % FALLBACK.length] : (find(pops[ci], names[si]) || {}).color || FALLBACK[si % FALLBACK.length]), 360, width);
            yLabel(fig.layout, yTitle(pops.every((r) => !r.pop.ref) ? pops[0].pop : null));
            const control = byImage ? null : pairControl(names.filter((nm) => pops.some((r) => (find(r, nm) || {}).n)), Math.max(0, ...pops.map(differOf)));
            if (!byImage) {
                const at = Object.fromEntries(names.map((nm, si) => [nm, si]));
                brackets(fig, pops.map((r, ci) => ({ base: Math.max(0, ...names.map((_, si) => fig.tops[ci + ":" + si] || 0)),
                    pairs: pairsOf(r).map((p) => Object.assign({ xa: fig.x0(ci, at[p.a]), xb: fig.x0(ci, at[p.b]) }, p)) })));
            }
            plotInto(plot, fig, Plotly, (ci, si) => {
                const r = byImage ? pops[si] : pops[ci];
                toTissue(r, find(r, byImage ? names[ci] : names[si]));
            });
            return h("section.sm-dvd-panel", null,
                h("header.sm-dvd-panel-head", null, h("h3", null, pops.length + " populations on one plot"),
                    h("span.sm-dvd-panel-sub", null, MEASURES.find((x) => x.value === st.measure).label + (byImage ? " · a color per population" : " · a color per group"))),
                statRow(control, null), plot, summary(pops));
        }

        // Blue for low, red for high, white between (RdBu, reversed): the same order in the page and in the file.
        const RDBU = [[0, "#2166ac"], [0.125, "#4393c3"], [0.25, "#92c5de"], [0.375, "#d1e5f0"], [0.5, "#f7f7f7"], [0.625, "#fddbc7"], [0.75, "#f4a582"], [0.875, "#d6604d"], [1, "#b2182b"]];

        function heatPanel(Plotly) {
            const plot = h("div.sm-dvd-plot", { "data-name": "heatmap" });
            const names = pops[0].groups.map((g) => g.name);
            const width = plotWidth(false);
            const z = pops.map((r) => names.map((nm) => { const g = r.groups.find((x) => x.name === nm); return g && g.n ? g.center : null; }));
            // Each row against its own mean, where asked and where a row has enough squares to have one.
            const rowsScaled = st.opts.heat === "rows" && names.length > 2;
            const shownZ = !rowsScaled ? z : z.map((row) => {
                const vs = row.filter((v) => v !== null), m = mean(vs), s = sd(vs);
                return row.map((v) => (v === null ? null : s ? (v - m) / s : 0));
            });
            const flat = shownZ.flat().filter((v) => v !== null);
            const most = Math.max(...flat.map(Math.abs), 0) || 1;
            const lo = rowsScaled ? -most : Math.min(...flat), hi = rowsScaled ? most : Math.max(...flat);
            // The populations down the side, each name on as many lines as it needs.
            const side = pops.map((r) => wrap(r.pop.name, 24));
            const rowH = Math.max(34, Math.max(...side.map((l) => l.length)) * 15 + 12);
            const layout = baseLayout(74 + pops.length * rowH);
            layout.margin = { l: 60, r: 16, t: 12, b: 40 };
            layout.plot_bgcolor = "#f2f4f7";
            layout.xaxis.range = [-0.5, names.length - 0.5];
            xLabels(layout, names, width - Math.min(180, Math.max(...side.flat().map((x) => x.length)) * CHAR) - 60);
            layout.yaxis = Object.assign(layout.yaxis, { tickmode: "array", tickvals: pops.map((_, i) => i), ticktext: side.map((l) => l.map(esc).join("<br>")),
                range: [pops.length - 0.5, -0.5], showgrid: false, zeroline: false, rangemode: "normal", ticks: "", showline: false });
            Object.assign(layout.xaxis, { ticks: "", showline: false });
            // A number in each square while the squares are wide enough to hold it; on hover always.
            const cellW = (width - 240) / names.length;
            const lettered = cellW >= 40;
            z.forEach((rowZ, ri) => rowZ.forEach((v, ci) => {
                if (v !== null && !lettered) return;
                if (v === null && cellW < 52) return;
                const t = v === null || hi === lo ? 0.5 : (shownZ[ri][ci] - lo) / (hi - lo);
                layout.annotations.push({ x: ci, y: ri, showarrow: false, text: v === null ? "no gate" : st.measure === "count" ? num(v, 0) : pct(v),
                    font: { size: v === null ? 10 : 11, color: v === null ? "#98a2b3" : t < 0.2 || t > 0.8 ? "#fff" : "#1d2939" } });
            }));
            const data = [{ type: "heatmap", x: names.map((_, i) => i), y: pops.map((_, i) => i), z: shownZ, text: z.map((row, ri) => row.map((v, ci) => esc(pops[ri].pop.name) + " · " + esc(names[ci]) + "<br><b>" + (v === null ? "no gate" : (st.measure === "count" ? num(v, 0) : pct(v)) + unit()) + "</b>")), xgap: 2, ygap: 2, hoverongaps: false, colorscale: RDBU, zmin: lo, zmax: hi === lo ? lo + 1 : hi,
                colorbar: { thickness: 10, len: Math.min(1, 150 / (pops.length * rowH)), outlinewidth: 0, tickfont: layout.font,
                    title: { text: rowsScaled ? "Row z-score" : st.measure === "count" ? "Cells" : "%", side: "top", font: layout.font } },
                hovertemplate: "%{text}<extra></extra>" }];
            plot.style.minHeight = layout.height + "px";
            requestAnimationFrame(() => {
                if (!plot.isConnected) return;
                Plotly.newPlot(plot, data, layout, { displaylogo: false, displayModeBar: false, responsive: true }).then(() => {
                    plot.on("plotly_click", (ev) => {
                        const pt = ev && ev.points && ev.points[0];
                        if (!pt) return;
                        const r = pops[pt.y];
                        if (r) toTissue(r, r.groups.find((g) => g.name === names[pt.x]));
                    });
                });
            });
            const by = pops[0].split.level === "image" ? "image" : pops[0].split.level === "none" ? "all images" : pops[0].split.value;
            return h("section.sm-dvd-panel", null,
                h("header.sm-dvd-panel-head", null, h("h3", null, pops.length + (pops.length === 1 ? " population" : " populations") + " by " + by),
                    h("span.sm-dvd-panel-sub", null, MEASURES.find((x) => x.value === st.measure).label + (pops[0].split.level === "image" || pops[0].split.level === "none" ? "" : " · " + st.opts.center + " of each group's " + unitWord()) +
                        " · blue low, red high" + (rowsScaled ? ", each row against its own mean" : "") + (lettered ? "" : " · hover a square for its value") + " · gray squares have no gate")),
                plot, summary(pops));
        }

        /** What the page shows, for the server to draw as a file under SCIMAP Pro's figure theme. */
        function figureSpec() {
            const level = splitOf().level;
            const kind = level === "image" && (st.kind === "box" || st.kind === "dot") ? "bar" : st.kind;
            const one = st.one && pops.length > 1 && kind !== "heat";
            return { kind, one, unit: unit(), level, dots: Boolean(st.opts.dots), center: st.opts.center, scale: st.opts.heat, width_mm: st.opts.w, height_mm: st.opts.hgt,
                measure: yTitle(pops.every((r) => !r.pop.ref) && pops[0] ? pops[0].pop : null),
                pops: pops.map((r) => ({ name: r.pop.name, ylabel: yTitle(r.pop), color: colorOfPop(r.pop.id),
                    groups: r.groups.map((g, gi) => ({ name: g.name, color: one && st.opts.colors === "one" ? FALLBACK[gi % FALLBACK.length] : g.color,
                        values: g.items.map((x) => x.v), center: g.n ? g.center : null, err: errOf(g) })),
                    pairs: kind === "heat" ? [] : pairsOf(r), overall: !one && overallOf(r) ? pv(overallOf(r).q) : null, overallTest: overallOf(r) ? overallOf(r).test : null })) };
        }

        /** The numbers under a plot, folded away with one click (kept open or shut across cards). */
        function summary(reads) {
            const many = reads.length > 1;
            const perImage = reads[0].split.level === "image";
            const heads = (many ? ["Population"] : []).concat(perImage ? ["Image", "Cells", "Positive", MEASURES.find((x) => x.value === st.measure).label]
                : ["Group", unitWord().replace(/^./, (c) => c.toUpperCase()), "Cells", "Positive", "Mean", "Median", "SD", "Range"]);
            const u = unit();
            const rows = reads.flatMap((r) => r.groups.map((g) => h("tr" + (g.n ? "" : ".is-none"), null,
                many ? h("td.sm-dvd-g", null, r.pop.name) : null,
                h("td" + (many ? ".sm-dva-gcell" : ".sm-dvd-g"), null, h("span.sm-dvd-sw", { style: { background: g.color } }), h("span", { title: g.name }, g.name)),
                ...(g.n ? (perImage ? [h("td", { title: exact(g.ref) }, fmt(g.ref)), h("td", { title: exact(g.pos) }, fmt(g.pos)), h("td", null, (u ? pct(g.center) : num(g.center, 0)) + u)]
                    : [h("td", null, g.n + (g.of && g.of !== g.n && !r.unit ? " of " + g.of : "")), h("td", { title: exact(g.ref) }, fmt(g.ref)), h("td", { title: exact(g.pos) }, fmt(g.pos)),
                        h("td", null, (u ? pct(g.mean) : num(g.mean, 0)) + u), h("td", null, (u ? pct(g.median) : num(g.median, 0)) + u), h("td", null, g.sd === null ? "—" : (u ? pct(g.sd) : num(g.sd, 0))),
                        h("td", null, (u ? pct(g.min) : num(g.min, 0)) + " – " + (u ? pct(g.max) : num(g.max, 0)))])
                    : [h("td.sm-muted", { colSpan: heads.length - (many ? 2 : 1) }, "No gate" + (perImage ? " in this image" : " in these images") + ": not counted")]))));
            const table = h("div.sm-dvd-stats-wrap", { hidden: !st.table }, h("table.sm-dvd-stats", null,
                h("thead", null, h("tr", null, heads.map((t, k) => h("th" + (many && k === 1 ? ".sm-dva-gcell" : ""), null, t)))), h("tbody", null, rows)));
            const fold = h("button.sm-dva-fold", { type: "button", "aria-expanded": String(st.table), onclick: () => {
                st.table = !st.table; save();
                out.querySelectorAll(".sm-dva-fold").forEach((b) => { b.setAttribute("aria-expanded", String(st.table)); b.nextElementSibling.hidden = !st.table; });
            } }, icon("chevR", "xs"), "Summary", h("span", null, perImage ? reads[0].groups.filter((g) => g.n).length + " images" : reads[0].groups.length + " groups"));
            return h("div.sm-dva-sum", null, fold, table);
        }

        /** What a few images allow: no pair can go below p = 2 / (number of possible splits). Said once when it
         *  holds for every pair; else how many pairs cannot reach 0.05 at all (paired groups differ in images). */
        function floorNote() {
            const refused = cmp.filter((c) => c.p === null && c.why);
            if (cmp.length && refused.length === cmp.length) return " Nothing could be tested: " + refused[0].why.charAt(0).toLowerCase() + refused[0].why.slice(1) + ".";
            const floors = cmp.filter((c) => c.pair && c.p !== null).map((c) => c.least).filter(Boolean);
            if (!floors.length) return "";
            const lo = Math.min(...floors);
            if (lo >= 0.001) return " With this few " + unitWord() + ", no pair can go below p = " + pv(lo) + ".";
            const stuck = floors.filter((f) => f >= 0.05).length;
            return stuck ? " " + stuck + " of " + floors.length + " pairs have too few " + unitWord() + " to reach p < 0.05." : "";
        }
        function comparePanel() {
            const listed0 = () => (cmp.some((c) => c.overall) && !st.pairs ? cmp.filter((c) => c.overall) : cmp);
            const s = splitOf();
            const paired = s.level === "cell";
            const u = unitOf();
            const sizes = paired ? [] : s.col.groups.map((g) => new Set(P.images.filter((im) => s.col.of[im.name] === g).map((im) => (u && u.of[im.name]) || im.name)).size);
            const once = "each " + unitOne(u) + " counts once";
            const several = cmp.some((c) => c.overall);
            const wide = listed0().some((c) => !c.overall);
            // Past two groups: one line per population, each pair on request.
            const listed = several && !st.pairs ? cmp.filter((c) => c.overall) : cmp;
            const rows = listed.map((c) => h("tr" + (c.overall && st.pairs ? ".is-overall" : "") + (c.q !== null && c.q !== undefined && c.q < 0.05 ? ".is-sig" : ""), null,
                h("td.sm-dvd-g", null, c.pop), h("td.sm-dva-cmp", null, c.overall ? "Any difference" : c.label), h("td", null, c.n),
                wide ? h("td", null, c.diff === null ? "" : (c.diff > 0 ? "+" : "") + (st.measure === "count" ? num(c.diff, 0) : pct(c.diff) + " pts")) : null,
                wide ? h("td", null, c.delta === null ? "" : (c.delta > 0 ? "+" : "") + c.delta.toFixed(2)) : null,
                h("td", { "data-tooltip": c.why || null }, c.p === null ? "—" : pv(c.p)), h("td", null, c.q === null || c.q === undefined ? "—" : pv(c.q))));
            const pairs = several ? h("button.sm-ui-link", { type: "button", onclick: () => { st.pairs = !st.pairs; save(); draw(); } }, st.pairs ? "Hide the pairs" : "Show each pair") : null;
            return h("section.sm-dvd-panel.sm-dva-cmp-panel", null,
                h("header.sm-dvd-panel-head", null, h("h3", null, "Group comparison"),
                    h("span.sm-dvd-panel-sub", null, "by " + s.value + (paired ? " · compared within " + unitWord() + ", " + once : " · " + once + " (" + (sizes.length <= 6 ? sizes.join(", ") + " " + unitWord() : sizesText(sizes).replace(/ each$/, " " + unitWord() + " each")) + ")")), h("span.sm-spacer"), pairs),
                h("div.sm-dvd-stats-wrap", null, h("table.sm-dvd-stats.sm-dva-cmp-table", null,
                    h("thead", null, h("tr", null, ["Population", "Comparison", unitWord().charAt(0).toUpperCase() + unitWord().slice(1)].concat(wide ? (paired ? ["Median difference", "Effect (rank-biserial r)"] : ["Difference in medians", "Effect (Cliff's δ)"]) : [], ["p", "Adjusted p"]).map((t) => h("th", null, t)))),
                    h("tbody", null, rows))),
                h("p.sm-dva-cmp-note", null, (paired
                    ? (several ? "Friedman across the groups, on the " + unitWord() + " that have every one; Wilcoxon signed-rank for a pair, on the " + unitWord() + " that have both" : "Wilcoxon signed-rank, on the " + unitWord() + " that have both")
                    : (several ? "Kruskal-Wallis across the groups, Wilcoxon rank-sum for a pair" : "Wilcoxon rank-sum")) + "; two-sided, " + (cmp.some((c) => c.p !== null && !c.exact) ? "exact where every split of the " + unitWord() + " can be counted, else approximate (chi-square, normal)" : "exact") + ", adjusted (Benjamini-Hochberg) across the tests shown." +
                    (u ? " Each " + unitOne(u) + "'s images are taken together" + (st.measure === "count" ? " (the mean count of its images)." : " (their cells pooled).") : "") +
                    (st.measure === "count" ? " A count also follows how much tissue each image holds; a share of a reference is usually the fairer comparison." : "") +
                    floorNote()));
        }

        function paintAll() {
            if (shared.tabDisabled) shared.tabDisabled("abund", P.anyGate() ? null : "Gate at least one marker first. Abundance counts the cells above each gate.");
            paintBar();
            draw();
        }

        /** Reads the cells (again when the data or the gates changed) and paints. `force`: another data object. */
        let loading = null;
        function refresh(force) {
            if (loading) return loading;
            const first = !P.ready;
            if (first || force) {
                bar.innerHTML = "";
                out.innerHTML = "";
                out.append(h("div.sm-dva-loading", null, h("span.sm-spin"), "Counting the cells above each gate…"));
            }
            loading = P.load(force).then((changed) => { if (alive && (changed || first)) paintAll(); })
                .catch((err) => {
                    if (!alive) return;
                    bar.innerHTML = "";
                    out.innerHTML = "";
                    out.append(h("div.sm-dva-empty", null, h("h3", null, "The cells could not be read"), h("p", null, (err && err.message) || String(err))));
                })
                .finally(() => { loading = null; });
            return loading;
        }

        refresh(false);
        return {
            destroy() {
                alive = false;
                off();
                if (unwatch) unwatch();
                if (watcher) watcher.disconnect();
                clearTimeout(refit);
                if (viewer && viewer.embed) viewer.embed.destroy();
                if (window.Plotly) root.querySelectorAll(".sm-dvd-plot").forEach((d) => { try { window.Plotly.purge(d); } catch (_) { /* gone */ } });
                root.remove();
            },
            shown() {
                if (P.ready) refresh(false);
                root.querySelectorAll(".sm-dvd-plot").forEach((d) => { if (window.Plotly && d.data) window.Plotly.Plots.resize(d); });
                if (viewer) requestAnimationFrame(() => viewer && viewer.embed.resize());
            },
        };
    }

    return { mount, _tests: { rankSum, kruskal, adjust, cliff, signedRank, friedman, makeProvider } };
})();
