// SCIMAP Pro's figures on the page.
//
// The server asks `scimappro.pl` for a plotly figure (server/figures.py) and
// sends it as JSON; this draws it with plotly.js, loaded once, the first time a
// figure is needed, from the plotly package the server has installed
// (/plugins/scimap/vendor/plotly.min.js). Nothing here decides what a plot
// shows: ordering, colours and statistics are SCIMAP Pro's.
//
// A drawn figure is kept and moved, not redrawn, when its step re-renders
// (collapse, a poll, an edit elsewhere): the same plot comes back at the same
// height, so nothing on the page jumps.
window.ScimapFigures = (function () {
    "use strict";

    let loading = null;
    const kept = new Map();

    function base() {
        const root = document.getElementById("sm_workspace");
        return (root && root.dataset.base) || "/plugins/scimap";
    }

    function plotly() {
        if (window.Plotly) return Promise.resolve(window.Plotly);
        if (!loading) {
            loading = new Promise((resolve, reject) => {
                const script = document.createElement("script");
                script.src = base() + "/vendor/plotly.min.js";
                script.async = true;
                script.onload = () => (window.Plotly ? resolve(window.Plotly) : reject(new Error("plotly.js did not load")));
                script.onerror = () => {
                    loading = null;
                    reject(new Error("plotly.js could not be loaded"));
                };
                document.head.appendChild(script);
            });
        }
        return loading;
    }

    const CONFIG = {
        displaylogo: false,
        displayModeBar: false,
        responsive: true,
        scrollZoom: false,
        doubleClick: "reset",
    };

    // Draw `entry.figure` into `host`, or move the plot drawn for `key` before.
    // Resolves with the plot's element (plotly's graph div).
    async function mount(host, entry, key, options) {
        const opts = options || {};
        const height = (entry.figure && entry.figure.layout && entry.figure.layout.height) || 320;
        host.style.minHeight = height + "px";
        const old = key ? kept.get(key) : null;
        if (old) {
            host.appendChild(old);
            const plot = old.classList.contains("sm-plotly") ? old : old.querySelector(".sm-plotly");
            // Drawn for a column of another width: fill this one.
            requestAnimationFrame(() => refit(plot));
            return plot;
        }
        const Plotly = await plotly();
        const div = document.createElement("div");
        div.className = "sm-plotly";
        // A map colored by groups carries the UMAP's legend instead of
        // plotly's: plot and legend are kept, and moved, as one node.
        const legend = entry.legend && entry.legend.kind === "category" && window.ScimapEmbed &&
            window.ScimapEmbed.fillLegend ? entry.legend : null;
        let node = div;
        const states = entry.figure.states && (entry.figure.states.steps || []).length > 1 ? entry.figure.states : null;
        if (legend || states) {
            node = document.createElement("div");
            node.className = "sm-plotly-wrap" + (states ? " has-states" : "");
            node.append(div);
        }
        host.appendChild(node);
        const layout = Object.assign({}, entry.figure.layout, opts.layout || {}, legend ? { showlegend: false } : {});
        // The step's width, never the figure's own: a network drawn at a fixed width ran past the step's edge.
        delete layout.width;
        layout.autosize = true;
        await Plotly.newPlot(div, entry.figure.data, layout, Object.assign({}, CONFIG, opts.config || {}));
        if (legend) groupLegend(node, div, legend);
        if (states) stateControl(node, div, states, Plotly);
        fitAspect(div, host);
        await hugMatrix(div).catch(() => {});
        if (typeof ResizeObserver === "function") {
            // plotly follows the window, not its column: a sidebar opening or
            // closing, a view going full screen, a view added beside it all
            // change the width the plot has without a window resize.
            let last = div.clientWidth;
            let timer = null;
            new ResizeObserver(() => {
                if (Math.abs(div.clientWidth - last) < 4) return;
                last = div.clientWidth;
                clearTimeout(timer);
                timer = setTimeout(() => refit(div), 120);
            }).observe(div);
        }
        if (key) {
            kept.set(key, node);
            if (kept.size > 60) {
                const first = kept.keys().next().value;
                const gone = kept.get(first);
                kept.delete(first);
                const goneplot = gone && (gone.classList.contains("sm-plotly") ? gone : gone.querySelector(".sm-plotly"));
                if (goneplot && !gone.isConnected && window.Plotly) window.Plotly.purge(goneplot);
            }
        }
        return div;
    }

    // The maps with a group legend, for a colour picked anywhere (ScimapColors, "scimap:colors"). One
    // listener for all of them; a map no longer on the page nor kept is dropped.
    const colorMaps = new Set();
    if (typeof window !== "undefined") {
        window.addEventListener("scimap:colors", (e) => {
            const d = e && e.detail;
            if (!d) return;
            const alive = new Set(kept.values());
            colorMaps.forEach((m) => {
                if (!m.node.isConnected && !alive.has(m.node)) { colorMaps.delete(m); return; }
                m.take(d);
            });
        });
    }

    /** A figure's own steps (SCIMAP Pro's slider: the network's "which pairs") as the page's control above the
     *  plot: a chip that lists the steps; picking one applies it to this plot. */
    function stateControl(node, div, states, Plotly) {
        const { h, icon } = window.ScimapDom;
        let at = states.active || 0;
        const chip = h("button.sm-fig-state", { type: "button", "aria-haspopup": "listbox", "aria-label": states.label });
        const paint = () => {
            chip.innerHTML = "";
            chip.append(h("span.sm-fig-state-k", null, states.label), h("span.sm-fig-state-v", null, states.steps[at].label), icon("chevD", "xs"));
        };
        const apply = (i) => {
            const step = states.steps[i];
            const fn = { restyle: Plotly.restyle, update: Plotly.update, relayout: Plotly.relayout }[step.method];
            if (!fn) return;
            at = i;
            fn.apply(Plotly, [div].concat(step.args || []));
            paint();
        };
        chip.addEventListener("click", (e) => {
            e.stopPropagation();
            window.ScimapUi.pickList(chip, { title: states.label, noun: "steps",
                items: states.steps.map((st, i) => ({ value: String(i), label: st.label })), value: String(at),
                onChange: (v) => apply(Number(v)) });
        });
        paint();
        node.insertBefore(h("div.sm-fig-states", null, chip), node.firstChild);
    }

    // The UMAP's legend over a map of groups (ScimapEmbed.fillLegend): a click
    // hides or shows a group, Alt-click shows only that one, the eye shows or
    // hides them all; the groups are the figure's traces, matched by name.
    function groupLegend(node, div, meta) {
        const layer = document.createElement("div");
        layer.className = "sm-emb is-light sm-fig-legend";
        const legend = document.createElement("div");
        legend.className = "sm-emb-legend";
        layer.append(legend);
        node.append(layer);
        const hidden = new Set();
        let collapsed = false;
        const traceOf = (code) => (div.data || []).findIndex((t) => String(t.name) === String(meta.categories[code]));
        const apply = () => {
            if (!window.Plotly) return;
            const idx = [];
            const vis = [];
            meta.categories.forEach((_, code) => {
                const i = traceOf(code);
                if (i < 0) return;
                idx.push(i);
                vis.push(!hidden.has(code));
            });
            if (idx.length) window.Plotly.restyle(div, { visible: vis }, idx);
        };
        const paint = () => {
            legend.textContent = "";
            legend.classList.toggle("is-collapsed", collapsed);
            window.ScimapEmbed.fillLegend(legend, meta, {
                n: meta.n, hidden, collapsed,
                onFold: () => { collapsed = !collapsed; paint(); },
                onAll: (codes) => { hidden.clear(); codes.forEach((c) => hidden.add(c)); apply(); paint(); },
                onColor: window.ScimapColors
                    ? (code, hex) => window.ScimapColors.save(meta.column, meta.categories[code], hex, node) : null,
            });
        };
        // A colour picked here or anywhere in the notebook: the group's trace takes it at once.
        colorMaps.add({ node, take: (d) => {
            if (d.column !== meta.column || !window.Plotly) return;
            const code = meta.categories.indexOf(d.category);
            const i = code < 0 ? -1 : traceOf(code);
            if (i < 0 || meta.colors[code] === d.color) return;
            meta.colors[code] = d.color;
            window.Plotly.restyle(div, { "marker.color": d.color }, [i]);
            const swatch = legend.querySelector('.sm-emb-legend-row[data-code="' + code + '"] .sm-emb-swatch');
            if (swatch) swatch.style.background = d.color;
        } });
        legend.addEventListener("click", (e) => {
            const row = e.target.closest(".sm-emb-legend-row");
            if (!row) return;
            const code = Number(row.dataset.code);
            if (e.altKey) {
                const all = meta.categories.map((_, i) => i);
                const solo = hidden.size === all.length - 1 && !hidden.has(code);
                hidden.clear();
                if (!solo) all.filter((c) => c !== code).forEach((c) => hidden.add(c));
            } else if (hidden.has(code)) hidden.delete(code);
            else hidden.add(code);
            apply();
            paint();
        });
        paint();
    }

    // A tissue map keeps x and y at one scale, so a fixed height leaves
    // bands of white above and below it: make the plot as tall as its data
    // is at the width it has.
    function equalAspect(div) {
        const fl = div._fullLayout;
        // A figure the server sized itself (the interaction network): not a map to grow to the width.
        const meta = div.layout && div.layout.meta;
        if (meta && meta.smFixedHeight) return false;
        // Only a map of points; a heatmap's square cells are its own business.
        const points = (div._fullData || []).some((t) => t.type === "scatter" || t.type === "scattergl");
        return Boolean(points && fl && fl.yaxis && fl.xaxis && (fl.yaxis.scaleanchor === "x" || fl.xaxis.scaleanchor === "y"));
    }

    /** Whether a plot may be drawn taller than the server sized it: not a map, nor a matrix of square cells. */
    function grows(div) {
        const meta = (div.layout && div.layout.meta) || {};
        return !meta.smFixedHeight && !meta.smSquare && !equalAspect(div);
    }

    function fitAspect(div, host) {
        if (!equalAspect(div) || !window.Plotly || !div.isConnected) return;
        const fl = div._fullLayout;
        // The data's own extent: with the scales locked, the axis ranges are
        // stretched to fill whatever box the plot has.
        const ext = { x: [Infinity, -Infinity], y: [Infinity, -Infinity] };
        (div._fullData || []).filter((t) => t.type === "scatter" || t.type === "scattergl").forEach((t) => {
            ["x", "y"].forEach((k) => {
                const arr = t[k];
                if (!arr || typeof arr.length !== "number") return;
                for (let i = 0; i < arr.length; i += 1) {
                    const v = Number(arr[i]);
                    if (!isFinite(v)) continue;
                    if (v < ext[k][0]) ext[k][0] = v;
                    if (v > ext[k][1]) ext[k][1] = v;
                }
            });
        });
        const xs = ext.x[1] - ext.x[0];
        const ys = ext.y[1] - ext.y[0];
        if (!(xs > 0 && ys > 0)) return;
        // The plot area plotly settled on, after a colour bar or a legend
        // pushed its margins out.
        const size = fl._size || { w: div.clientWidth, h: fl.height };
        if (size.w < 50) return;
        // As tall as the window allows, so a tall tissue in a wide column
        // still fills the width it can.
        const cap = Math.max(480, Math.min(1100, (window.innerHeight || 900) - 160));
        const height = Math.round(Math.max(220, Math.min(cap, size.w * (ys / xs) * 1.03 + (fl.height - size.h))));
        if (Math.abs(height - fl.height) < 6) return;
        host.style.minHeight = "";
        window.Plotly.relayout(div, { height });
    }

    // A square matrix (server figures.restyle `smSquare`: square cells, its x domain shrunk to them from the
    // left): its colour bar sits just right of the cells and is as tall as them, not at the far edge of the row with a band of nothing
    // between. The domain plotly settles on depends on the width, so this runs after every draw and refit;
    // moving the bar changes the margin it pushed, so it is placed again once that has settled.
    async function hugMatrix(div) {
        const meta = div && div.layout && div.layout.meta;
        if (!meta || !meta.smSquare || !window.Plotly || !div.isConnected) return;
        const index = (div.data || []).findIndex((t) => t.type === "heatmap" && t.showscale !== false && t.colorbar);
        if (index < 0) return;
        for (let i = 0; i < 3; i += 1) {
            const fl = div._fullLayout;
            const size = fl && fl._size;
            if (!size || size.w < 50 || !fl.xaxis || !fl.xaxis.domain) return;
            const x = Math.min(1.02, fl.xaxis.domain[1] + 14 / size.w);
            const now = div.data[index].colorbar || {};
            const near = (a, b) => typeof a === "number" && Math.abs(a - b) < 0.004;
            // As tall as the squares, from their foot (a map's scale bar stands under them: `smFoot`), unless they
            // are too few rows for a scale to be read.
            const [low, high] = (fl.yaxis && fl.yaxis.domain) || [0, 1];
            const foot = low + (high - low) * (Number(meta.smFoot) || 0);
            const tall = (high - foot) * size.h >= 110 ? { "colorbar.y": foot, "colorbar.yanchor": "bottom",
                "colorbar.len": high - foot, "colorbar.lenmode": "fraction", "colorbar.ypad": 0 } : {};
            if (near(now.x, x) && (!("colorbar.len" in tall) || (near(now.y, foot) && near(now.len, high - foot)))) return;
            await window.Plotly.restyle(div, Object.assign({ "colorbar.x": x, "colorbar.xanchor": "left" }, tall), [index]);
        }
    }

    // Fill the width the plot has now, then fit a map's height to it.
    function refit(div) {
        if (!window.Plotly || !div || !div.isConnected || !div._fullLayout) return Promise.resolve();
        const parent = div.parentElement;
        const host = parent && parent.classList.contains("sm-plotly-wrap") ? parent.parentElement : parent;
        const width = div.clientWidth;
        // Set outright: plotly's own resize does nothing once a height has
        // been set (a map's fitted height, a full-screen view).
        const go = width > 50 && Math.abs(width - div._fullLayout.width) >= 3
            ? window.Plotly.relayout(div, { width }) : Promise.resolve();
        return Promise.resolve(go).then(() => fitAspect(div, host)).then(() => hugMatrix(div)).catch(() => {});
    }

    function forget(prefix) {
        for (const [key, node] of kept) {
            if (key.startsWith(prefix)) {
                kept.delete(key);
                const div = node.classList.contains("sm-plotly") ? node : node.querySelector(".sm-plotly");
                if (div && !node.isConnected && window.Plotly) window.Plotly.purge(div);
            }
        }
    }

    // WP19: highlight what an "In your result" sentence names. A heatmap gets an
    // outline round the row, column or square; bars, points and violins keep
    // the named ones and fade the rest. `target` null puts the plot back.
    const norm = (v) => String(v).replace(/\s*\(n\s*=\s*[\d,]+\)\s*$/, "").trim().toLowerCase();

    function axisPos(div, id, label, values) {
        const ax = div._fullLayout[(id || "x").replace(/^([xy])/, "$1axis")];
        if (!ax) return null;
        if (Array.isArray(ax.ticktext) && Array.isArray(ax.tickvals)) {
            const k = ax.ticktext.findIndex((t) => norm(t) === label);
            if (k >= 0) return Number(ax.tickvals[k]);
        }
        const list = Array.from(values || []);
        const at = list.findIndex((v) => norm(v) === label);
        if (ax.type === "category" || ax.type === "multicategory") {
            const cats = ax._categories || [];
            const k = cats.findIndex((c) => norm(c) === label);
            return k >= 0 ? k : (at >= 0 ? at : null);
        }
        return at >= 0 && Number.isFinite(Number(list[at])) ? Number(list[at]) : null;
    }

    function focus(div, target) {
        if (!window.Plotly || !div || !div._fullData) return;
        const st = div.__smFocus || (div.__smFocus = {
            shapes: ((div.layout && div.layout.shapes) || []).slice(),
            opacity: div._fullData.map((t) => (t.opacity === undefined ? 1 : t.opacity)),
            on: false,
        });
        const P = window.Plotly;
        const idx = div._fullData.map((_, i) => i);
        if (!target) {
            if (!st.on) return;
            st.on = false;
            P.restyle(div, { opacity: st.opacity, selectedpoints: idx.map(() => null) }, idx);
            P.relayout(div, { shapes: st.shapes });
            return;
        }
        const names = [].concat(target.pair || [], target.group || [], target.marker || [], target.image || [])
            .map(norm);
        const pair = (target.pair || []).map(norm);
        const shapes = st.shapes.slice();
        const opacity = st.opacity.slice();
        const picked = idx.map(() => null);
        const line = { color: "#1d2939", width: 2 };
        const named = div._fullData.filter((t) => t.type !== "heatmap" && names.includes(norm(t.name || ""))).length;
        div._fullData.forEach((t, i) => {
            if (t.type === "heatmap") {
                const xa = t.xaxis || "x";
                const ya = t.yaxis || "y";
                const rowOf = (n) => axisPos(div, ya, n, t.y);
                const colOf = (n) => axisPos(div, xa, n, t.x);
                let r = null;
                let c = null;
                if (pair.length === 2) {
                    r = rowOf(pair[0]); c = colOf(pair[1]);
                    if (r === null || c === null) { r = rowOf(pair[1]); c = colOf(pair[0]); }
                } else {
                    names.forEach((n) => { if (r === null) r = rowOf(n); if (c === null) c = colOf(n); });
                }
                if (r !== null && c !== null) {
                    shapes.push({ type: "rect", xref: xa, yref: ya, x0: c - 0.5, x1: c + 0.5, y0: r - 0.5, y1: r + 0.5, line });
                } else if (r !== null) {
                    shapes.push({ type: "rect", xref: xa + " domain", yref: ya, x0: 0, x1: 1, y0: r - 0.5, y1: r + 0.5, line });
                } else if (c !== null) {
                    shapes.push({ type: "rect", xref: xa, yref: ya + " domain", x0: c - 0.5, x1: c + 0.5, y0: 0, y1: 1, line });
                }
                return;
            }
            if (names.includes(norm(t.name || ""))) return;
            // Bars sit at category labels, or at numbers the axis names by its tick labels.
            const flat = t.orientation === "h";
            const cats = Array.from((flat ? t.y : t.x) || []);
            const ax = div._fullLayout[(flat ? (t.yaxis || "y") : (t.xaxis || "x")).replace(/^([xy])/, "$1axis")] || {};
            const ticks = ax.type !== "category" && Array.isArray(ax.ticktext) && Array.isArray(ax.tickvals)
                ? ax.tickvals.filter((_, k) => names.includes(norm(ax.ticktext[k]))).map(Number) : [];
            const hit = cats.map((v, k) => (names.includes(norm(v)) || ticks.includes(Number(v)) ? k : -1))
                .filter((k) => k >= 0);
            if (hit.length && !named) picked[i] = hit;
            else opacity[i] = 0.25;
        });
        // Nothing on this plot carries the name: leave it as it is.
        if (shapes.length === st.shapes.length && !named && picked.every((p) => p === null)) {
            if (st.on) focus(div, null);
            return;
        }
        st.on = true;
        P.restyle(div, { opacity, selectedpoints: picked }, idx);
        P.relayout(div, { shapes });
    }

    return { plotly, mount, forget, refit, focus, grows };
})();
