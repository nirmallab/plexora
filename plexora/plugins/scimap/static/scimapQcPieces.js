// SCIMAP notebook: the QC review's Tissue pieces page (ScimapQc).
//
// One image can hold more than one piece of tissue: two biopsies on a slide, the cores of a TMA, a torn section.
// Check quality finds them with SCIMAP Pro's sp.detectSections (server: pieces.py), and this page asks, per image
// that holds more than one, what they are: separate samples (each piece its own image from QC on), pieces of one
// sample (one image, spatial steps piece by piece) or not separate (no change). The decision on top, then the
// fragments, then each image's pieces on a map. The answers are a draft like every decision of the review
// (Auto-saved); Apply writes them into the data and runs Check quality again on them.
//
// ScimapQcPieces.render(api) -> { node, update() }
window.ScimapQcPieces = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const M = () => window.ScimapQcModel;
    const FRAGMENTS = "fragments";
    //: Images shown that hold one piece and only fragments; the rest are counted.
    const MORE = 24;

    const CHOICES = [
        { id: "separate", title: "Separate samples",
            said: "Cores or sections from different specimens. Each piece becomes its own image, with its own sample details." },
        { id: "same", title: "Pieces of one sample",
            said: "Fragments or serial sections of one specimen. Kept as one image; spatial steps work piece by piece." },
        { id: "one", title: "Not separate",
            said: "The gaps are folds or empty stroma. Everything stays as it is." },
    ];
    const NOTES = {
        separate: "Comparisons count each piece as a sample. Only right when the pieces come from different patients or "
            + "specimens: pieces of one specimen counted as separate samples inflate the number of samples.",
        same: "Statistics still count each image once. Edges, crowding and neighborhoods are measured per piece, so the gap "
            + "between pieces is not read as tissue edge or empty space.",
        one: "Nothing changes. Cells along the gaps may still be called tissue edge.",
    };
    const ANSWER_WORDS = { separate: "Separate samples", same: "Pieces of one sample", one: "Not separate" };

    function plural(k, word, many) { return n(k) + " " + (k === 1 ? word : many || word + "s"); }

    function render(api) {
        const S = api.S;
        const node = h("article.sm-qr-finding", { "data-finding": "pieces" });
        const maps = new Map();

        /** One image's map, kept while its picture is the same (a redraw does not reload it). */
        function mapOf(image, under, drop) {
            const src = api.piecesUrl(image, under, drop, 360);
            const key = image + "\u0001" + src;
            if (!maps.has(key)) {
                maps.set(key, h("img.sm-qr-pieces-map", { src, alt: "Cells of " + image + ", coloured by piece of tissue",
                    loading: "lazy", decoding: "async" }));
            }
            return maps.get(key);
        }

        function build() {
            const P = api.pieces() || { images: [], multi: [], colors: [] };
            const ps = api.piecesState();
            const ledger = S.ledger;
            const info = ledger.pieces || { images: [] };
            const all = info.images || [];
            const multi = ps.multi;
            const answers = ps.answers;
            const under = P.under || 200;
            const frag = api.finding(FRAGMENTS);
            const fragChoice = frag ? M().choice(S.decisions, frag) : null;
            const drop = frag ? M().effectiveChoice(S.decisions, frag, true) === "exclude" : false;
            const fragStats = (frag && S.imp.findings[FRAGMENTS]) || { flagged: 0, images: {} };
            const small = (img) => (img.parts || []).filter((k) => k < under);
            const pieceCount = all.filter((i) => multi.includes(i.image)).reduce((s, i) => s + i.pieces.length, 0);

            // -- head
            const lead = multi.length
                ? plural(multi.length, "image") + " of " + n(all.length) + (multi.length === 1 ? " holds" : " hold")
                    + " more than one piece of tissue, found from where the cells sit (gaps wider than about 25 cell spacings "
                    + "split them). Say what the pieces are: it decides what counts as a sample from here on."
                : "Every image is one piece of tissue. Scraps apart from it are fragments: decide whether to remove them.";
            const head = h("header.sm-qr-fhead", null, h("div.sm-qr-fhead-row", null, h("h2.sm-qr-ftitle", null, "Tissue pieces")),
                h("p.sm-qr-short", null, lead));

            // -- the decision
            const used = Array.from(new Set(multi.map((i) => answers[i]).filter(Boolean)));
            const all1 = multi.length && !ps.missing.length && used.length === 1 ? used[0] : null;
            const counts = {
                separate: plural(all.length, "image") + " become " + plural(all.length - multi.length + pieceCount, "sample"),
                same: plural(all.length, "image") + " stay " + plural(all.length, "sample"),
                one: "No change",
            };
            const cards = multi.length ? h("div.sm-qr-cyc-options", { role: "radiogroup", "aria-label": "What the pieces are" },
                CHOICES.map((c) => {
                    const on = all1 === c.id;
                    return h("button.sm-qr-cyc-opt" + (on ? ".is-on" : ""), { type: "button", role: "radio", "aria-checked": String(on),
                        onclick: () => {
                            const next = {};
                            multi.forEach((i) => { next[i] = c.id; });
                            api.decide("pieces", { answers: next });
                        } },
                    h("span.sm-qr-cyc-opt-title", null, h("span", null, c.title)),
                    h("span.sm-qr-cyc-opt-counts", null, counts[c.id]),
                    h("span.sm-qr-cyc-opt-said", null, c.said));
                })) : null;
            const mixed = multi.length && !all1 && used.length > 1
                ? h("p.sm-qr-note", null, "The images have different answers: each is set under its map below.") : null;

            // The fragments: a finding of the review, decided here.
            let fragLine = null;
            if (frag) {
                const pieces = all.reduce((s, i) => s + small(i).length, 0);
                const box = h("input", { type: "checkbox", checked: fragChoice === "exclude" ? true : null,
                    "aria-label": "Remove fragments under " + under + " cells",
                    onchange: (e) => api.decide(FRAGMENTS, { choice: e.currentTarget.checked ? "exclude" : "keep" }) });
                // Not decided yet: neither on nor off, and the suggestion says what it would be.
                box.indeterminate = !fragChoice;
                const size = h("input.sm-qr-pieces-n", { type: "number", min: (P.under_limits || [1])[0], max: (P.under_limits || [1, 1000000])[1],
                    step: 1, value: under, "aria-label": "Fragment size, in cells",
                    onchange: (e) => {
                        const v = parseInt(e.currentTarget.value, 10);
                        if (Number.isFinite(v) && v !== under) api.setUnder(v);
                    } });
                fragLine = h("label.sm-qr-pieces-frag", null, box,
                    h("span", null, "Remove fragments under "), size, h("span", null, " cells"),
                    h("span.sm-muted", null, pieces ? " (" + plural(pieces, "fragment") + ", " + plural(fragStats.flagged, "cell") + ")"
                        : " (none here)"));
            }
            const suggest = frag && !fragChoice && fragStats.flagged ? h("p.sm-qr-suggest", null, icon("info", "xs"),
                h("span", null, h("strong", null, "Suggested: remove them. "), frag.suggest_why || "")) : null;
            const notes = (all1 ? [all1] : used).map((a) => h("p.sm-qr-note", null, NOTES[a]));
            const refused = ps.refused ? h("p.sm-qr-warn", { role: "note" }, icon("warning", "xs"), h("span", null, ps.refused)) : null;

            let kicker, state, line, action;
            if (!multi.length) {
                kicker = fragChoice ? "Decided" : "Your decision";
                state = fragChoice ? "kept" : "open";
                line = null;
            } else if (ps.missing.length) {
                kicker = "Your decision";
                state = "open";
                line = ps.missing.length === multi.length ? null
                    : plural(ps.missing.length, "image") + " still to answer, under " + (ps.missing.length === 1 ? "its map" : "their maps") + " below.";
            } else if (ps.pending) {
                kicker = "Not applied yet";
                state = "open";
                line = "Apply writes the pieces into the data and runs Check quality again on them.";
            } else {
                kicker = Object.keys(P.applied || {}).length ? "Applied" : "Decided";
                state = "kept";
                line = Object.keys(P.applied || {}).length ? "The data carries these answers." : "Nothing to apply: the images stay as they are.";
            }
            if (multi.length && (ps.pending || ps.missing.length)) {
                action = button("Apply", { kind: "primary", icon: "check", disabled: ps.missing.length > 0 || !!ps.refused || null,
                    onclick: (e) => { e.currentTarget.disabled = true; api.applyPieces(); } });
            } else {
                const first = (ledger.findings || []).find((f) => f.group !== "pieces");
                const next = first ? first.id : "summary";
                action = h("button.sm-qr-dc-next", { type: "button", onclick: () => api.go(next) },
                    h("span", null, "Next: " + (first ? first.title : "Summary")), icon("chevR", "xs"));
            }
            const card = h("section.sm-qr-sec.sm-qr-dc", { "data-sec": "decide", "data-state": state },
                h("div.sm-qr-dc-main", null, h("div.sm-qr-dc-text", null, h("span.sm-qr-dc-kicker", null, kicker),
                    h("strong.sm-qr-dc-q", null, multi.length ? "What are the pieces in each image?" : "Remove the fragments?"))),
                cards, mixed,
                h("div.sm-qr-dc-details", null, fragLine, suggest, ...notes, refused,
                    h("div.sm-qr-dc-foot", null, line ? h("span.sm-muted", null, line) : null, h("span.sm-spacer"), action)));

            // -- each image's pieces
            const listed = all.filter((i) => multi.includes(i.image));
            const onlyFragments = all.filter((i) => !multi.includes(i.image) && small(i).length);
            const shown = listed.concat(onlyFragments.slice(0, MORE));
            const colors = P.colors || [];
            const tiles = shown.map((img) => {
                const mine = answers[img.image];
                const scraps = small(img);
                const rows = img.pieces.map((p, k) => h("span.sm-qr-pieces-row", null,
                    h("span.sm-qr-pieces-swatch", { style: { background: colors[k % Math.max(1, colors.length)] || "#2F6DB5" } }),
                    h("span", null, (mine === "separate" ? p.name : "Piece " + (k + 1)) + " · " + plural(p.n, "cell"))));
                if (scraps.length) {
                    const cells = scraps.reduce((s, k) => s + k, 0);
                    rows.push(h("span.sm-qr-pieces-row", null, h("span.sm-qr-pieces-swatch.is-fragment"),
                        h("span", null, plural(scraps.length, "fragment") + " · " + plural(cells, "cell") + " · "
                            + (fragChoice === "exclude" ? "removed" : fragChoice === "keep" ? "kept" : "not decided"))));
                }
                const pick = multi.includes(img.image) ? h("select.sm-qr-select", { "aria-label": "What the pieces of " + img.image + " are",
                    onchange: (e) => api.decide("pieces", { answers: Object.assign({}, answers, { [img.image]: e.currentTarget.value }) }) },
                mine ? null : h("option", { value: "", selected: true, disabled: true }, "Choose what they are…"),
                CHOICES.map((c) => h("option", { value: c.id, selected: mine === c.id ? true : null }, c.title))) : null;
                const was = (P.applied || {})[img.image];
                return h("figure.sm-qr-pieces-img", null, mapOf(img.image, under, drop),
                    h("figcaption", null, h("strong", { title: img.image }, img.image), pick,
                        was && was !== mine ? h("span.sm-muted", null, "In the data now: " + ANSWER_WORDS[was]) : null,
                        ...rows));
            });
            const rest = onlyFragments.length - Math.min(onlyFragments.length, MORE);
            const perImage = shown.length ? h("section.sm-qr-sec", null,
                h("div.sm-qr-pieces-key", null, h("h3.sm-qr-sec-title", null, "Pieces found, per image"),
                    h("span.sm-muted", null, "Colour = piece · grey = fragment")),
                h("div.sm-qr-pieces-grid", null, tiles),
                rest > 0 ? h("p.sm-qr-note", null, plural(rest, "other image") + " with fragments only.") : null) : null;
            return [head, card, perImage].filter(Boolean);
        }

        const update = () => {
            const top = node.parentElement ? node.parentElement.scrollTop : 0;
            node.textContent = "";
            node.append(...build());
            if (node.parentElement) node.parentElement.scrollTop = top;
        };
        update();
        return { node, update };
    }

    return { render };
})();
