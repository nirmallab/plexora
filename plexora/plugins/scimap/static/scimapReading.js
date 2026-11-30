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

    /** The step's interpretation line, `{kind, text}`, with the way to its help. */
    function line(found, onRead) {
        if (!found || !found.text) return null;
        return h("p.sm-read-line", null, pill(found.kind || "hypothesis"), h("span", null, found.text),
            onRead ? h("button.sm-btn-link.sm-read-open", { type: "button", onclick: onRead },
                icon("book", "xs"), h("span", null, "How to read this")) : null);
    }

    return { panel, line, pill };
})();
