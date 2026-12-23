// SCIMAP notebook: the Tissue pieces question, a step of Prepare data's setup (scimapSetup.js stepPieces).
//
// One image can hold more than one piece of tissue: two biopsies on a slide, the cores of a TMA, a torn section.
// Prepare finds them with SCIMAP Pro's sp.detectSections (server: pieces.py), and this panel asks, per image that
// holds more than one, what they are: separate samples (each piece its own image), pieces of one sample (one
// image, spatial steps piece by piece) or not separate (no change). Asked here, once, before Check quality, so
// quality is checked on the final images (owner, 2026-12-11). The decision on top, then each image's pieces on a
// map. The answers are Auto-saved as they are chosen; Apply writes them into the data.
//
// ScimapPieces.panel(ctx, cell, P) -> node
window.ScimapPieces = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const API = window.ScimapApi;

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
    const WORDS = { separate: "Separate samples", same: "Pieces of one sample", one: "Not separate" };
    // Every image starts on Pieces of one sample (server: pieces.DEFAULT), preselected rather than asked.

    function plural(k, word, many) { return n(k) + " " + (k === 1 ? word : many || word + "s"); }

    //: One map per image and file version, kept across redraws (a redraw does not reload it).
    const maps = new Map();

    function mapOf(nbId, image, stamp) {
        const src = API.piecesUrl(nbId, image, 360, stamp);
        if (!maps.has(src)) {
            const img = h("img.sm-qr-pieces-map", { src, alt: "Cells of " + image + ", coloured by piece of tissue",
                loading: "lazy", decoding: "async" });
            // A map that failed (the server restarting, say) is not kept: one retry, then a line in its place, and
            // the next drawing of the panel asks again. A broken image has no width here, so it showed nothing.
            let tries = 0;
            img.addEventListener("error", () => {
                if (tries < 1) {
                    tries += 1;
                    setTimeout(() => { img.src = src + "&retry=" + tries; }, 1500);
                    return;
                }
                maps.delete(src);
                if (img.parentNode) img.replaceWith(h("span.sm-muted.sm-pieces-nomap", null, "The map could not be drawn."));
            });
            maps.set(src, img);
        }
        return maps.get(src);
    }

    /** The panel under the card's Tissue pieces row. `P` is the row's `pieces` (server: pieces.prepared). */
    function panel(ctx, cell, P) {
        const nbId = ctx.nb.id;
        // Before the first Prepare the maps are of the background look (`P.stamp`), else of the working file.
        const stamp = P.stamp || (ctx.work && ctx.work.mtime) || "";
        const multi = P.multi || [];
        const answers = Object.assign({}, P.answers || {});
        const all = P.images || [];
        const listed = all.filter((i) => multi.includes(i.image));
        const pieceCount = listed.reduce((s, i) => s + i.pieces.length, 0);
        const node = h("div.sm-dc-more.sm-pieces", { "data-pieces": "" });

        async function send(body, el) {
            if (el) el.disabled = true;
            try {
                const a = await API.pieces(nbId, body);
                if (a.view) ctx.adopt(a.view);
                if (a.pieces && ctx.setPieces) ctx.setPieces(a.pieces);
                if (body.apply) {
                    ctx.toast(a.changed ? "Tissue pieces applied. Steps that read the images run on them from here on."
                        : "Tissue pieces: nothing to change in the data.");
                }
                ctx.rerender(cell.id);
            } catch (err) {
                ctx.toast((err && err.message) || "The tissue pieces could not be saved.");
                if (el) el.disabled = false;
            }
        }
        const decide = (next) => send({ answers: next });

        const used = Array.from(new Set(multi.map((i) => answers[i]).filter(Boolean)));
        const all1 = multi.length && !(P.missing || []).length && used.length === 1 ? used[0] : null;
        const others = all.length - multi.length;
        const counts = {
            separate: plural(all.length, "image") + (all.length === 1 ? " becomes " : " become ") + plural(others + pieceCount, "sample"),
            same: plural(all.length, "image") + (all.length === 1 ? " stays " : " stay ") + plural(all.length, "sample"),
            one: "No change",
        };
        const lead = h("p.sm-qr-short", null, plural(multi.length, "image") + " of " + n(all.length)
            + (multi.length === 1 ? " holds" : " hold") + " more than one piece of tissue, found from where the cells sit "
            + "(gaps wider than about 25 cell spacings split them).");
        const cards = h("div.sm-qr-cyc-options", { role: "radiogroup", "aria-label": "What the pieces are" },
            CHOICES.map((c) => {
                const on = all1 === c.id;
                return h("button.sm-qr-cyc-opt" + (on ? ".is-on" : ""), { type: "button", role: "radio", "aria-checked": String(on),
                    onclick: () => {
                        const next = {};
                        multi.forEach((i) => { next[i] = c.id; });
                        decide(next);
                    } },
                h("span.sm-qr-cyc-opt-title", null, h("span", null, c.title),
                    on ? h("span.sm-pieces-on", null, icon("check", "xs")) : null),
                h("span.sm-qr-cyc-opt-counts", null, counts[c.id]),
                h("span.sm-qr-cyc-opt-said", null, c.said));
            }));
        const mixed = !all1 && used.length > 1
            ? h("p.sm-qr-note", null, "The images have different answers: each is set under its map below.") : null;
        const notes = (all1 ? [all1] : used).map((a) => h("p.sm-qr-note", null, NOTES[a]));
        const refused = P.refused ? h("p.sm-qr-warn", { role: "note" }, icon("warning", "xs"), h("span", null, P.refused)) : null;

        // Where the answers stand, and the one action.
        const missing = (P.missing || []).length;
        let line, action = null;
        if (missing) {
            line = missing === multi.length ? "Choose what the pieces are."
                : plural(missing, "image") + " still to answer, under " + (missing === 1 ? "its map" : "their maps") + " below.";
        } else if (P.early) {
            line = "Saved with the notebook. Prepare data writes these into the data it makes.";
        } else if (P.answers_pending) {
            line = "Not applied yet. Apply writes the pieces into the data.";
        } else if ((P.projects_missing || []).length) {
            line = "Apply gives each piece its own image in the viewer, so each is gated on its own.";
        } else {
            line = Object.keys(P.applied || {}).length ? "Applied: the data carries these answers." : "Nothing to apply: the images stay as they are.";
        }
        if (!P.early && (P.pending || missing)) {
            action = button("Apply", { kind: "primary", class: "sm-btn-sm", icon: "check", disabled: missing > 0 || !!P.refused || null,
                onclick: (e) => send({ answers, apply: true }, e.currentTarget) });
        }
        const saved = Object.keys(answers).length && P.pending ? h("span.sm-gate-auto", { "data-tooltip": "Your answers are kept as you choose them. Nothing changes in the data until Apply." },
            icon("check", "xs"), h("span", null, "Auto-saved")) : null;
        const foot = h("div.sm-qr-dc-foot", null, h("span.sm-muted", null, line), h("span.sm-spacer"), saved, action);

        // Each image's pieces.
        const colors = P.colors || [];
        const under = P.under || 200;
        const tiles = listed.map((img) => {
            const mine = answers[img.image];
            const scraps = (img.parts || []).filter((k) => k < under);
            const rows = img.pieces.map((p, k) => h("span.sm-qr-pieces-row", null,
                h("span.sm-qr-pieces-swatch", { style: { background: colors[k % Math.max(1, colors.length)] || "#2F6DB5" } }),
                h("span", null, (mine === "separate" ? p.name : "Piece " + (k + 1)) + " · " + plural(p.n, "cell"))));
            if (scraps.length) {
                rows.push(h("span.sm-qr-pieces-row", null, h("span.sm-qr-pieces-swatch.is-fragment"),
                    h("span", null, plural(scraps.length, "fragment") + " · " + plural(scraps.reduce((s, k) => s + k, 0), "cell")
                        + " · Check quality asks about them")));
            }
            const pick = h("select.sm-qr-select", { "aria-label": "What the pieces of " + img.image + " are",
                onchange: (e) => decide(Object.assign({}, answers, { [img.image]: e.currentTarget.value })) },
            mine ? null : h("option", { value: "", selected: true, disabled: true }, "Choose what they are…"),
            CHOICES.map((c) => h("option", { value: c.id, selected: mine === c.id ? true : null }, c.title)));
            const was = (P.applied || {})[img.image];
            return h("figure.sm-qr-pieces-img", null, h("div.sm-pieces-mapbox", null, mapOf(nbId, img.image, stamp)),
                h("figcaption", null, h("strong", { title: img.image }, img.image), pick,
                    was && was !== mine ? h("span.sm-muted", null, "In the data now: " + WORDS[was]) : null,
                    ...rows));
        });
        const perImage = h("div", null,
            h("div.sm-qr-pieces-key", null, h("h3.sm-qr-sec-title", null, "Pieces found, per image"),
                h("span.sm-muted", null, "Colour = piece · grey = fragment")),
            h("div.sm-qr-pieces-grid", null, tiles));
        node.append(...[lead, cards, mixed, ...notes, refused, foot, perImage].filter(Boolean));
        return node;
    }

    return { panel };
})();
