// WP18a: the acceptance checks only a browser can see (PR-7.1-7.5), and the walk screenshots per modality.
// Usage (Node 22): node acceptance_cdp.mjs <cdp.mjs path> <port> <ids.json>
//   ids.json: {synth: {nb, cluster, markers, interaction, fails}, guided: {nb}, cohort: {nb, cluster, compare,
//              interaction}, xenium: {nb, cluster}}
// Prints one JSON line per check ({id, how, pass, detail, shot}) and writes screenshots named after the mock-ups.
import { readFileSync } from "node:fs";

const [cdpPath, port, idsPath] = process.argv.slice(2);
const { launch } = await import(cdpPath);
const ids = JSON.parse(readFileSync(idsPath, "utf8"));
const base = `http://127.0.0.1:${port}/plugins/scimap/notebook/`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const results = [];
const say = (id, how, pass, detail, shot) => {
    const row = { id, how, pass, detail, shot };
    results.push(row);
    console.log(JSON.stringify(row));
};
const at = (id) => `document.querySelector('[data-cell="${id}"]')`;

async function open(b, nb) {
    await b.go(base + nb);
    await b.waitFor(`document.querySelectorAll('[data-cell]').length > 0`, 30000).catch(() => {});
    await sleep(4000);
}

async function scrollTo(b, cell) {
    await b.eval(`(() => { const n = ${at(cell)}; if (n) n.scrollIntoView({block: 'start'}); })()`);
    await sleep(2500);
}

for (const width of [1440, 1100]) {
    const b = await launch({ name: "wp18a", port: 9481 + (width === 1100 ? 1 : 0), width, height: 1000 });
    const w = String(width);

    // -- synth: one image, custom ----------------------------------------------------------------------------------
    const s = ids.synth;
    await open(b, s.nb);
    if (width === 1440) {
        // PR-7.3: a notebook with results never opens with a blocking modal.
        const modal = await b.eval(`!!document.querySelector('.sm-scrim')`);
        say("PR-7.3", "open a notebook with six finished steps; look for a scrim", !modal,
            modal ? "a dialog opened over the results" : "no dialog", `M1-steps-${w}`);
    }
    await b.shot(`M1-steps-${w}`);

    // PR-7.1 / M14: a refusal stays on its step, not in a toast.
    await scrollTo(b, s.fails);
    await sleep(6000); // longer than any toast
    const onStep = await b.eval(`(() => (${at(s.fails)}?.innerText || '').includes('No two cells are within'))()`);
    const toast = await b.eval(`[...document.querySelectorAll('.sm-toast')].some((t) => t.innerText.includes('No two cells'))`);
    if (width === 1440) say("PR-7.1", "a step refused for its radius; read the step after 6 s and every toast",
        onStep && !toast, `on the step: ${onStep}; in a toast: ${toast}`, `M14-error-on-step-${w}`);
    await b.shot(`M14-error-on-step-${w}`);

    // M12: the headline leads with the effect; M9: the tissue map beside its legend (PR-7.2).
    await scrollTo(b, s.cluster);
    await b.shot(`M12-headline-cluster-${w}`);
    await scrollTo(b, s.interaction);
    await b.shot(`M11-interaction-${w}`);
    const legend = await b.eval(`(() => {
        const maps = [...document.querySelectorAll('.sm-emb-legend')].filter((l) => l.offsetParent);
        const out = [];
        for (const l of maps) {
            const fig = l.closest('.sm-figure, .sm-panel, .sm-emb, [data-view]') || l.parentElement;
            const canvas = fig && fig.querySelector('canvas');
            if (!canvas) continue;
            const a = l.getBoundingClientRect(), c = canvas.getBoundingClientRect();
            const ix = Math.max(0, Math.min(a.right, c.right) - Math.max(a.left, c.left));
            const iy = Math.max(0, Math.min(a.bottom, c.bottom) - Math.max(a.top, c.top));
            out.push(Math.round(ix * iy));
        }
        return out;
    })()`);
    if (width === 1440) say("PR-7.2", "every visible tissue-map legend against its canvas: overlap area in px²",
        legend.every((v) => v === 0), legend.length ? `overlaps ${JSON.stringify(legend)}` : "no tissue map on screen",
        `M9-tissue-${w}`);

    if (width === 1440) {
        // PR-7.4: closing a dialog returns focus to what opened it.
        const back = await b.eval(`(async () => {
            const opener = document.querySelector('[data-cell] button');
            opener.focus();
            const ws = window.__scimap;
            ws.dialog((close) => [document.createElement('h1'), Object.assign(document.createElement('button'), {textContent: 'OK'})]);
            await new Promise((r) => setTimeout(r, 900));
            const inside = document.activeElement && !!document.activeElement.closest('.sm-dialog');
            (document.activeElement || document).dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
            await new Promise((r) => setTimeout(r, 400));
            return {inside, back: document.activeElement === opener, open: !!document.querySelector('.sm-dialog')};
        })()`);
        say("PR-7.4", "focus a step button, open a dialog, press Escape", back.inside && back.back && !back.open,
            JSON.stringify(back), null);

        // PR-7.5: folding a step moves only what is below it, by its own change in height.
        const measure = `(() => { const cells = [...document.querySelectorAll('[data-cell]')];
            const i = cells.findIndex((c) => c.dataset.cell === '${s.markers}');
            // Offsets in the notebook's own column: its scroller may anchor and move the view, not the content.
            const r = (n) => n ? {top: n.offsetTop, height: Math.round(n.getBoundingClientRect().height)} : null;
            return {above: r(cells[i - 1])?.top, self: r(cells[i])?.height, below: r(cells[i + 1])?.top}; })()`;
        // Page coordinates: the browser's scroll anchoring may move the view, not the content.
        await scrollTo(b, s.markers);
        const before = await b.eval(measure);
        await b.eval(`${at(s.markers)}.querySelector('[aria-label="Collapse step"], [title="Collapse step"], [data-tooltip="Collapse step"]')?.click()`);
        await sleep(1500);
        const folded = await b.eval(measure);
        await b.eval(`${at(s.markers)}.querySelector('[aria-label="Expand step"], [title="Expand step"], [data-tooltip="Expand step"]')?.click()`);
        await sleep(2500);
        const again = await b.eval(measure);
        const delta = before.self - folded.self;
        const ok = folded.above === before.above && Math.abs((before.below - folded.below) - delta) <= 1
            && again.above === before.above && Math.abs(again.below - before.below) <= 1 && delta > 0;
        say("PR-7.5", "fold and unfold Find markers; the step above stays, the one below moves by the fold",
            ok, JSON.stringify({ before, folded, again }), null);
    }

    // -- guided synth: the Cell types routes with the viewer's count (M4) ------------------------------------------
    await open(b, ids.guided.nb);
    // The route cards of the Cell types stage, as the Next block draws them (ScimapWorkflow.routeCards).
    await b.eval(`(() => { const ws = window.__scimap; const st = (ws.view.workflow.stages || []).find((x) => x.choose);
        const host = document.querySelector('[data-cell]').parentElement;
        const box = document.createElement('div'); box.id = 'wp18a-routes'; box.style.margin = '12px 0';
        box.append(window.ScimapWorkflow.routeCards(ws, st, () => {})); host.prepend(box); })()`);
    await sleep(800);
    const progress = await b.eval(`[...document.querySelectorAll('.sm-wf-route-progress')].map((n) => n.innerText)`);
    await b.shot(`M4-routes-${w}`);
    if (width === 1440) say("WP18a-3", "the viewer route card of a guided notebook", progress.some((t) => /\d+ of \d+ markers gated/.test(t)),
        JSON.stringify(progress), `M4-routes-${w}`);

    // -- cohort: three images, custom -----------------------------------------------------------------------------
    const c = ids.cohort;
    await open(b, c.nb);
    await b.shot(`M8-data-card-${w}`);
    await scrollTo(b, c.compare);
    const strip = await b.eval(`(${at(c.compare)}?.innerText || '').slice(0, 300)`);
    await b.shot(`M3-compare-confirm-${w}`);
    if (width === 1440) say("walk-cohort-compare", "the Compare step's confirm strip on the Tonsil cohort",
        /Confirm/.test(strip), strip.replace(/\s+/g, " "), `M3-compare-confirm-${w}`);
    await scrollTo(b, c.interaction);
    await b.eval(`(() => { const n = ${at(c.interaction)}; const t = n && [...n.querySelectorAll('button')].find((x) => /Settings|Edit/.test(x.innerText || x.title || '')); if (t) t.click(); })()`);
    await sleep(1500);
    const radius = await b.eval(`(${at(c.interaction)}?.innerText || '').match(/Cells are [^.]*\\./)?.[0] || ''`);
    await b.shot(`M7-interaction-form-${w}`);
    if (width === 1440) say("PR-6.4-live", "the new interaction step's Radius field on the Tonsil cohort", !!radius,
        radius || "no spacing line", `M7-interaction-form-${w}`);
    await scrollTo(b, c.cluster);
    await b.shot(`M12-cohort-cluster-${w}`);

    // -- Xenium: µm, custom ---------------------------------------------------------------------------------------
    const x = ids.xenium;
    // The scale bar is drawn on the scatter's canvas: record what fillText writes.
    await b.send("Page.addScriptToEvaluateOnNewDocument", { source: `window.__drawn = [];
        const fill = CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText = function (t, ...rest) { window.__drawn.push(String(t)); return fill.call(this, t, ...rest); };` });
    await open(b, x.nb);
    await scrollTo(b, x.cluster);
    await sleep(4000);
    const scale = await b.eval(`[...new Set((window.__drawn || []).filter((t) => /[\\u00b5\\u03bc]m$/.test(t)))].slice(0, 3)`);
    await b.shot(`M9-xenium-${w}`);
    if (width === 1440) say("walk-xenium-scale", "the Xenium clustering step: a µm label on screen", scale.length > 0,
        JSON.stringify(scale), `M9-xenium-${w}`);

    if (b.logs.length) say(`console-${w}`, "console errors over the walk", false, JSON.stringify(b.logs.slice(0, 5)), null);
    const overflow = await b.eval(`document.documentElement.scrollWidth > window.innerWidth + 1`);
    say(`overflow-${w}`, "no horizontal page scroll at this width", !overflow, String(overflow), null);
    await b.close();
}
console.log("SUMMARY " + JSON.stringify(results.map((r) => [r.id, r.pass])));
process.exit(0);
