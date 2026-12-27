// Find markers' Top markers view, drawn by the page from the step's stored ranking (results.markers_summary:
// every group x every feature, with AUROC, score, log fold change and the share of the group expressing it).
// Three displays of the same numbers -- dots (a matrix, the default), bars (one small panel per group) and a
// heatmap -- and every setting is applied here: nothing reruns, nothing is drawn on the server. The download is
// still SCIMAP Pro's own figure (views.py "ranked").
//
// The rule for a group's top markers is the server's (`tops`, topmarkers.PREVALENCE): never a stain or a control
// probe (`body.hidden`), above the floor (0.5 for AUROC: no difference), and expressed by at least
// `body.prevalence` of the group's cells. A cell of the matrix says which of these it is, so a filtered or
// missing value never reads as a low one:
//   top   -- one of the group's top N: the group's colour (dots) / the ramp (heatmap)
//   rest  -- above the floor, not in the top N: grey dot / the ramp
//   low   -- at or under the floor: a speck / the palest ramp step
//   rare  -- expressed by too few of the group's cells to lead it: a ring / the ramp, striped
//   none  -- no value in the ranking: a dash / hatched
//
// The matrix scales to hundreds of markers and 50+ groups: only the rows in view are in the DOM (re-laid on
// scroll), the group and marker labels stay put (sticky), and it zooms (the buttons, or Ctrl/Cmd + wheel).
//
// Public: ScimapMarkers.render({body, opts, key, colorOf, nameOf, onMarker}) -> node; ScimapMarkers.csv(body, opts) ->
// [header, rows] of what is shown.

window.ScimapMarkers = (function () {
    "use strict";

    const { h } = window.ScimapDom;

    const FIELDS = { auroc: "auroc", score: "score", logFC: "fc" };
    const MEASURE = { auroc: "AUROC", score: "Score", logFC: "Log fold change" };
    // tl.nameClusters' tiers, in the words the header shows.
    const TIERS = { high: "Assigned", likely: "Likely", low: "Uncertain", unknown: "Unassigned", mixed: "Mixed",
        artifact: "Artifact" };
    // SCIMAP Pro's one matrix map (RdBu_r, pl._theme.HEATMAP), centred on no difference: red higher in the group,
    // blue lower, white neither -- the download (pl.rankFeatures(style="heatmap")) draws the same.
    const RAMP = ["#053061", "#2166ac", "#4393c3", "#92c5de", "#d1e5f0", "#f7f7f7", "#fddbc7", "#f4a582", "#d6604d",
        "#b2182b", "#67001f"];
    const SIZES = { compact: { cell: 20, row: 16, panel: 200 }, comfortable: { cell: 26, row: 20, panel: 240 } };
    const ZOOM = { min: 10, max: 44 };
    // The widest a column grows to fill the cell's width; rows keep their height (zoom scales both).
    const FIT_MAX = 160;
    // A suggested name in a column's head, at most this long (the hover card has it whole).
    const NAME_CHARS = 24;
    // The largest dot, whatever the cell: a big cell gives room, not a blob.
    const DOT_MAX = 24;

    // Per view (cell/panel): the zoom and where the matrix was scrolled, kept across re-renders.
    const kept = new Map();

    const num = (v) => (v === null || v === undefined || v === "" || Number.isNaN(Number(v)) ? null : Number(v));
    const natural = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true });
    const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

    // -- the numbers ----------------------------------------------------------

    /** Everything a display needs, from the summary and the view's settings. */
    function model(body, opts) {
        const o = opts || {};
        const table = body.table || {};
        const cols = table.columns || [];
        const at = (key) => cols.findIndex((c) => c.key === key);
        const iG = at("group");
        const iM = at("marker");
        const iRank = at("rank");
        const index = { auroc: at("auroc"), score: at("score"), fc: at("fc"), pct: at("pct"), pctdiff: at("pctdiff"),
            higher: at("higher"), scored: at("scored") };
        // The statistic: the one asked for when the ranking has it, else what the step ranked by.
        let rank = FIELDS[o.rank] ? o.rank : (body.ranked_by === "score" ? "score" : "auroc");
        if (index[FIELDS[rank]] < 0) rank = index.auroc >= 0 ? "auroc" : "score";
        const iV = index[FIELDS[rank]];
        const isAuc = rank === "auroc";
        const hidden = new Set((body.hidden || []).map(String));
        const prevalence = body.prevalence !== null && body.prevalence !== undefined && index.pct >= 0
            ? 100 * Number(body.prevalence) : null;
        const floor = isAuc ? clamp(num(o.floor) ?? 0.5, 0.5, 0.99) : 0;

        const groups = [];
        const seen = new Set();
        const allMarkers = new Set();
        const cells = new Map(); // group -> Map(marker -> entry)
        (table.rows || []).forEach((r) => {
            const g = String(r[iG]);
            const m = String(r[iM]);
            if (hidden.has(m)) return;
            if (!seen.has(g)) { seen.add(g); groups.push(g); cells.set(g, new Map()); }
            allMarkers.add(m);
            const pick = (i) => (i >= 0 ? num(r[i]) : null);
            cells.get(g).set(m, { v: iV >= 0 ? num(r[iV]) : null, auroc: pick(index.auroc), score: pick(index.score),
                fc: pick(index.fc), pct: pick(index.pct), higher: pick(index.higher), scored: pick(index.scored), rank: iRank >= 0 ? num(r[iRank]) : null });
        });

        // The groups shown: the ones chosen (Group, or the older one-group setting), in the summary's order.
        const chosen = Array.isArray(o.groups) && o.groups.length ? new Set(o.groups.map(String))
            : (o.group ? new Set([String(o.group)]) : null);
        const shown = chosen ? groups.filter((g) => chosen.has(g)) : groups;

        const top = clamp(Math.round(num(o.top) || 5), 1, 50);
        const passes = (e) => e && e.v !== null && e.v > floor && (prevalence === null || (e.pct ?? 0) >= prevalence);
        const tops = new Map();
        shown.forEach((g) => {
            const list = Array.from(cells.get(g).entries()).filter(([, e]) => passes(e))
                .sort((a, b) => b[1].v - a[1].v).slice(0, top).map(([m]) => m);
            tops.set(g, list);
        });
        const topSet = new Map(shown.map((g) => [g, new Set(tops.get(g))]));

        // The markers shown: the ones chosen, else every one (Show all), else each shown group's top.
        let markers;
        if (Array.isArray(o.markers) && o.markers.length) markers = o.markers.map(String).filter((m) => allMarkers.has(m));
        else if (o.all) markers = Array.from(allMarkers);
        else {
            const out = new Set();
            shown.forEach((g) => tops.get(g).forEach((m) => out.add(m)));
            markers = Array.from(out);
        }
        const value = (g, m) => { const e = cells.get(g).get(m); return e ? e.v : null; };
        const best = (m) => shown.reduce((acc, g) => { const v = value(g, m); return v !== null && v > acc ? v : acc; }, -Infinity);
        const sort = o.sort || "group";
        if (sort === "name") markers.sort(natural);
        else if (sort === "best") markers.sort((a, b) => best(b) - best(a) || natural(a, b));
        else {
            // By group: each marker under the group it leads (its top there, else its highest value), strongest
            // first, so the matrix reads as a diagonal.
            const home = new Map(markers.map((m) => {
                let at = shown.findIndex((g) => topSet.get(g).has(m));
                if (at < 0) {
                    let hi = -Infinity;
                    shown.forEach((g, i) => { const v = value(g, m); if (v !== null && v > hi) { hi = v; at = i; } });
                }
                return [m, at < 0 ? shown.length : at];
            }));
            markers.sort((a, b) => home.get(a) - home.get(b)
                || (value(shown[home.get(b)] || "", b) ?? -Infinity) - (value(shown[home.get(a)] || "", a) ?? -Infinity)
                || natural(a, b));
        }

        // One scale for every group: AUROC from no difference to complete separation; otherwise from 0 to the
        // highest shown.
        let hi = 0;
        if (!isAuc) shown.forEach((g) => markers.forEach((m) => { const v = value(g, m); if (v !== null && v > hi) hi = v; }));
        const domain = isAuc ? [0.5, 1] : [0, hi || 1];

        const kind = (g, m) => {
            const e = cells.get(g).get(m);
            if (!e || e.v === null) return "none";
            if (prevalence !== null && (e.pct ?? 0) < prevalence) return "rare";
            if (e.v <= floor) return "low";
            return topSet.get(g).has(m) ? "top" : "rest";
        };
        const share = (v) => (v === null ? 0 : clamp((v - domain[0]) / ((domain[1] - domain[0]) || 1), 0, 1));
        // The heatmap's place on the diverging map: AUROC as it is (0.5 the middle); a score or fold change about
        // 0, out to the largest shown either way.
        let reach = 0;
        if (!isAuc) shown.forEach((g) => markers.forEach((mk) => { const v = value(g, mk); if (v !== null && Math.abs(v) > reach) reach = Math.abs(v); }));
        const heat = (v) => (v === null ? 0.5 : isAuc ? clamp(v, 0, 1) : clamp((v + (reach || 1)) / (2 * (reach || 1)), 0, 1));
        const heatDomain = isAuc ? [0, 1] : [-(reach || 1), reach || 1];
        const many = ((body.contract || {}).across || {}).many || "images";
        return { many, rank, isAuc, measure: MEASURE[rank], floor, prevalence, top, groups, shown, markers, cells, tops,
            domain, kind, share, heat, heatDomain, entry: (g, m) => cells.get(g).get(m) || null, all: Boolean(o.all) };
    }

    const fmt = (m, v) => (v === null || v === undefined ? "—" : m.isAuc ? v.toFixed(2) : v.toFixed(Math.abs(v) >= 10 ? 1 : 2));

    function rampColor(t) {
        const x = clamp(t, 0, 1) * (RAMP.length - 1);
        const i = Math.floor(x);
        if (i >= RAMP.length - 1) return RAMP[RAMP.length - 1];
        const a = hex(RAMP[i]);
        const b = hex(RAMP[i + 1]);
        const f = x - i;
        return "rgb(" + a.map((c, k) => Math.round(c + (b[k] - c) * f)).join(",") + ")";
    }

    function hex(s) {
        const v = parseInt(s.slice(1), 16);
        return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
    }

    /** A suggested name without the tier it ends with ("T cell (likely)", "T cell?"): the tier is said beside it. */
    function bareName(name) {
        return String(name || "").replace(/\s*\((likely|low|uncertain)\)\s*$/i, "").replace(/\?\s*$/, "").trim();
    }

    // -- the one hover card -------------------------------------------------------

    let tip = null;
    function showTip(x, y, lines) {
        if (!tip) {
            tip = h("div.sm-mk-tip", { role: "tooltip" });
            document.body.append(tip);
        }
        tip.textContent = "";
        lines.forEach((line, i) => tip.append(h(i === 0 ? "div.sm-mk-tip-head" : "div.sm-mk-tip-row", null, line)));
        tip.hidden = false;
        const r = tip.getBoundingClientRect();
        const left = x + 14 + r.width > window.innerWidth - 8 ? x - r.width - 12 : x + 14;
        const top = y + 16 + r.height > window.innerHeight - 8 ? y - r.height - 10 : y + 16;
        tip.style.left = Math.max(8, left) + "px";
        tip.style.top = Math.max(8, top) + "px";
    }
    function hideTip() { if (tip) tip.hidden = true; }

    // -- the view -------------------------------------------------------------------

    function render(o) {
        const opts = Object.assign({}, o.opts || {});
        const m = model(o.body || {}, opts);
        // What a press on a bar does: that marker on the tissue, where the step can show it.
        m.onMarker = o.onMarker || null;
        const display = ["dots", "bars", "heat"].includes(opts.display) ? opts.display : "dots";
        const density = SIZES[opts.density] ? opts.density : "compact";
        const values = opts.values !== false;
        const colorOf = o.colorOf || (() => "#8993a3");
        const nameOf = o.nameOf || (() => null);
        const group = (g) => {
            const rec = nameOf(g);
            return { color: colorOf(g, m.groups.indexOf(g)), name: rec && rec.name ? bareName(rec.name) : "",
                full: rec && rec.name ? rec.name : "", tier: rec && rec.tier ? TIERS[rec.tier] || rec.tier : "",
                tierKey: rec && rec.tier ? String(rec.tier) : "" };
        };
        const root = h("div.sm-mk.is-" + display + ".is-" + density);
        const meta = [m.shown.length + " of " + m.groups.length + " groups",
            m.markers.length + " marker" + (m.markers.length === 1 ? "" : "s"),
            "ranked by " + m.measure, m.all ? "every marker" : "top " + m.top + " each"];
        if (m.isAuc && m.floor > 0.5) meta.push("AUROC over " + m.floor.toFixed(2));
        root.append(h("div.sm-mk-meta", null, meta.join(" · "),
            window.ScimapUi && window.ScimapUi.names ? window.ScimapUi.names.inferred("sm-mk-inferred") : null));
        if (!m.shown.length) {
            root.append(empty("No group is chosen", "Choose groups in Customize."));
            return root;
        }
        if (display === "bars") root.append(bars(m, group, density, values));
        else if (!m.markers.length) root.append(empty("No marker passes these settings",
            m.isAuc ? "Lower the minimum AUROC, or show every marker." : "Show every marker."));
        else root.append(matrix(m, group, display, density, values, o.key || ""));
        return root;
    }

    function empty(title, hint) {
        return h("div.sm-mk-empty", null, h("strong", null, title), hint ? h("span", null, hint) : null);
    }

    // -- bars: one small panel per group ------------------------------------------------

    function bars(m, group, density, values) {
        const wrap = h("div.sm-mk-bars", { style: { "--mk-panel": SIZES[density].panel + "px", "--mk-row": SIZES[density].row + "px" } });
        m.shown.forEach((g) => {
            const info = group(g);
            const list = m.tops.get(g);
            const panel = h("section.sm-mk-panel", null, head(g, info));
            if (!list.length) panel.append(whyNone(m, g));
            else {
                const rows = h("div.sm-mk-rows");
                list.forEach((marker) => {
                    const e = m.entry(g, marker);
                    const go = m.onMarker ? () => m.onMarker(marker, g) : null;
                    rows.append(h("div.sm-mk-bar-row" + (go ? ".is-link" : ""), { title: marker + ": " + m.measure + " " + fmt(m, e.v) + detail(m, e)
                        + (go ? "\nClick to see it in tissue" : ""), ...(go ? { role: "button", tabindex: "0", onclick: go,
                        onkeydown: (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); go(); } } } : {}) },
                        h("span.sm-mk-bar-name", null, marker),
                        h("span.sm-mk-track", null, h("span.sm-mk-fill", { style: { width: (100 * m.share(e.v)).toFixed(1) + "%", background: info.color } })),
                        values ? h("span.sm-mk-val", null, fmt(m, e.v)) : null));
                });
                panel.append(rows);
                // Fewer bars than asked: said, so Top per group never seems to do nothing.
                if (list.length < m.top) {
                    const rest = m.top - list.length;
                    panel.append(h("div.sm-mk-short", null, rest + " more " + (m.isAuc ? "≤ " + m.floor.toFixed(2) : "not higher")));
                }
            }
            wrap.append(panel);
        });
        const axis = m.isAuc ? "Bars: AUROC from 0.5 (no difference, the left edge) to 1.0 (complete separation)"
            : "Bars: " + m.measure.toLowerCase() + " from 0 to " + fmt(m, m.domain[1]) + ", the same scale in every group";
        return h("div.sm-mk-barwrap", null, wrap, h("p.sm-mk-axis", null, axis));
    }

    function head(g, info) {
        return h("header.sm-mk-head", { title: info.full ? g + " · " + info.full : g },
            h("span.sm-mk-dot", { style: { background: info.color } }),
            h("span.sm-mk-id", null, g),
            info.name ? h("span.sm-mk-name", null, info.name) : null,
            info.tier ? h("span.sm-mk-tier", { "data-tier": info.tierKey }, info.tier) : null);
    }

    /** Why a group has no bar, said in its panel (never an empty plot). */
    function whyNone(m, g) {
        let best = null;
        let rare = false;
        m.cells.get(g).forEach((e) => {
            if (e.v === null) return;
            if (m.prevalence !== null && (e.pct ?? 0) < m.prevalence) { if (e.v > m.floor) rare = true; return; }
            if (best === null || e.v > best) best = e.v;
        });
        const said = best === null ? "No marker has a value for this group."
            : m.isAuc ? "Best AUROC " + best.toFixed(2) + (m.floor > 0.5 ? ", under the " + m.floor.toFixed(2) + " minimum." : ": no marker sets it apart.")
                : "No marker is higher here than in the other groups.";
        return h("div.sm-mk-none", null, said,
            rare ? h("span", null, " Its stronger markers are expressed by under " + Math.round(m.prevalence) + "% of its cells.") : null);
    }

    function detail(m, e) {
        const parts = [];
        if (!m.isAuc && e.auroc !== null) parts.push("AUROC " + e.auroc.toFixed(2));
        if (m.rank !== "logFC" && e.fc !== null) parts.push("log FC " + e.fc.toFixed(2));
        if (e.pct !== null) parts.push(e.pct.toFixed(0) + "% of the group express it");
        if (e.scored) parts.push("higher in " + e.higher + " of " + e.scored + " " + m.many);
        return parts.length ? " · " + parts.join(" · ") : "";
    }

    // -- dots and heatmap: a virtualised matrix, markers down, groups across -----------------

    function matrix(m, group, display, density, values, key) {
        const state = kept.get(key) || {};
        let cell = clamp(state.cell || SIZES[density].cell, ZOOM.min, ZOOM.max);
        if (state.density !== density) cell = SIZES[density].cell;
        state.density = density;
        kept.set(key, state);
        const infos = m.shown.map(group);
        const longest = m.markers.reduce((a, s) => Math.max(a, s.length), 0);
        const labelW = clamp(Math.round(longest * 6.6) + 18, 64, 180);
        // Each column's head: the group, and its suggested name read upward beside it.
        const heads = m.shown.map((g, i) => {
            const name = infos[i].name;
            return name.length > NAME_CHARS ? name.slice(0, NAME_CHARS - 1) + "…" : name;
        });
        const longestId = m.shown.reduce((a, g, i) => Math.max(a, String(g).length + (heads[i] ? heads[i].length + 1 : 0)), 0);

        const scroller = h("div.sm-mk-scroll", { tabindex: "0", role: "grid",
            "aria-label": m.measure + " of " + m.markers.length + " markers in " + m.shown.length + " groups" });
        const inner = h("div.sm-mk-inner");
        const headRow = h("div.sm-mk-colhead");
        const corner = h("div.sm-mk-corner", null, display === "heat" ? m.measure : "");
        const bodyNode = h("div.sm-mk-body");
        inner.append(headRow, bodyNode);
        scroller.append(inner);
        const rows = new Map(); // index -> row node
        let colNodes = [];
        // A column's width: the cell, or wider to fill the row (`fitW`, measured once in the page).
        let fitW = 0;
        let colW = cell;

        function layout() {
            colW = Math.max(cell, Math.min(fitW, FIT_MAX));
            const rotated = longestId > 2 || colW < 18;
            const headH = rotated ? clamp(Math.round(longestId * 6.4) + 26, 40, 190) : 40;
            inner.style.width = labelW + m.shown.length * colW + "px";
            inner.style.setProperty("--mk-cell", cell + "px");
            inner.style.setProperty("--mk-col", colW + "px");
            inner.style.setProperty("--mk-label", labelW + "px");
            inner.style.setProperty("--mk-head", headH + "px");
            bodyNode.style.height = m.markers.length * cell + "px";
            scroller.style.maxHeight = "min(70vh, " + (headH + m.markers.length * cell + 2) + "px)";
            headRow.textContent = "";
            headRow.append(corner);
            colNodes = m.shown.map((g, i) => {
                const info = infos[i];
                const node = h("div.sm-mk-col" + (rotated ? ".is-rotated" : ""), { "data-c": String(i) },
                    h("span.sm-mk-dot", { style: { background: info.color } }),
                    colW >= 12 ? h("span.sm-mk-colid", null, h("b", null, g), heads[i] ? h("span.sm-mk-colname", null, heads[i]) : null) : null);
                headRow.append(node);
                return node;
            });
            rows.forEach((node) => node.remove());
            rows.clear();
            paintRows();
        }

        function rowNode(r) {
            const marker = m.markers[r];
            const node = h("div.sm-mk-row", { "data-r": String(r), style: { top: r * cell + "px" } },
                h("div.sm-mk-rl", null, marker));
            m.shown.forEach((g, c) => node.append(cellNode(g, marker, c)));
            return node;
        }

        function cellNode(g, marker, c) {
            const kind = m.kind(g, marker);
            const e = m.entry(g, marker);
            const node = h("div.sm-mk-c.is-" + kind, { "data-c": String(c) });
            if (display === "heat") {
                if (kind !== "none") node.style.background = rampColor(m.heat(e.v));
                if (values && kind !== "none" && colW >= 26 && cell >= 16) {
                    node.append(h("span.sm-mk-num" + (Math.abs(m.heat(e.v) - 0.5) > 0.3 ? ".is-light" : ""), null,
                        fmt(m, e.v).replace(/^0\./, ".")));
                }
                return node;
            }
            if (kind === "none") return node;
            const big = Math.min(cell * 0.84, colW * 0.84, DOT_MAX);
            const d = kind === "low" ? 3 : Math.max(4, 4 + m.share(e.v) * (big - 4));
            const dot = h("span.sm-mk-mark", { style: { width: d.toFixed(1) + "px", height: d.toFixed(1) + "px" } });
            if (kind === "top") dot.style.background = infos[c].color;
            node.append(dot);
            if (values && cell >= 30 && kind !== "low") node.append(h("span.sm-mk-num.is-under", null, fmt(m, e.v).replace(/^0\./, ".")));
            return node;
        }

        function paintRows() {
            const headH = parseFloat(inner.style.getPropertyValue("--mk-head")) || 40;
            const view = scroller.clientHeight || 600;
            const first = Math.max(0, Math.floor((scroller.scrollTop - headH) / cell) - 6);
            const last = Math.min(m.markers.length - 1, Math.ceil((scroller.scrollTop + view) / cell) + 6);
            rows.forEach((node, r) => { if (r < first || r > last) { node.remove(); rows.delete(r); } });
            for (let r = first; r <= last; r += 1) {
                if (rows.has(r)) continue;
                const node = rowNode(r);
                rows.set(r, node);
                bodyNode.append(node);
            }
            state.top = scroller.scrollTop;
            state.left = scroller.scrollLeft;
        }
        // Scroll events come at most once a frame: the rows in view are laid at once, never a frame late
        // (a fast scroll would show blank rows).
        scroller.addEventListener("scroll", () => {
            hideTip();
            paintRows();
        }, { passive: true });

        // Zoom: about the pointer (Ctrl/Cmd + wheel), or the centre (the buttons).
        function zoomTo(next, px, py) {
            next = clamp(Math.round(next), ZOOM.min, ZOOM.max);
            if (next === cell) return;
            const r = scroller.getBoundingClientRect();
            const ax = px === undefined ? scroller.clientWidth / 2 : px - r.left;
            const ay = py === undefined ? scroller.clientHeight / 2 : py - r.top;
            const fx = (scroller.scrollLeft + ax - labelW) / colW;
            const fy = (scroller.scrollTop + ay) / cell;
            cell = next;
            state.cell = cell;
            layout();
            scroller.scrollLeft = Math.max(0, fx * colW + labelW - ax);
            scroller.scrollTop = Math.max(0, fy * cell - ay);
            paintRows();
            zoomLabel.textContent = Math.round((100 * cell) / SIZES[density].cell) + "%";
        }
        scroller.addEventListener("wheel", (e) => {
            if (!(e.ctrlKey || e.metaKey)) return;
            e.preventDefault();
            zoomTo(cell * Math.exp(-e.deltaY * 0.004), e.clientX, e.clientY);
        }, { passive: false });

        // Hover: the cell's numbers, its row and column marked.
        let marked = null;
        function mark(r, c) {
            if (marked) marked.forEach((n) => n && n.classList.remove("is-hot"));
            const row = r === null ? null : rows.get(r);
            marked = [row && row.firstChild, c === null ? null : colNodes[c]];
            marked.forEach((n) => n && n.classList.add("is-hot"));
        }
        scroller.addEventListener("pointermove", (e) => {
            const node = e.target.closest && e.target.closest(".sm-mk-c, .sm-mk-rl, .sm-mk-col");
            if (!node) { hideTip(); mark(null, null); return; }
            const rowEl = node.closest(".sm-mk-row");
            const r = rowEl ? Number(rowEl.dataset.r) : null;
            const c = node.dataset.c !== undefined ? Number(node.dataset.c) : null;
            mark(r, c);
            if (node.classList.contains("sm-mk-rl")) { showTip(e.clientX, e.clientY, [m.markers[r]]); return; }
            const g = m.shown[c];
            const info = infos[c];
            const name = (info.full ? g + " · " + info.full : g) + (info.tier ? " (" + info.tier.toLowerCase() + ")" : "");
            if (r === null) { showTip(e.clientX, e.clientY, [name, (m.tops.get(g) || []).length + " top markers"]); return; }
            const marker = m.markers[r];
            const ent = m.entry(g, marker);
            const kind = m.kind(g, marker);
            const lines = [marker + " in " + name];
            if (!ent || ent.v === null) lines.push("No value in the ranking");
            else {
                lines.push(m.measure + " " + fmt(m, ent.v) + (ent.rank !== null ? " · rank " + ent.rank : ""));
                const more = detail(m, ent).replace(/^ · /, "");
                if (more) lines.push(more);
                if (kind === "top") lines.push("One of the group's top " + m.top);
                if (kind === "rare") lines.push("Expressed by under " + Math.round(m.prevalence) + "% of the group: never one of its top");
                if (kind === "low") lines.push(m.isAuc ? "At or under " + m.floor.toFixed(2) + ": does not set the group apart" : "Not higher here");
            }
            showTip(e.clientX, e.clientY, lines);
        });
        scroller.addEventListener("pointerleave", () => { hideTip(); mark(null, null); });

        // The key, under the matrix, with the zoom at its right.
        const zoomLabel = h("span.sm-mk-zoomval", null, Math.round((100 * cell) / SIZES[density].cell) + "%");
        const zbtn = (label, text, fn) => h("button.sm-mk-zbtn", { type: "button", "aria-label": label, "data-tooltip": label, onclick: fn }, text);
        const zoom = h("span.sm-mk-zoom", null,
            zbtn("Zoom out", "−", () => zoomTo(cell / 1.25)), zoomLabel, zbtn("Zoom in", "+", () => zoomTo(cell * 1.25)),
            zbtn("Reset zoom (Ctrl or ⌘ + scroll zooms)", "⟲", () => zoomTo(SIZES[density].cell)));
        const foot = h("div.sm-mk-foot", null, legend(m, display), zoom);

        const wrap = h("div.sm-mk-matrix", null, scroller, foot);
        layout();
        // Back where it was after a change of setting (the node is new each time). A matrix not yet zoomed fills
        // the width it has, up to roomy cells: a few groups never sit small in a corner.
        requestAnimationFrame(() => {
            if (!scroller.isConnected) return;
            fitW = Math.floor((wrap.clientWidth - labelW - 2) / Math.max(1, m.shown.length));
            if (Math.max(cell, Math.min(fitW, FIT_MAX)) !== colW) layout();
            scroller.scrollTop = state.top || 0;
            scroller.scrollLeft = state.left || 0;
            paintRows();
        });
        return wrap;
    }

    function legend(m, display) {
        const out = h("div.sm-mk-key");
        const item = (sw, text) => out.append(h("span.sm-mk-key-item", null, sw, text));
        if (display === "heat") {
            out.append(h("span.sm-mk-key-item", null, h("span.sm-mk-key-lo", null, fmt(m, m.heatDomain[0])),
                h("span.sm-mk-ramp", { style: { background: "linear-gradient(90deg," + RAMP.join(",") + ")" } }),
                h("span", null, fmt(m, m.heatDomain[1]) + " " + m.measure),
                h("span.sm-mk-key-note", null, m.isAuc ? "lower here · 0.5 no difference · higher here"
                    : "lower here · 0 no difference · higher here")));
            if (m.prevalence !== null) item(h("span.sm-mk-sw.is-rare"), "under " + Math.round(m.prevalence) + "% of the group");
            item(h("span.sm-mk-sw.is-none"), "no value");
            return out;
        }
        const scale = m.isAuc ? [0.6, 0.8, 1.0] : [m.domain[1] / 3, (2 * m.domain[1]) / 3, m.domain[1]];
        out.append(h("span.sm-mk-key-item", null, m.measure,
            scale.map((v) => { const d = 4 + m.share(v) * 12; return h("span.sm-mk-key-size", null,
                h("span.sm-mk-key-dot", { style: { width: d + "px", height: d + "px" } }), fmt(m, v)); })));
        item(h("span.sm-mk-key-dot.is-top"), "top " + m.top + " of the group, in its colour");
        item(h("span.sm-mk-key-dot"), "ranked lower");
        if (m.prevalence !== null) item(h("span.sm-mk-key-dot.is-rare"), "under " + Math.round(m.prevalence) + "% of the group");
        item(h("span.sm-mk-key-dot.is-low"), m.isAuc ? "at or under " + m.floor.toFixed(2) : "not higher");
        item(h("span.sm-mk-key-dash"), "no value");
        return out;
    }

    /** What is shown, as rows for a CSV: one row per group and marker. */
    function csv(body, opts) {
        const m = model(body || {}, opts || {});
        const header = ["group", "marker", "auroc", "score", "log_fold_change", "pct_of_group", "rank", "top_of_group", "state"];
        const rows = [];
        const pairs = (opts || {}).display === "bars"
            ? m.shown.flatMap((g) => m.tops.get(g).map((mk) => [g, mk]))
            : m.shown.flatMap((g) => m.markers.map((mk) => [g, mk]));
        pairs.forEach(([g, mk]) => {
            const e = m.entry(g, mk) || {};
            const kind = m.kind(g, mk);
            rows.push([g, mk, e.auroc ?? "", e.score ?? "", e.fc ?? "", e.pct ?? "", e.rank ?? "", kind === "top" ? "yes" : "no", kind]);
        });
        return [header, rows];
    }

    return { render, csv, model };
})();
