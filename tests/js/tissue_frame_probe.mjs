/**
 * Runs the real services/tissueFrame.js: the tissue's box on synthetic
 * overviews, and the first view framed on it through a stand-in viewer.
 *
 *     node tests/js/tissue_frame_probe.mjs [--source <path>]
 *
 * What it holds:
 *   - a strip with a section at each end gets a box that holds both, and a
 *     core in one corner a box around that core alone;
 *   - dust far from the tissue does not stretch the box;
 *   - a channel's tissue counts when another channel is dark there;
 *   - no box from an empty or uniform overview, or from tissue everywhere;
 *   - the first view: home is set to the box in viewport coordinates, and
 *     the view glides there only when nothing has moved it meanwhile;
 *   - nothing is read for a brightfield project.
 *
 * Reports {checked, failures} as JSON on stderr.
 */
import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import path from "node:path";

const args = process.argv.slice(2);
const sourceIndex = args.indexOf("--source");
const SOURCE = sourceIndex >= 0
    ? args[sourceIndex + 1]
    : path.resolve("plexora/client/src/js/services/tissueFrame.js");

const failures = [];
let checked = 0;

function check(name, condition, detail) {
    checked += 1;
    if (!condition) failures.push(detail === undefined ? { name } : { name, detail });
}

const context = createContext({
    console: { ...console, warn() {} },
    Math, Number, Object, Promise, JSON, Set, Map, Array, Error, String, Boolean,
    Uint8Array, Int32Array, Float64Array,
    setTimeout: (fn) => fn(),
});
context.window = context;
context.globalThis = context;
runInContext(readFileSync(SOURCE, "utf-8"), context, { filename: SOURCE });
const TF = context.PlexoraTissueFrame;
check("the service is exposed on window", !!TF && typeof TF.box === "function");

// -- synthetic overviews --------------------------------------------------

/** A W x H plane of glass (a little noise around `glass`). */
function plane(W, H, glass = 6) {
    const data = new Uint8Array(W * H);
    let seed = 7;
    for (let i = 0; i < data.length; i += 1) {
        seed = (seed * 1103515245 + 12345) % 2147483648;
        data[i] = glass + (seed % 5);
    }
    return { data, width: W, height: H };
}

/** Paint a rectangle of tissue [x0, x1) x [y0, y1) at `value`. */
function paint(p, x0, y0, x1, y1, value = 120) {
    for (let y = y0; y < y1; y += 1) {
        for (let x = x0; x < x1; x += 1) p.data[y * p.width + x] = value;
    }
    return p;
}

const within = (box, x, y) => box && x >= box.x && x <= box.x + box.width && y >= box.y && y <= box.y + box.height;

// -- box ------------------------------------------------------------------

{
    // A 400 x 80 strip, a section toward each end, glass beyond them.
    const strip = paint(paint(plane(400, 80), 60, 25, 110, 55), 290, 30, 340, 50);
    const box = TF.box([strip]);
    check("a strip with tissue at both ends has a box", !!box, { box });
    check("the box holds the left section", within(box, 60 / 400, 25 / 80) && within(box, 110 / 400, 55 / 80), { box });
    check("the box holds the right section", within(box, 290 / 400, 30 / 80) && within(box, 340 / 400, 50 / 80), { box });
    check("the glass beyond them is trimmed",
        box && box.x > 30 / 400 && box.x + box.width < 370 / 400 && box.y > 0 && box.y + box.height < 1, { box });
}

{
    // A core in the top-left of a 300 x 300 slide.
    const slide = paint(plane(300, 300), 20, 30, 80, 90);
    const box = TF.box([slide]);
    check("a corner core is framed", within(box, 20 / 300, 30 / 300) && within(box, 80 / 300, 90 / 300), { box });
    check("tight to it", box && box.width < 0.3 && box.height < 0.3, { box });
}

{
    // The same core, and a 2 x 2 speck of dust in the far corner.
    const slide = paint(paint(plane(300, 300), 20, 30, 80, 90), 290, 290, 292, 292, 250);
    const box = TF.box([slide]);
    check("dust does not stretch the box", box && box.x + box.width < 0.5 && box.y + box.height < 0.5, { box });
}

{
    // Two channels: one section in each, dark in the other.
    const a = paint(plane(400, 80), 10, 15, 60, 65);
    const b = paint(plane(400, 80), 340, 20, 390, 60);
    const box = TF.box([a, b]);
    check("tissue in any channel counts",
        within(box, 12 / 400, 20 / 80) && within(box, 388 / 400, 58 / 80), { box });
    // A second channel's overview a pixel off in size is sampled, not refused.
    const c = paint(plane(401, 81), 340, 20, 390, 60);
    const odd = TF.box([a, c]);
    check("an overview of another size is resampled", within(odd, 388 / 400, 58 / 80), { odd });
}

{
    check("glass alone has no box", TF.box([plane(200, 100)]) === null);
    check("a blank overview has no box", TF.box([{ data: new Uint8Array(200 * 100), width: 200, height: 100 }]) === null);
    check("tissue everywhere has no box", TF.box([paint(plane(200, 100), 0, 0, 200, 100)]) === null);
    // Nearly everywhere, glass along one edge: still the whole image.
    check("tissue nearly everywhere has no box", TF.box([paint(plane(200, 100), 0, 0, 194, 100)]) === null);
    check("no overview has no box", TF.box([]) === null && TF.box(null) === null);
}

// -- attach -----------------------------------------------------------------

function makeViewer({ items = [] } = {}) {
    const handlers = {};
    const calls = { goHome: [] };
    const state = { center: { x: 0.5, y: 0.1 }, zoom: 1 };
    const viewer = {
        calls,
        state,
        world: {
            items,
            getItemCount() { return this.items.length; },
            getItemAt(i) { return this.items[i]; },
            addHandler(name, fn) { (handlers[name] ||= []).push(fn); },
            removeHandler(name, fn) { handlers[name] = (handlers[name] || []).filter((f) => f !== fn); },
            add(item) { this.items.push(item); (handlers["add-item"] || []).slice().forEach((fn) => fn({ item })); },
            handlers,
        },
        viewport: {
            getCenter() { return { ...state.center }; },
            getZoom() { return state.zoom; },
            goHome(immediately) { calls.goHome.push(immediately); },
        },
    };
    return viewer;
}

function channelItem(srcIdx, { tileFormat = 8 } = {}) {
    // A 4000 x 800 image placed 1 wide in viewport coordinates.
    return {
        source: { srcIdx, tileFormat, dimensions: { x: 4000, y: 800 } },
        imageToViewportRectangle(x, y, w, h) { return { x: x / 4000, y: y / 4000, width: w / 4000, height: h / 4000 }; },
    };
}

const strip = paint(paint(plane(400, 80), 10, 15, 60, 65), 340, 20, 390, 60);

async function attachCases() {
    {
        const viewer = makeViewer();
        const boxes = [];
        const urls = [];
        const done = TF.attach(viewer, {
            viewTransform: { setHomeBox: (rect) => boxes.push(rect) },
            datasource: "ds 1",
            channels: () => ["DNA", "CD3"],
            channelName: (i) => ["DNA", "CD3", "CD8"][i],
            loadPlane: async (url) => { urls.push(url); return strip; },
        });
        check("nothing is read before a channel lands", urls.length === 0);
        viewer.world.add(channelItem(0, { tileFormat: 32 }));
        check("a mask is not a channel", urls.length === 0);
        viewer.world.add(channelItem(2));
        const rect = await done;
        check("the channels on screen and the landed one are read, once each",
            urls.length === 3 && urls.some((u) => u.endsWith("/CD8")) && new Set(urls).size === 3, urls);
        check("from the overview route", urls[0] === "/generated/overview/ds%201/DNA", urls);
        check("home is set to the tissue", boxes.length === 1 && boxes[0] === rect, { boxes });
        check("in viewport coordinates", rect && rect.x < 10 / 400 && rect.x + rect.width > 390 / 400
            && rect.y + rect.height <= 0.2 + 1e-9, { rect });
        check("the unmoved first view glides there", viewer.calls.goHome.length === 1 && viewer.calls.goHome[0] === false,
            viewer.calls.goHome);
        check("the add-item handler is let go", (viewer.world.handlers["add-item"] || []).length === 0);
    }
    {
        // Moved while the overviews were on their way: home is set, the view
        // is left where it was put.
        const viewer = makeViewer({ items: [channelItem(0)] });
        const boxes = [];
        await TF.attach(viewer, {
            viewTransform: { setHomeBox: (rect) => boxes.push(rect) },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async () => { viewer.state.zoom = 3; return strip; },
        });
        check("a moved view keeps its place", boxes.length === 1 && viewer.calls.goHome.length === 0,
            { boxes, goHome: viewer.calls.goHome });
    }
    {
        const viewer = makeViewer({ items: [channelItem(0)] });
        const boxes = [];
        const result = await TF.attach(viewer, {
            viewTransform: { setHomeBox: (rect) => boxes.push(rect) },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async () => plane(400, 80),
        });
        check("glass alone leaves home alone", result === null && boxes.length === 0 && viewer.calls.goHome.length === 0);
    }
    {
        const viewer = makeViewer({ items: [channelItem(0)] });
        const result = await TF.attach(viewer, {
            viewTransform: { setHomeBox() {} },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async () => { throw new Error("HTTP 404"); },
        });
        check("an overview that will not load leaves home alone", result === null && viewer.calls.goHome.length === 0);
    }
    {
        const viewer = makeViewer({ items: [channelItem(0)] });
        let read = 0;
        const result = await TF.attach(viewer, {
            viewTransform: { setHomeBox() {} },
            datasource: "ds",
            imageKind: "brightfield",
            channelName: () => "RGB",
            loadPlane: async () => { read += 1; return strip; },
        });
        check("brightfield is not read", result === null && read === 0);
    }
}

attachCases().then(() => {
    process.stderr.write(JSON.stringify({ checked, failures }, null, 2));
    process.exitCode = failures.length ? 1 : 0;
}, (error) => {
    failures.push({ name: "the probe threw", detail: String(error && error.stack || error) });
    process.stderr.write(JSON.stringify({ checked, failures }, null, 2));
    process.exitCode = 1;
});
