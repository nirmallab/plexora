// SCIMAP notebook: the QC review's model. Pure: no DOM, no requests.
//
// The same rules as the server's ledger (server/qcledger.py `impact`), on the same rows: every cell is one row
// count of (image, mask of the findings that flag it, last cycle kept). A cell flagged by two findings is one cell:
// excluding both removes it once, and keeping one does not bring it back while the other is excluded. The page
// recounts every draft from these rows with no round trip; Apply checks SCIMAP Pro's count against the server's.
//
// ScimapQcModel.impact(ledger, decisions, suggested) -> { n, excluded, kept, share, any, multi, images, images_gone,
//                                                         markers, findings, through, out, lost, sets }
window.ScimapQcModel = (function () {
    "use strict";

    const CYCLES = "cycles";
    const MAX_SETS = 12;

    function choice(decisions, finding) {
        const made = (decisions || {})[finding.id] || {};
        return made.choice === "exclude" || made.choice === "keep" ? made.choice : null;
    }

    function effectiveChoice(decisions, finding, suggested) {
        return choice(decisions, finding) || (suggested ? finding.suggest || "keep" : "keep");
    }

    function throughOf(ledger, decisions) {
        const cycles = ledger.cycles;
        if (!cycles) return null;
        const made = (decisions || {})[CYCLES] || {};
        const t = Number(made.through);
        return made.through !== undefined && made.through !== null && Number.isFinite(t) ? t
            : Number(cycles.start_through || cycles.suggest_through || 0);
    }

    /** The images left out whole for cell loss (qcledger.out_of): the ones chosen, else none; SCIMAP Pro's
     *  suggested images only when the suggestions are taken for an undecided cycles finding. */
    function outOf(ledger, decisions, suggested) {
        const cycles = ledger.cycles;
        if (!cycles) return [];
        const made = (decisions || {})[CYCLES] || {};
        if (Array.isArray(made.out)) return made.out.map(String);
        if (suggested && choice(decisions, { id: CYCLES }) === null) return (cycles.suggest_out || []).map(String);
        return [];
    }

    /** Whether the cycles decision removes the cells lost before the cycle kept through (qcledger.lost_of): on
     *  unless set off. The images left out and the markers dropped do not depend on it. */
    function lostOf(decisions) {
        return ((decisions || {})[CYCLES] || {}).lost !== false;
    }

    function droppedMarkers(ledger, decisions, suggested) {
        const cycles = ledger.cycles;
        const finding = (ledger.findings || []).find((f) => f.id === CYCLES);
        if (!cycles || !finding || effectiveChoice(decisions, finding, suggested) !== "exclude") return [];
        const through = throughOf(ledger, decisions);
        const out = [];
        (cycles.cycles || []).forEach((c) => {
            if (c.index > through && Array.isArray(c.markers)) c.markers.forEach((m) => { if (!out.includes(m)) out.push(m); });
        });
        return out;
    }

    /** Bit `b` of a mask that may exceed 32 bits (masks travel as exact numbers up to 2^52). */
    function has(mask, bit) {
        return Math.floor(mask / Math.pow(2, bit)) % 2 === 1;
    }

    function impact(ledger, decisions, suggested) {
        const images = ledger.images || [];
        const findings = ledger.findings || [];
        const through = throughOf(ledger, decisions);
        const outImages = new Set(outOf(ledger, decisions, suggested));
        const cycleFinding = findings.find((f) => f.id === CYCLES) || null;
        const cyclesOn = !!cycleFinding && effectiveChoice(decisions, cycleFinding, suggested) === "exclude";
        const lostOn = lostOf(decisions);
        const excepted = {};
        findings.forEach((f) => { excepted[f.id] = new Set((((decisions || {})[f.id] || {}).except || []).map(String)); });
        const bits = findings.filter((f) => f.bit !== null && f.bit !== undefined);
        const on = bits.filter((f) => effectiveChoice(decisions, f, suggested) === "exclude");
        const total = { n: 0, excluded: 0 };
        const perImage = {};
        images.forEach((name) => { perImage[name] = { n: 0, excluded: 0 }; });
        const stats = {};
        findings.forEach((f) => { stats[f.id] = { flagged: 0, only: 0, added: 0, already: 0, images: {} }; });
        const sets = new Map();
        let any = 0, multi = 0;
        (ledger.rows || []).forEach(([img, mask, last, n]) => {
            const name = images[img];
            const cycleFlag = !!cycleFinding && ((through !== null && last < through) || outImages.has(name));
            const lost = cyclesOn && ((lostOn && through !== null && last < through) || outImages.has(name));
            const flagsHere = bits.filter((f) => has(mask, f.bit));
            const count = flagsHere.length + (cycleFlag ? 1 : 0);
            if (count) any += n;
            if (count >= 2) multi += n;
            const hit = on.filter((f) => has(mask, f.bit) && !excepted[f.id].has(name)).map((f) => f.id);
            if (lost) hit.push(CYCLES);
            total.n += n;
            perImage[name].n += n;
            if (hit.length) {
                total.excluded += n;
                perImage[name].excluded += n;
                const key = hit.join("\u0001");
                sets.set(key, (sets.get(key) || 0) + n);
            }
            const flaggers = cycleFlag ? flagsHere.concat([cycleFinding]) : flagsHere;
            flaggers.forEach((f) => {
                const s = stats[f.id];
                s.flagged += n;
                s.images[name] = (s.images[name] || 0) + n;
                if (count === 1) s.only += n;
                if (excepted[f.id].has(name)) return;
                if (hit.some((id) => id !== f.id)) s.already += n;
                else s.added += n;
            });
        });
        images.forEach((name) => { perImage[name].kept = perImage[name].n - perImage[name].excluded; });
        const markers = ledger.markers || [];
        const dropped = droppedMarkers(ledger, decisions, suggested);
        const ranked = Array.from(sets.entries()).sort((a, b) => (b[1] - a[1]) || (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
            .slice(0, MAX_SETS).map(([k, v]) => ({ ids: k.split("\u0001"), n: v }));
        const order = ledger.image_order || images;
        return {
            n: total.n, excluded: total.excluded, kept: total.n - total.excluded,
            share: total.n ? total.excluded / total.n : 0, any, multi,
            images: order.map((name) => Object.assign({ image: name }, perImage[name])),
            images_gone: images.filter((name) => perImage[name].n && !perImage[name].kept).length,
            markers: { of: markers.length, kept: markers.length - dropped.filter((m) => markers.includes(m)).length, dropped },
            findings: stats, through: cyclesOn ? through : null, out: cyclesOn ? Array.from(outImages).sort() : [],
            lost: cyclesOn && lostOn, sets: ranked,
        };
    }

    /** The findings that flag no cell in this run (qcledger.empty): nothing to decide, never asked. */
    function empty(ledger) {
        const counts = {};
        const bits = (ledger.findings || []).filter((f) => f.bit !== null && f.bit !== undefined);
        bits.forEach((f) => { counts[f.id] = 0; });
        (ledger.rows || []).forEach(([, mask, , n]) => { bits.forEach((f) => { if (has(mask, f.bit)) counts[f.id] += n; }); });
        return new Set(Object.keys(counts).filter((id) => !counts[id]));
    }

    function undecided(ledger, decisions) {
        const none = empty(ledger);
        return (ledger.findings || []).filter((f) => choice(decisions, f) === null && !none.has(f.id)).map((f) => f.id);
    }

    /** The decisions with the suggestion filled in for every finding not decided (recorded as such). */
    function withSuggestions(ledger, decisions) {
        const out = JSON.parse(JSON.stringify(decisions || {}));
        const none = empty(ledger);
        (ledger.findings || []).forEach((f) => {
            if (choice(out, f) || none.has(f.id)) return;
            out[f.id] = Object.assign({}, out[f.id] || {}, { choice: f.suggest || "keep", by: "suggestion" });
            if (f.id === CYCLES && ledger.cycles) {
                if (out[f.id].through === undefined) out[f.id].through = ledger.cycles.suggest_through;
                if (!Array.isArray(out[f.id].out)) out[f.id].out = (ledger.cycles.suggest_out || []).map(String);
                if (typeof out[f.id].lost !== "boolean") out[f.id].lost = true;
            }
        });
        return out;
    }

    return { CYCLES, impact, choice, effectiveChoice, empty, undecided, withSuggestions, throughOf, outOf, lostOf, droppedMarkers };
})();
