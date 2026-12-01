// How to read this (proposal C7): the reading help of the plot the sidebar
// shows, drawn in the sidebar beside the plot and never over it (PR-7,
// BEGINNER-R4-13), and the one interpretation line under a step's headline.
//
// The words are the server's (guides/reading/<family>.yaml, filled for the
// data's mode). What a plot shows is labelled Observed; a reading of it is
// labelled Hypothesis, so the two are never confused.
window.ScimapReading = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;

    function pill(kind) {
        return h("span.sm-read-pill.is-" + kind, null, kind === "observed" ? "Observed" : "Hypothesis");
    }

    function said(kind, text, extra) {
        if (!text) return null;
        return h("div.sm-read-said" + (extra ? "." + extra : ""), null, pill(kind), h("span", null, text));
    }

    function fact(label, text) {
        if (!text) return null;
        return h("div.sm-read-fact", null, h("span.sm-read-label", null, label), h("p", null, text));
    }

    /** The reading help of one view: `help` is the view's `how_to_read`. */
    function panel(help) {
        const note = help.note || null;
        const patterns = (help.patterns || []).map((p) => h("li.sm-read-pattern", null,
            said("observed", p.see),
            said("hypothesis", p.may_mean),
            p.or ? h("div.sm-read-or", null, h("span.sm-read-label", null, "Or"), h("span", null, p.or)) : null));
        return h("div.sm-read", null,
            help.question ? h("p.sm-read-q", null, help.question) : null,
            note ? h("div.sm-read-note", null, said("observed", note.observed), said("hypothesis", note.hypothesis)) : null,
            patterns.length ? h("span.sm-read-label", null, "If you see") : null,
            patterns.length ? h("ul.sm-read-patterns", null, patterns) : null,
            fact("Cannot conclude", help.cannot_conclude),
            fact("Common mistakes", help.mistakes),
            fact("Look next", help.next));
    }

    // WP19: "In your result", 3-5 sentences on the numbers behind the plot on
    // screen, each tagged Computed or Could mean. The measure's technical name
    // sits in the info tip. Hovering a sentence calls `hooks.focus(target)`, which
    // highlights the group, pair or image it names on the plot.
    function tag(kind) {
        return h("span.sm-read-pill.is-" + (kind === "computed" ? "observed" : "hypothesis"), null,
            kind === "computed" ? "Computed" : "Could mean");
    }

    function inResult(sentences, hooks, title) {
        const list = (sentences || []).filter((s) => s && s.text);
        if (!list.length) return null;
        const on = hooks || {};
        return h("div.sm-read-inres", null,
            h("span.sm-read-label", null, title || "In your result"),
            h("ul.sm-read-inres-list", null, list.map((s) => {
                const item = h("li.sm-read-inres-item" + (s.target ? ".has-target" : ""), null,
                    tag(s.kind),
                    h("span.sm-read-inres-text", null, s.text,
                        s.tip ? h("span.sm-read-tip", { tabindex: "0", role: "img", "data-tooltip": s.tip,
                            "aria-label": s.tip }, icon("info", "xs")) : null));
                if (s.target && on.focus) {
                    item.addEventListener("mouseenter", () => { item.classList.add("is-on"); on.focus(s.target); });
                    item.addEventListener("mouseleave", () => { item.classList.remove("is-on"); if (on.clear) on.clear(); });
                }
                return item;
            })));
    }

    /** The step's interpretation line, `{kind, text}`, with the way to its help. */
    function line(found, onRead) {
        if (!found || !found.text) return null;
        return h("p.sm-read-line", null, pill(found.kind || "hypothesis"), h("span", null, found.text),
            onRead ? h("button.sm-btn-link.sm-read-open", { type: "button", onclick: onRead },
                icon("book", "xs"), h("span", null, "How to read this")) : null);
    }

    return { panel, line, pill, inResult, tag };
})();
