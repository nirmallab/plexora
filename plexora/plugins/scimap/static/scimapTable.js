// A read-only table that is only ever drawn where it is looked at.
//
// View data shows blocks of an AnnData that can hold a million rows and
// thousands of columns, so neither the rows nor the columns are all drawn:
// the table keeps a sizer as large as the whole block, draws the rows and
// columns inside the scrolled window (plus a few around it), and asks for
// the values a page at a time (100 rows by 40 columns), keeping what came
// back. The first column (the row's name) and the header stay put.
//
// Generic on purpose: the caller says how many rows there are, what the
// columns are and how to fetch a window; scimapData.js maps that onto the
// server's `/dataview/table`.
//
//   ScimapTable.create({
//     columns: [{name, dtype, kind, role, made_by}],
//     rows,                      total rows (may grow once the first page says)
//     fetch(r0, r1, c0, c1)      -> Promise<{rows: [[...]], index: [...], total?}>
//     indexLabel,                header of the row-name column ("cell", "marker")
//     numeric,                   right-aligned numbers, a narrower column
//     summary(column)            -> Promise<stats> for the header's popover, or null
//     sort(column, descending)   re-reads in that order (the caller refetches), or null
//     sorted: {column, descending}
//     empty                      what shows with no columns
//   }) -> {node, destroy, reload}
window.ScimapTable = (function () {
    "use strict";
    const { h, icon } = window.ScimapDom;
    const ROW = 28;
    const HEAD = 46;
    const OVER = 6;
    const PAGE = 100;
    const COLS = 40;

    const exact = new Intl.NumberFormat("en-US");
    const decimal = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });

    /** A value as the table writes it: numbers to four significant digits, ids whole. */
    function text(value) {
        if (value === null || value === undefined) return null;
        if (typeof value === "number") {
            if (!isFinite(value)) return String(value);
            if (Number.isInteger(value)) return exact.format(value);
            const a = Math.abs(value);
            if (a !== 0 && (a < 0.001 || a >= 1e9)) return value.toExponential(2);
            // Four significant digits, but never fewer than the whole part, with separators.
            return decimal.format(Number(value.toPrecision(Math.max(4, Math.floor(Math.log10(a || 1)) + 2))));
        }
        if (typeof value === "boolean") return value ? "True" : "False";
        if (Array.isArray(value)) return "[" + value.slice(0, 4).map((v) => text(v)).join(", ") + (value.length > 4 ? ", …" : "") + "]";
        if (typeof value === "object") return JSON.stringify(value).slice(0, 80);
        return String(value);
    }

    function create(options) {
        const o = Object.assign({ columns: [], rows: 0, indexLabel: "", numeric: false }, options || {});
        let total = Math.max(0, Number(o.rows) || 0);
        const colW = o.numeric ? 96 : 150;
        const indexW = o.indexWidth || 176;
        const pages = new Map();     // "r|c" -> {rows, index} | Promise
        let failed = null;
        let frame = 0;
        let destroyed = false;

        const sizer = h("div.sm-tbl-sizer");
        const headRow = h("div.sm-tbl-head", { role: "row" });
        const bodyRows = h("div.sm-tbl-rows", { role: "rowgroup" });
        sizer.append(headRow, bodyRows);
        const scroller = h("div.sm-tbl-scroll", { tabindex: "0", role: "grid", "aria-rowcount": String(total + 1),
            "aria-colcount": String(o.columns.length + 1) }, sizer);
        const status = h("div.sm-tbl-status", { role: "status", "aria-live": "polite" });
        const node = h("div.sm-tbl" + (o.numeric ? ".is-numeric" : ""), null, scroller, status);
        node.style.setProperty("--tbl-row", ROW + "px");
        node.style.setProperty("--tbl-head", HEAD + "px");
        node.style.setProperty("--tbl-col", colW + "px");
        node.style.setProperty("--tbl-index", indexW + "px");

        function size() {
            sizer.style.width = (indexW + o.columns.length * colW) + "px";
            sizer.style.height = (HEAD + total * ROW) + "px";
            scroller.setAttribute("aria-rowcount", String(total + 1));
        }

        function window_() {
            const top = scroller.scrollTop;
            const height = scroller.clientHeight || 400;
            const left = scroller.scrollLeft;
            const width = scroller.clientWidth || 600;
            const r0 = Math.max(0, Math.floor((top) / ROW) - OVER);
            const r1 = Math.min(total, Math.ceil((top + height - HEAD) / ROW) + OVER);
            const c0 = Math.max(0, Math.floor((left) / colW) - 2);
            const c1 = Math.min(o.columns.length, Math.ceil((left + width - indexW) / colW) + 2);
            return { r0, r1, c0, c1 };
        }

        function page(r, c) {
            const key = r + "|" + c;
            const hit = pages.get(key);
            if (hit && !(hit instanceof Promise)) return hit;
            if (!hit && !failed) {
                const r0 = r * PAGE;
                const c0 = c * COLS;
                const promise = Promise.resolve(o.fetch(r0, Math.min(total || r0 + PAGE, r0 + PAGE), c0, Math.min(o.columns.length, c0 + COLS)))
                    .then((answer) => {
                        if (destroyed) return;
                        pages.set(key, answer || { rows: [], index: [] });
                        if (answer && answer.total !== undefined && answer.total !== null && answer.total !== total) {
                            total = Math.max(0, Number(answer.total) || 0);
                            size();
                        }
                        status.textContent = "";
                        schedule();
                    })
                    .catch((err) => {
                        if (destroyed) return;
                        pages.delete(key);
                        failed = err;
                        paintFailure();
                    });
                pages.set(key, promise);
            }
            return null;
        }

        function paintFailure() {
            bodyRows.innerHTML = "";
            const view = window.ScimapError ? window.ScimapError.node(failed, { where: "step", ws: window.__scimap,
                retry: () => { failed = null; pages.clear(); paint(); } })
                : h("p", null, failed.message || String(failed));
            bodyRows.append(h("div.sm-tbl-failed", { style: { width: (scroller.clientWidth - 24) + "px" } }, view));
        }

        function headCell(col, j) {
            const sorted = o.sorted && o.sorted.column === col.name;
            const meta = [col.dtype ? h("span.sm-tbl-dtype", null, col.dtype) : null,
                col.role ? h("span.sm-tbl-role", null, col.role) : null,
                col.made_by ? h("span.sm-tbl-made", { "data-tooltip": "Made by " + col.made_by }, icon("history", "xs")) : null].filter(Boolean);
            const can = Boolean(o.summary || o.sort);
            const cell = h(can ? "button.sm-tbl-th" : "div.sm-tbl-th", { type: can ? "button" : null, role: "columnheader",
                "aria-colindex": String(j + 2), "aria-sort": sorted ? (o.sorted.descending ? "descending" : "ascending") : null,
                "aria-haspopup": can ? "dialog" : null, "data-tooltip": col.name,
                onclick: can ? (e) => openSummary(col, e.currentTarget) : null },
            h("span.sm-tbl-th-name", null, col.label || col.name, sorted ? icon(o.sorted.descending ? "down" : "up", "xs") : null),
            meta.length ? h("span.sm-tbl-th-meta", null, meta) : null);
            return cell;
        }

        function openSummary(col, anchor) {
            const UI = window.ScimapUi;
            const box = h("div.sm-tbl-pop", { role: "dialog", "aria-label": col.name },
                h("div.sm-tbl-pop-head", null, h("strong", null, col.name), col.dtype ? h("span.sm-tbl-dtype", null, col.dtype) : null),
                col.made_by ? h("p.sm-tbl-pop-made", null, icon("history", "xs"), "Made by " + col.made_by) : null);
            const stats = h("div.sm-tbl-pop-body");
            box.append(stats);
            if (o.sort) {
                box.append(h("div.sm-tbl-pop-sort", null,
                    h("button.sm-btn.sm-btn-sm.sm-btn-quiet", { type: "button", onclick: () => { UI.close(); o.sort(col.name, false); } }, icon("up", "xs"), h("span", null, "Sort ascending")),
                    h("button.sm-btn.sm-btn-sm.sm-btn-quiet", { type: "button", onclick: () => { UI.close(); o.sort(col.name, true); } }, icon("down", "xs"), h("span", null, "Sort descending")),
                    o.sorted && o.sorted.column ? h("button.sm-btn.sm-btn-sm.sm-btn-quiet", { type: "button", onclick: () => { UI.close(); o.sort(null, false); } }, h("span", null, "File order")) : null));
            }
            if (!UI.float(anchor, box, { width: 300 })) return;
            if (!o.summary) { stats.append(h("p.sm-muted", null, col.kind ? col.kind : "")); return; }
            stats.append(h("div.sm-tbl-pop-loading", null, h("span.sm-spin"), "Reading the column…"));
            Promise.resolve(o.summary(col)).then((s) => {
                stats.innerHTML = "";
                stats.append(summaryView(s));
            }).catch((err) => {
                stats.innerHTML = "";
                stats.append(h("p.sm-tbl-pop-err", null, icon("warning", "xs"), err.message || String(err)));
            });
        }

        function paint() {
            frame = 0;
            if (destroyed) return;
            if (!o.columns.length) {
                headRow.innerHTML = "";
                bodyRows.innerHTML = "";
                bodyRows.append(h("div.sm-tbl-empty", null, o.empty || "No columns."));
                return;
            }
            if (failed) return;
            const { r0, r1, c0, c1 } = window_();
            // The header: the row-name column, a gap for the columns scrolled past, the visible ones.
            headRow.innerHTML = "";
            headRow.append(h("div.sm-tbl-th.is-index", { role: "columnheader" }, h("span.sm-tbl-th-name", null, o.indexLabel || "")),
                h("span.sm-tbl-gap", { style: { width: (c0 * colW) + "px" } }));
            for (let j = c0; j < c1; j += 1) headRow.append(headCell(o.columns[j], j));
            bodyRows.innerHTML = "";
            let waiting = false;
            for (let i = r0; i < r1; i += 1) {
                const rp = Math.floor(i / PAGE);
                const first = page(rp, Math.floor(c0 / COLS));
                const label = first && first.index ? first.index[i - rp * PAGE] : null;
                const row = h("div.sm-tbl-tr" + (i % 2 ? ".is-odd" : ""), { role: "row", "aria-rowindex": String(i + 2),
                    style: { transform: "translateY(" + (HEAD + i * ROW) + "px)" } },
                h("div.sm-tbl-td.is-index", { role: "rowheader", title: label !== null && label !== undefined ? String(label) : null },
                    label !== null && label !== undefined ? String(label) : h("span.sm-tbl-rownum", null, exact.format(i))),
                h("span.sm-tbl-gap", { style: { width: (c0 * colW) + "px" } }));
                for (let j = c0; j < c1; j += 1) {
                    const cp = Math.floor(j / COLS);
                    const data = page(rp, cp);
                    if (!data) { waiting = true; row.append(h("div.sm-tbl-td.is-wait", { role: "gridcell" }, h("span.sm-tbl-skel"))); continue; }
                    const values = (data.rows || [])[i - rp * PAGE];
                    const value = values ? values[j - cp * COLS] : undefined;
                    const shown = text(value);
                    const num = typeof value === "number";
                    row.append(h("div.sm-tbl-td" + (num ? ".is-num" : "") + (shown === null ? ".is-na" : ""), { role: "gridcell", title: shown && shown.length > 18 ? shown : null },
                        shown === null ? "—" : shown));
                }
                bodyRows.append(row);
            }
            status.textContent = waiting ? "Reading rows " + exact.format(r0) + " to " + exact.format(r1) + "…" : "";
        }

        function schedule() {
            if (!frame) frame = requestAnimationFrame(paint);
        }

        scroller.addEventListener("scroll", schedule, { passive: true });
        const watch = typeof ResizeObserver === "function" ? new ResizeObserver(schedule) : null;
        if (watch) watch.observe(scroller);
        size();
        requestAnimationFrame(paint);

        return {
            node,
            reload(next) {
                Object.assign(o, next || {});
                if (next && next.rows !== undefined) total = Math.max(0, Number(next.rows) || 0);
                pages.clear();
                failed = null;
                size();
                scroller.scrollTop = 0;
                schedule();
            },
            destroy() {
                destroyed = true;
                if (watch) watch.disconnect();
                if (frame) cancelAnimationFrame(frame);
            },
        };
    }

    /** A column's exact statistics (`/dataview/column`): numbers or groups. */
    function summaryView(s) {
        const box = h("div.sm-tbl-stats");
        if (!s) return box;
        const kv = h("dl.sm-tbl-kv");
        const add = (k, v) => { if (v !== undefined && v !== null) kv.append(h("dt", null, k), h("dd", null, v)); };
        if (s.kind === "number") {
            add("Cells", exact.format(s.n));
            if (s.missing) add("Missing", exact.format(s.missing));
            add("Lowest", text(s.min));
            add("Median", text(s.median));
            add("Mean", text(s.mean));
            add("Highest", text(s.max));
            box.append(kv);
            const hist = s.histogram;
            if (hist && hist.counts && hist.counts.length) {
                const peak = Math.max(1, ...hist.counts);
                const w = 100 / hist.counts.length;
                let bars = "";
                hist.counts.forEach((c, i) => {
                    const hh = (c / peak) * 100;
                    bars += '<rect x="' + (i * w + w * 0.1).toFixed(3) + '" y="' + (100 - hh).toFixed(3) + '" width="' + (w * 0.8).toFixed(3) + '" height="' + hh.toFixed(3) + '"/>';
                });
                box.append(h("div.sm-tbl-hist", { html: '<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">' + bars + "</svg>" }));
            }
        } else {
            add("Cells", exact.format(s.n));
            add("Groups", exact.format(s.groups));
            box.append(kv);
            const top = (s.top || []).slice(0, 8);
            const peak = Math.max(1, ...top.map((t) => t.count));
            const list = h("div.sm-tbl-top");
            top.forEach((t) => list.append(h("div.sm-tbl-top-row", null,
                h("span.sm-tbl-top-name", { title: t.value }, t.value),
                h("span.sm-tbl-top-bar", null, h("span", { style: { width: ((t.count / peak) * 100).toFixed(1) + "%" } })),
                h("span.sm-tbl-top-n", null, exact.format(t.count)))));
            if (top.length) box.append(list);
            if ((s.groups || 0) > top.length) box.append(h("p.sm-muted.sm-tbl-more", null, "and " + exact.format(s.groups - top.length) + " more"));
        }
        return box;
    }

    return { create, text, summaryView };
})();
