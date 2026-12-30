// The Advanced analysis library: every tool of a library category
// (tools.LIBRARY) as a card, opened from the quiet link at the end of the
// tool list. A card is a diagram of what the analysis looks at, its icon and
// name, one line on what it reveals (tools.CARDS, worded for the data by
// modes.TEXT), what it needs first when it cannot run, and a foot: its group
// on the left, its one action on the right.
//
//   ready      Add step
//   blocked    the server's own reason; the step that unlocks it ("Add Clustering"), if any
//   not for    SCIMAP Pro's reason; "Use <tool>" when another tool fits the data instead
//
// The action is the card's only button (no button inside a button); a click
// anywhere else on the card presses it. Arrow keys move between the actions.
// It grows without a redesign: a search from the start, and groups
// (tools.CARDS `group`) once it holds more than GROUPS_FROM cards.
window.ScimapAnalysisLibrary = (function () {
    "use strict";
    const { h, icon, iconButton } = window.ScimapDom;

    //: Past this many cards the library shows its groups as filters.
    const GROUPS_FROM = 10;

    /** The library's tools in catalogue order, each with its state for this notebook:
     *  `ready`, `blocked` (a reason, perhaps a fix) or `notfor` (SCIMAP Pro's reason). */
    function entries(ws) {
        const avail = (ws.view && ws.view.availability) || {};
        const order = Object.keys(ws.allTools || ws.tools || {});
        return order.map((id) => (ws.tools || {})[id]).filter((t) => t && t.card && !t.retired).map((t) => {
            const a = avail[t.id] || {};
            const off = a.not_for || (a.hidden ? { reason: a.reason } : null);
            let state = "ready";
            if (off && !a.enabled) state = "notfor";
            else if (!a.enabled) state = "blocked";
            return { tool: t, a, off, state };
        });
    }

    function matches(e, q) {
        if (!q) return true;
        const t = e.tool;
        return [t.name, t.card.line, t.summary, t.card.group].some((s) => String(s || "").toLowerCase().includes(q));
    }

    /** What a card that cannot run says, and the step that unlocks it. */
    function need(e) {
        if (e.state === "notfor") return { text: (e.off && e.off.reason) || "Not for this data", fix: null, instead: e.off && e.off.instead };
        if (e.state !== "blocked") return null;
        return { text: e.a.reason || "Cannot run yet", fix: e.a.fix && e.a.fix.action ? e.a.fix : null };
    }

    /** The card's one action: `{label, primary, aria, go}` where `go` is what picking it does, or null. */
    function action(ws, e) {
        const t = e.tool;
        if (e.state === "ready") return { label: "Add step", primary: true, aria: "Add " + t.name, go: { tool: t.id } };
        const n = need(e);
        if (n && n.fix) return { label: n.fix.label, primary: false, aria: n.fix.label + ", to run " + t.name, go: { fix: n.fix } };
        const avail = (ws.view && ws.view.availability) || {};
        const other = n && n.instead && ws.tools[n.instead];
        if (other && (avail[n.instead] || {}).enabled) {
            return { label: "Use " + other.name, primary: false, aria: "Use " + other.name + " instead", go: { tool: n.instead } };
        }
        return null;
    }

    function card(ws, e, pick) {
        const t = e.tool;
        const n = need(e);
        const act = action(ws, e);
        const lineId = "sm-lib-line-" + t.id;
        const needId = "sm-lib-need-" + t.id;
        const cta = act ? h("button.sm-lib-cta" + (act.primary ? ".is-primary" : ""), {
            type: "button", "aria-label": act.aria, "aria-describedby": lineId + (n ? " " + needId : ""),
            onclick: (ev) => { if (ev && ev.stopPropagation) ev.stopPropagation(); pick(act.go); },
        }, act.primary ? icon("plus", "xs") : null, h("span", null, act.label), act.primary ? null : icon("arrowR", "xs")) : null;
        // What it needs sits with what it does, in the body; the foot is the same on every card.
        const needLine = n ? h("p.sm-lib-need", { id: needId }, icon(e.state === "notfor" ? "info" : "lock", "xs"),
            h("span", null, n.text)) : null;
        const acc = window.ScimapDiagrams.accent(t.card.diagram);
        return h("div.sm-lib-card", {
            // A string, so the custom properties reach the diagram, the icon tile and the frame's tint.
            style: "--sm-dg-acc:" + acc.color + ";--sm-dg-acc-soft:" + acc.soft + ";--sm-lib-tint:" + acc.tint,
            "data-tool": t.id, "data-guide": "tool:" + t.id, "data-state": e.state, role: "listitem",
            "aria-disabled": String(!act),
            // The whole card presses its action; the action itself is the only thing that takes focus.
            onclick: (ev) => { if (cta && !(ev && ev.target && ev.target.closest && ev.target.closest("button"))) cta.click(); },
        },
        h("span.sm-lib-art", null, window.ScimapDiagrams.el(t.card.diagram)),
        h("div.sm-lib-card-body", null,
            h("div.sm-lib-card-head", null, h("span.sm-lib-glyph", { "aria-hidden": "true" }, icon(t.icon, "sm")),
                h("strong.sm-lib-title", null, t.name),
                window.ScimapGuide ? window.ScimapGuide.compass(ws, t.id, { before: () => ws._libraryClose && ws._libraryClose() }) : null),
            h("p.sm-lib-card-line", { id: lineId }, t.card.line),
            needLine),
        h("div.sm-lib-card-foot", null, h("span.sm-lib-group", null, t.card.group || ""), cta));
    }

    /** Arrow keys move between the cards' actions as they sit on screen. */
    function arrows(scope, e) {
        const keys = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        const move = keys[e.key];
        if (!move) return;
        const items = Array.from(scope.querySelectorAll(".sm-lib-cta"));
        const at = items.indexOf(document.activeElement);
        if (at < 0) return;
        e.preventDefault();
        const box = (el) => el.closest(".sm-lib-card").getBoundingClientRect();
        let next = null;
        if (move[0]) {
            next = items[at + move[0]];
        } else {
            const here = box(items[at]);
            const rows = items.filter((c) => (move[1] > 0 ? box(c).top > here.top + 4 : box(c).top < here.top - 4));
            if (rows.length) {
                const tops = rows.map((c) => box(c).top);
                const rowTop = move[1] > 0 ? Math.min(...tops) : Math.max(...tops);
                const centre = here.left + here.width / 2;
                next = rows.filter((c) => Math.abs(box(c).top - rowTop) < 4).reduce((best, c) => {
                    const r = box(c);
                    const d = Math.abs(r.left + r.width / 2 - centre);
                    return !best || d < best.d ? { c, d } : best;
                }, null).c;
            }
        }
        if (next) next.focus();
    }

    /** Open the library over the notebook. Returns its close. */
    function open(ws) {
        if (ws._libraryClose) return ws._libraryClose;
        let q = "";
        let group = null;
        const all = entries(ws);
        const groups = [...new Set(all.filter((e) => e.state !== "notfor").map((e) => e.tool.card.group).filter(Boolean))];
        const grouped = all.length > GROUPS_FROM && groups.length > 1;
        const body = h("div.sm-lib-body");
        body.addEventListener("keydown", (ev) => arrows(body, ev));
        let close = () => {};

        const pick = (go) => {
            close();
            if (go.fix) ws.applyFix(go.fix);
            else if (go.tool) ws.pickTool(go.tool);
        };

        const paint = () => {
            body.innerHTML = "";
            const shown = all.filter((e) => matches(e, q) && (!group || e.tool.card.group === group || e.state === "notfor"));
            const usable = shown.filter((e) => e.state !== "notfor");
            const off = shown.filter((e) => e.state === "notfor");
            if (!shown.length) {
                body.append(h("p.sm-lib-empty", null, "No analysis matches “" + q + "”"));
                return;
            }
            const grid = (list) => h("div.sm-lib-grid", { role: "list" }, list.map((e) => card(ws, e, pick)));
            if (usable.length) body.append(grid(usable));
            if (off.length) body.append(h("div.sm-lib-section", null, "Not for this data"), grid(off));
        };

        const search = h("input", { type: "search", placeholder: "Search analyses", "aria-label": "Search analyses",
            "data-autofocus": "" });
        search.addEventListener("input", () => { q = search.value.trim().toLowerCase(); paint(); });
        search.addEventListener("keydown", (e) => {
            if (e.key === "Enter") {
                const first = body.querySelector(".sm-lib-cta.is-primary");
                if (first) first.click();
            } else if (e.key === "ArrowDown") {
                const first = body.querySelector(".sm-lib-cta");
                if (first) { e.preventDefault(); first.focus(); }
            }
        });

        const chips = grouped ? h("div.sm-lib-groups", { role: "group", "aria-label": "Groups" },
            [null].concat(groups).map((g) => h("button.sm-lib-chip", { type: "button", "aria-pressed": String(g === group),
                onclick: (e) => {
                    group = g;
                    e.currentTarget.parentNode.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget)));
                    paint();
                } }, g || "All"))) : null;

        close = ws.dialog((done) => [
            h("div.sm-dialog-head.sm-lib-head", null,
                h("div", null,
                    h("h1", null, "Advanced analysis"),
                    h("p", null, "Each one adds a step to this notebook.")),
                h("div.sm-lib-tools", null,
                    h("label.sm-search.sm-lib-search", null, icon("search"), search),
                    iconButton("x", "Close", () => done()))),
            chips,
            h("div.sm-dialog-body.sm-lib-scroll", null, body),
        ].filter(Boolean), { width: 860, onClose: () => { ws._libraryClose = null; } });
        // The dialog closes from its own Escape and scrim too: either way `onClose` forgets it.
        ws._libraryClose = close;
        paint();
        return close;
    }

    return { open, entries, GROUPS_FROM, __test: { card, need, action, matches } };
})();
