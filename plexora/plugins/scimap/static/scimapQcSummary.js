// SCIMAP notebook: the QC review's last page (ScimapQc).
//
// Summary (final review): what the decisions change, before and after; every check with its findings, what each
// found and the decision made, a row a way back to it; what is left to decide; which findings overlap; per image,
// per sample group, per cell type; the notes about the dataset that are not cell decisions; what Apply does; Apply.
// (The Overview that opened the review went with the stepper, 2026-12-18: the review opens on the first check.)
//
// ScimapQcSummary.summary(api) -> { node, update() }
window.ScimapQcSummary = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const M = () => window.ScimapQcModel;
    const MANY = 12;

    function plural(k, word, many) { return n(k) + " " + (k === 1 ? word : many || word + "s"); }

    function bar(part, of, cls) {
        const w = of ? Math.max(0, Math.min(100, 100 * part / of)) : 0;
        return h("span.sm-qr-bar" + (cls ? "." + cls : ""), { "aria-hidden": "true" }, h("span", { style: { width: w.toFixed(2) + "%" } }));
    }

    function mark(api, f) {
        if (api.S.empty && api.S.empty.has(f.id)) return h("span.sm-qr-mark.is-none", { "aria-label": "Nothing flagged" });
        const c = M().choice(api.S.decisions, f);
        if (c === "exclude") return h("span.sm-qr-mark.is-out", { "aria-label": "Excluded" }, icon("minus", "xs"));
        if (c === "keep") return h("span.sm-qr-mark.is-kept", { "aria-label": "Kept" }, icon("check", "xs"));
        return h("span.sm-qr-mark.is-open", { "aria-label": "Not reviewed" });
    }

    function word(api, f) {
        if (api.S.empty && api.S.empty.has(f.id)) return "Nothing flagged";
        const c = M().choice(api.S.decisions, f);
        return c === "exclude" ? "Excluded" : c === "keep" ? "Kept" : "Not reviewed";
    }

    function suggestWord(f, ledger) {
        if (f.id === M().CYCLES && f.suggest === "exclude" && ledger.cycles) return "Exclude, through cycle " + ledger.cycles.suggest_through;
        return f.suggest === "exclude" ? "Exclude" : "Keep";
    }

    /** One page whose content is rebuilt on every change: the numbers are cheap, the page is small. */
    function page(cls, build) {
        const node = h("article." + cls);
        const update = () => {
            const top = node.parentElement ? node.parentElement.scrollTop : 0;
            node.textContent = "";
            node.append(...build().filter(Boolean));
            if (node.parentElement) node.parentElement.scrollTop = top;
        };
        update();
        return { node, update };
    }

    /** The cycles decision in words: the cycles kept, the images left out, whether the lost cells go. */
    function cyclesWords(ledger, decisions) {
        const out = M().outOf(ledger, decisions);
        return "cycles 1–" + M().throughOf(ledger, decisions) + (out.length ? " · " + plural(out.length, "image") + " excluded" : "")
            + (M().lostOf(decisions) ? " · lost cells removed" : " · lost cells kept");
    }

    /** What the run says about the dataset that is not a decision about cells. */
    function notes(api) {
        const S = api.S;
        const parts = [];
        const se = S.data.slide_effect;
        if (se && window.ScimapCells && window.ScimapCells.slideBlock) {
            try {
                const cell = api.cell();
                if (cell) parts.push(window.ScimapCells.slideBlock(cell, api.ctx(), se, null));
            } catch (err) { /* the slide note is not essential to the review */ }
        }
        (S.data.notes || []).forEach((note) => parts.push(h("p.sm-qr-dnote", null, icon("info", "xs"), h("span", null, note.text))));
        if (!parts.length) return null;
        return h("section.sm-qr-sec.sm-qr-dataset", null, h("h3.sm-qr-sec-title", null, "About the dataset"), ...parts);
    }

    // -- Summary ----------------------------------------------------------------------------------------------

    function summary(api) {
        const S = api.S;
        const ledger = S.ledger;
        const names = ledger.image_order || ledger.images || [];
        let typesKey = null, typesNode = null;

        return page("sm-qr-summary", () => {
            const imp = S.imp;
            const list = ledger.findings || [];
            const left = M().undecided(ledger, S.decisions);
            const out = list.filter((f) => M().choice(S.decisions, f) === "exclude");
            const kept = list.filter((f) => M().choice(S.decisions, f) === "keep");

            const tile = (label, before, after, sub) => h("div.sm-qr-tile.is-wide", null, h("span.sm-qr-tile-label", null, label),
                h("strong.sm-qr-tile-value", null, before, h("span.sm-qr-arrow", { "aria-label": "becomes" }, " → "), after),
                sub ? h("span.sm-qr-tile-sub", null, sub) : null);
            const gone = imp.images_gone;
            const head = h("header.sm-qr-fhead", null, h("h2.sm-qr-ftitle", null, "Summary"),
                h("p.sm-qr-short", null, "What your decisions change. A cell with two flags counts once."));
            const tiles = h("div.sm-qr-tiles",
                null,
                tile("Cells", n(imp.n), n(imp.kept), imp.excluded ? n(imp.excluded) + " left out · " + api.share(imp.excluded, imp.n) : "none left out"),
                names.length > 1 ? tile("Images", n(names.length), n(names.length - gone), gone ? plural(gone, "image") + " left with no cells" : "every image keeps cells") : null,
                imp.markers.of ? tile("Markers", n(imp.markers.of), n(imp.markers.kept), imp.markers.dropped.length ? "drops " + imp.markers.dropped.join(", ") : "every marker kept") : null);

            // Not reviewed
            const open = left.length ? h("section.sm-qr-sec.sm-qr-open", null,
                h("h3.sm-qr-sec-title", null, plural(left.length, "finding") + " not reviewed"),
                h("p.sm-qr-note", null, "Apply needs a decision on each: open them, or use the suggestions at the top."),
                h("ul.sm-qr-open-list", null, left.map((id) => {
                    const f = api.finding(id);
                    return h("li", null, h("button.sm-qr-link", { type: "button", onclick: () => api.go(id) }, f.title),
                        h("span.sm-muted", null, " · suggested: " + suggestWord(f, ledger).toLowerCase()));
                }))) : null;

            // Decisions, by check: a head row per check, then its findings
            const row = (f) => {
                const s = imp.findings[f.id] || { flagged: 0, added: 0, already: 0 };
                const c = M().choice(S.decisions, f);
                const effect = c === "exclude" ? (s.added ? n(s.added) + " would return if kept" : "every cell also excluded by another")
                    : s.added ? n(s.added) + " would leave if excluded" : "no change";
                const except = (S.decisions[f.id] || {}).except || [];
                return h("button.sm-qr-drow", { type: "button", role: "row", onclick: () => api.go(f.id) },
                    h("span.sm-qr-ocell.is-mark", { role: "cell" }, mark(api, f)),
                    h("span.sm-qr-ocell.is-name", { role: "cell" }, h("strong", null, f.title),
                        except.length ? h("span.sm-qr-oshort", null, "except in " + plural(except.length, "image")) : null,
                        f.id === M().CYCLES && c === "exclude" ? h("span.sm-qr-oshort", null, cyclesWords(ledger, S.decisions)) : null),
                    h("span.sm-qr-ocell.is-state", { role: "cell" }, word(api, f) + ((S.decisions[f.id] || {}).by === "suggestion" ? " (suggested)" : "")),
                    h("span.sm-qr-ocell.is-n", { role: "cell" }, n(s.flagged)),
                    h("span.sm-qr-ocell.is-effect", { role: "cell" }, effect),
                    icon("chevR", "xs"));
            };
            const rows = (api.checks ? api.checks() : [{ title: null, findings: list.map((f) => f.id) }]).flatMap((st) => {
                const mine = st.findings.map((id) => api.finding(id)).filter(Boolean);
                if (!mine.length) return [];
                const head = st.title ? h("div.sm-qr-dgroup", { role: "row" }, h("span.sm-qr-ocell.is-name", { role: "rowheader" }, st.title),
                    mine.every((f) => S.empty.has(f.id)) ? h("span.sm-qr-dgroup-said", null, "nothing found") : null) : null;
                return [head, ...mine.map(row)].filter(Boolean);
            });
            const decisions = h("section.sm-qr-sec", null, h("h3.sm-qr-sec-title", null, "Decisions"),
                h("div.sm-qr-dtable", { role: "table", "aria-label": "Decisions" },
                    h("div.sm-qr-ohead", { role: "row" }, h("span.sm-qr-ocell.is-mark"), h("span.sm-qr-ocell.is-name", { role: "columnheader" }, "Check and finding"),
                        h("span.sm-qr-ocell.is-state", { role: "columnheader" }, "Decision"), h("span.sm-qr-ocell.is-n", { role: "columnheader" }, "Flagged"),
                        h("span.sm-qr-ocell.is-effect", { role: "columnheader" }, "On its own"), h("span")),
                    rows));

            // Overlap
            const sets = (imp.sets || []).filter((s) => s.ids.length > 1);
            const overlap = out.length > 1 ? h("section.sm-qr-sec", null, h("h3.sm-qr-sec-title", null, "Where the excluded findings overlap"),
                sets.length ? h("div.sm-qr-sets", { role: "list" }, (imp.sets || []).slice(0, 10).map((s) => h("div.sm-qr-set", { role: "listitem" },
                    h("span.sm-qr-set-name", null, s.ids.map((id) => api.title(id)).join(" + ")),
                    bar(s.n, imp.excluded, s.ids.length > 1 ? "is-multi" : "is-flag"),
                    h("span.sm-qr-set-n", null, n(s.n)))))
                    : h("p.sm-qr-note", null, "No cell is excluded by more than one finding."),
                sets.length ? h("p.sm-qr-note", null, "Each bar: cells excluded by exactly these findings. Together, the "
                    + n(imp.excluded) + " cells left out.") : null) : null;

            // Per image
            const perImage = names.length > 1 ? (() => {
                const ranked = (imp.images || []).slice().filter((r) => r.n).sort((a, b) => (a.kept / a.n) - (b.kept / b.n));
                const row = (r) => h("div.sm-qr-set", { role: "listitem" }, h("span.sm-qr-set-name", { title: r.image }, r.image),
                    bar(r.kept, r.n, "is-keep"), h("span.sm-qr-set-n", null, api.share(r.kept, r.n) + " kept"));
                const many = ranked.length > MANY;
                const head = ranked.slice(0, many ? 8 : ranked.length);
                const rest = many ? ranked.slice(8) : [];
                return h("section.sm-qr-sec", null, h("h3.sm-qr-sec-title", null, "Cells kept per image, fewest first"),
                    h("div.sm-qr-sets", { role: "list" }, head.map(row)),
                    rest.length ? h("details.sm-qr-fold", null, h("summary", null, icon("chevR", "xs"), h("span", null, "The other " + rest.length + " images")),
                        h("div.sm-qr-sets", { role: "list" }, rest.map(row))) : null);
            })() : null;

            // Per sample group
            const samples = (S.data.samples || []).length && names.length > 1 ? (() => {
                const columns = S.data.samples;
                const which = columns.find((c) => c.column === api.fold("summaryBy", columns[0].column)) || columns[0];
                const totals = new Map();
                (imp.images || []).forEach((r) => {
                    const g = which.values[r.image] || "(none)";
                    const t = totals.get(g) || { n: 0, kept: 0 };
                    t.n += r.n; t.kept += r.kept;
                    totals.set(g, t);
                });
                const pickCol = columns.length > 1 ? h("select.sm-qr-select", { "aria-label": "Sample column",
                    onchange: (e) => { api.setFold("summaryBy", e.currentTarget.value); api.S.page.update(); } },
                columns.map((c) => h("option", { value: c.column, selected: c === which ? true : null }, c.column))) : null;
                return h("section.sm-qr-sec", null, h("h3.sm-qr-sec-title", null, "Cells kept per " + which.column), pickCol,
                    h("div.sm-qr-sets", { role: "list" }, Array.from(totals.entries())
                        .sort((a, b) => String(a[0]).localeCompare(String(b[0]), undefined, { numeric: true }))
                        .map(([g, t]) => h("div.sm-qr-set", { role: "listitem" }, h("span.sm-qr-set-name", null, g),
                            bar(t.kept, t.n, "is-keep"), h("span.sm-qr-set-n", null, api.share(t.kept, t.n) + " kept · " + n(t.n - t.kept) + " out")))),
                    h("p.sm-qr-note", null, "A group losing far more than the others can bias comparisons."));
            })() : null;

            // Per cell type, read from the data when asked (one request per draft)
            const key = JSON.stringify(S.decisions);
            if (typesKey !== key) { typesKey = key; typesNode = null; }
            const types = imp.excluded ? h("details.sm-qr-fold", { open: api.fold("types", false) ? true : null,
                ontoggle: (e) => { api.setFold("types", e.currentTarget.open); if (e.currentTarget.open) fillTypes(e.currentTarget); } },
            h("summary", null, icon("chevR", "xs"), h("span", null, "By cell type"))) : null;
            if (types && api.fold("types", false)) fillTypes(types);
            function fillTypes(box) {
                if (box.querySelector(".sm-qr-types")) return;
                if (typesNode) { box.append(typesNode); return; }
                const wait = h("div.sm-qr-wait.sm-qr-types", null, h("span.sm-qr-spin", { "aria-hidden": "true" }), "Counting each cell type…");
                box.append(wait);
                const asked = key;
                api.byType(S.decisions).then((r) => {
                    if (asked !== typesKey) return;
                    const node = !r ? h("p.sm-qr-note.sm-qr-types", null, "The cells have no cell-type labels yet, so this cannot be counted.")
                        : h("div.sm-qr-types", null,
                            h("p.sm-qr-note", null, (r.column_title || r.column) + " · " + (r.overall || 0) + "% of all cells left out"),
                            h("div.sm-qr-sets", { role: "list" }, (r.rows || []).map((t) => h("div.sm-qr-set", { role: "listitem" },
                                h("span.sm-qr-set-name", { title: t.type }, t.type), bar(t.pct || 0, 100, "is-flag"),
                                h("span.sm-qr-set-n", null, (t.pct || 0) + "% out")))),
                            r.warn ? h("p.sm-qr-warn", { role: "note" }, icon("warning", "xs"), h("span", null, r.warn + " The share of that type would drop.")) : null);
                    typesNode = node;
                    wait.replaceWith(node);
                }).catch((err) => { wait.replaceWith(h("p.sm-qr-empty.sm-qr-types", { role: "alert" }, (err && err.message) || "Not counted.")); });
            }
            const effects = h("section.sm-qr-sec", null, h("h3.sm-qr-sec-title", null, "Who is left out"),
                h("p.sm-qr-note", null, "Uneven losses limit what later steps can compare."),
                perImage, samples, types);

            // What Apply does
            const subset = S.data.subset;
            const steps = [];
            if (!imp.excluded && !imp.markers.dropped.length) {
                steps.push("Records every finding as kept; no Subset step is made.");
            } else {
                steps.push((subset ? "Updates the Subset step “Passed quality”" : "Adds a Subset step “Passed quality”")
                    + " with the " + n(imp.kept) + " cells kept (" + api.share(imp.kept, imp.n) + ").");
                if (imp.markers.dropped.length) steps.push("Drops " + plural(imp.markers.dropped.length, "marker") + " imaged after cycle " + imp.through + ": " + imp.markers.dropped.join(", ") + ".");
                if (S.switch && S.switch.length) steps.push("Switches the step you came from to read Passed quality.");
                else steps.push("New steps read Passed quality; steps already reading it need a rerun.");
            }
            steps.push("Deletes nothing: the flags stay in the data, and you can review again.");
            const applied = S.data.applied;
            const drift = applied && !applied.stale && JSON.stringify(applied.decisions || {}) !== JSON.stringify(S.decisions);
            // Apply: the step the whole review is for, first on the Summary, large, saying what it keeps.
            const done = !!applied && !applied.stale && !drift;
            const state = left.length ? "blocked" : done ? "done" : "ready";
            const applyBtn = button(done ? "Apply again" : "Apply decisions", { kind: "primary", icon: "check",
                class: "sm-qr-apply is-big", disabled: left.length > 0, onclick: async (e) => {
                    const b = e.currentTarget;
                    b.disabled = true;
                    const ok = await api.apply();
                    if (!ok && b.isConnected) b.disabled = false;
                } });
            const useAll = left.length ? button("Use the suggestions for the " + left.length + " not reviewed", { class: "sm-qr-apply-sug", icon: "wand",
                onclick: () => api.useSuggestions() }) : null;
            const changes = imp.excluded || imp.markers.dropped.length;
            const headline = changes
                ? "Keep " + n(imp.kept) + " of " + n(imp.n) + " cells (" + api.share(imp.kept, imp.n) + ")"
                    + (imp.markers.dropped.length ? " and " + imp.markers.kept + " of " + imp.markers.of + " markers" : "")
                : "Keep every cell";
            const kicker = left.length ? "Not ready to apply"
                : done ? "Applied" : applied ? (applied.stale ? "Applied to an earlier run" : "Changed since it was applied") : "Ready to apply";
            const doing = h("section.sm-qr-sec.sm-qr-applycard", { "data-state": state, "aria-label": "Apply" },
                h("div.sm-qr-applycard-main", null,
                    h("div.sm-qr-applycard-text", null, h("span.sm-qr-applycard-kicker", null, kicker), h("strong.sm-qr-applycard-head", null,
                        left.length ? plural(left.length, "finding") + " still to decide: open them below, or use the suggestions"
                            : headline)),
                    h("div.sm-qr-applycard-actions", null, useAll, applyBtn)),
                h("ol.sm-qr-applycard-steps", { "aria-label": "What Apply does" }, steps.map((t) => h("li", null, t))));

            return [head, doing, tiles, open, decisions, overlap, effects, notes(api)].filter(Boolean);
        });
    }

    return { summary };
})();
