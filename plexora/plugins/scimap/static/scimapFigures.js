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
        if (legend) {
            node = document.createElement("div");
            node.className = "sm-plotly-wrap";
            node.append(div);
        }
        host.appendChild(node);
        const layout = Object.assign({}, entry.figure.layout, opts.layout || {}, legend ? { showlegend: false } : {});
        await Plotly.newPlot(div, entry.figure.data, layout, Object.assign({}, CONFIG, opts.config || {}));
        if (legend) groupLegend(node, div, legend);
        fitAspect(div, host);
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
            });
        };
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
        // Only a map of points; a heatmap's square cells are its own business.
        const points = (div._fullData || []).some((t) => t.type === "scatter" || t.type === "scattergl");
        return Boolean(points && fl && fl.yaxis && fl.xaxis && (fl.yaxis.scaleanchor === "x" || fl.xaxis.scaleanchor === "y"));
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
        return Promise.resolve(go).then(() => fitAspect(div, host)).catch(() => {});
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

    return { plotly, mount, forget, refit };
})();
