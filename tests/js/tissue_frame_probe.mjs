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
    Uint8Array, Int32Array, Float64Array, AbortController,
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
    // A larger core, and an 8 x 8 fleck of dust in the far corner: big
    // enough to outlast the sampling and smoothing, small beside the tissue.
    const slide = paint(paint(plane(300, 300), 20, 30, 140, 150), 284, 284, 292, 292, 250);
    const box = TF.box([slide]);
    check("dust does not stretch the box", box && box.x + box.width < 0.65 && box.y + box.height < 0.65, { box });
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

/** A 4000 x 800 image placed 1 wide in viewport coordinates; `settled`
 *  false until `settle()` raises OSD's fully-loaded-change. */
function channelItem(srcIdx, { tileFormat = 8, settled = true } = {}) {
    const handlers = {};
    const item = {
        source: { srcIdx, tileFormat, dimensions: { x: 4000, y: 800 } },
        fullyLoaded: settled,
        getFullyLoaded() { return this.fullyLoaded; },
        addHandler(name, fn) { (handlers[name] ||= []).push(fn); },
        removeHandler(name, fn) { handlers[name] = (handlers[name] || []).filter((f) => f !== fn); },
        settle() {
            this.fullyLoaded = true;
            (handlers["fully-loaded-change"] || []).slice().forEach((fn) => fn({ fullyLoaded: true }));
        },
        handlers,
        imageToViewportRectangle(x, y, w, h) { return { x: x / 4000, y: y / 4000, width: w / 4000, height: h / 4000 }; },
    };
    return item;
}

/** A clock and timers the probe moves by hand. */
function clock() {
    const timers = [];
    const c = {
        t: 1000,
        timers,
        now: () => c.t,
        timer: (fn, ms) => timers.push({ fn, at: c.t + ms, live: true }),
        /** Move time on, firing what falls due. */
        advance(ms) {
            c.t += ms;
            for (const timer of timers) {
                if (timer.live && timer.at <= c.t) {
                    timer.live = false;
                    timer.fn();
                }
            }
        },
    };
    return c;
}

const strip = paint(paint(plane(400, 80), 60, 25, 110, 55), 290, 30, 340, 50);
const tick = () => new Promise((resolve) => setImmediate(resolve));

async function attachCases() {
    {
        const viewer = makeViewer();
        const boxes = [];
        const urls = [];
        const c = clock();
        const done = TF.attach(viewer, {
            viewTransform: { setHomeBox: (rect) => boxes.push(rect) },
            datasource: "ds 1",
            channels: () => ["DNA", "CD3"],
            channelName: (i) => ["DNA", "CD3", "CD8"][i],
            loadPlane: async (url) => { urls.push(url); return strip; },
            now: c.now, timer: c.timer,
        });
        check("nothing is read before a channel lands", urls.length === 0);
        viewer.world.add(channelItem(0, { tileFormat: 32 }));
        check("a mask is not a channel", urls.length === 0);
        viewer.world.add(channelItem(2));
        const rect = await done;
        check("the landed channel is read first, and at most two",
            urls.length === 2 && urls[0].endsWith("/CD8") && urls[1].endsWith("/DNA"), urls);
        check("from the overview route", urls[1] === "/generated/overview/ds%201/DNA", urls);
        check("home is set to the tissue", boxes.length === 1 && boxes[0] === rect, { boxes });
        check("in viewport coordinates", rect && rect.x < 60 / 400 && rect.x + rect.width > 340 / 400
            && rect.y + rect.height <= 0.2 + 1e-9, { rect });
        check("the unmoved first view glides there", viewer.calls.goHome.length === 1 && viewer.calls.goHome[0] === false,
            viewer.calls.goHome);
        check("the add-item handler is let go", (viewer.world.handlers["add-item"] || []).length === 0);
    }
    {
        // NOT IN THE FIRST PICTURE'S WAY: nothing is asked until the first
        // channel has drawn its first view.
        const item = channelItem(0, { settled: false });
        const viewer = makeViewer({ items: [item] });
        const urls = [];
        const c = clock();
        const done = TF.attach(viewer, {
            viewTransform: { setHomeBox() {} },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async (url) => { urls.push(url); return strip; },
            now: c.now, timer: c.timer,
        });
        await tick();
        c.advance(2000);
        await tick();
        check("no overview is asked while the first tiles load", urls.length === 0, urls);
        item.settle();
        await done;
        check("it is asked once they have", urls.length === 1, urls);
        check("the fully-loaded handler is let go", (item.handlers["fully-loaded-change"] || []).length === 0);
    }
    {
        // A picture that never settles in time: nothing asked, nothing moved.
        const item = channelItem(0, { settled: false });
        const viewer = makeViewer({ items: [item] });
        const urls = [];
        const boxes = [];
        const c = clock();
        const done = TF.attach(viewer, {
            viewTransform: { setHomeBox: (rect) => boxes.push(rect) },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async (url) => { urls.push(url); return strip; },
            now: c.now, timer: c.timer,
        });
        await tick();
        c.advance(60000);
        const result = await done;
        item.settle();
        await tick();
        check("a slow first picture gets no overview request", result === null && urls.length === 0 && boxes.length === 0,
            { result, urls, boxes });
        check("nor a glide", viewer.calls.goHome.length === 0);
    }
    {
        // Overviews that come after the deadline: dropped, the request
        // aborted, home as before.
        const viewer = makeViewer({ items: [channelItem(0)] });
        const boxes = [];
        const c = clock();
        let signal = null;
        let answer;
        const done = TF.attach(viewer, {
            viewTransform: { setHomeBox: (rect) => boxes.push(rect) },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: (url, s) => { signal = s; return new Promise((r) => { answer = r; }); },
            now: c.now, timer: c.timer,
        });
        await tick();
        c.advance(60000);
        answer(strip);
        const result = await done;
        check("a late overview moves nothing", result === null && boxes.length === 0 && viewer.calls.goHome.length === 0,
            { result, boxes });
        check("and its request is aborted", !!signal && signal.aborted === true);
    }
    {
        // A box whose home is where the view already is: home set, no glide
        // (it would refetch a view's tiles to show the same picture).
        const viewer = makeViewer({ items: [channelItem(0)] });
        const boxes = [];
        const c = clock();
        await TF.attach(viewer, {
            viewTransform: {
                setHomeBox: (rect) => boxes.push(rect),
                homeTarget: () => ({ center: { x: 0.51, y: 0.1 }, zoom: 1.05 }),
            },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async () => strip,
            now: c.now, timer: c.timer,
        });
        check("no glide that changes nothing", boxes.length === 1 && viewer.calls.goHome.length === 0,
            { boxes, goHome: viewer.calls.goHome });
    }
    {
        const viewer = makeViewer({ items: [channelItem(0)] });
        const c = clock();
        await TF.attach(viewer, {
            viewTransform: { setHomeBox() {}, homeTarget: () => ({ center: { x: 0.2, y: 0.1 }, zoom: 3 }) },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async () => strip,
            now: c.now, timer: c.timer,
        });
        check("a glide that changes the view happens", viewer.calls.goHome.length === 1);
    }
    {
        // Moved while the overviews were on their way: home is set, the view
        // is left where it was put.
        const viewer = makeViewer({ items: [channelItem(0)] });
        const boxes = [];
        const c = clock();
        await TF.attach(viewer, {
            viewTransform: { setHomeBox: (rect) => boxes.push(rect) },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async () => { viewer.state.zoom = 3; return strip; },
            now: c.now, timer: c.timer,
        });
        check("a moved view keeps its place", boxes.length === 1 && viewer.calls.goHome.length === 0,
            { boxes, goHome: viewer.calls.goHome });
    }
    {
        const viewer = makeViewer({ items: [channelItem(0)] });
        const boxes = [];
        const c = clock();
        const result = await TF.attach(viewer, {
            viewTransform: { setHomeBox: (rect) => boxes.push(rect) },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async () => plane(400, 80),
            now: c.now, timer: c.timer,
        });
        check("glass alone leaves home alone", result === null && boxes.length === 0 && viewer.calls.goHome.length === 0);
    }
    {
        const viewer = makeViewer({ items: [channelItem(0)] });
        const c = clock();
        const result = await TF.attach(viewer, {
            viewTransform: { setHomeBox() {} },
            datasource: "ds",
            channelName: () => "DNA",
            loadPlane: async () => { throw new Error("HTTP 404"); },
            now: c.now, timer: c.timer,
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
    {
        // The overview is asked at low priority, abortable.
        const asked = [];
        context.createImageBitmap = async () => ({ width: 2, height: 1, close() {} });
        context.document = {
            createElement: () => ({
                getContext: () => ({
                    drawImage() {},
                    getImageData: () => ({ data: Uint8Array.from([9, 9, 9, 255, 200, 200, 200, 255]) }),
                }),
            }),
        };
        const fetchImpl = async (url, init) => { asked.push({ url, init }); return { ok: true, blob: async () => ({}) }; };
        const signal = { aborted: false };
        const got = await TF.loadPlane("/x", fetchImpl, signal);
        check("the overview is asked at low priority", asked[0]?.init?.priority === "low", asked);
        check("with the deadline's signal", asked[0]?.init?.signal === signal);
        check("and read one byte a pixel", got.width === 2 && got.data[0] === 9 && got.data[1] === 200, got);
    }
}

{
    // A big overview is sampled down, not walked pixel by pixel: the box of
    // a corner core in 3000 x 1500 comes back right.
    const big = paint(plane(3000, 1500), 300, 200, 900, 700);
    const t0 = Date.now();
    const box = TF.box([big]);
    const ms = Date.now() - t0;
    check("a big overview's box is right",
        within(box, 300 / 3000, 200 / 1500) && within(box, 898 / 3000, 698 / 1500) && box.width < 0.4, { box });
    check("and quick", ms < 1000, { ms });
}

// -- a box already known (one piece of a slide: config.tissueBox) ------------

async function knownCases() {
    const natural = { center: { x: 0.5, y: 0.1 }, zoom: 1 };
    const transform = (boxes) => ({ setHomeBox: (rect) => boxes.push(rect), _homeTarget: () => natural });
    {
        const viewer = makeViewer();
        const boxes = [];
        const urls = [];
        const done = TF.attach(viewer, {
            viewTransform: transform(boxes), datasource: "piece", imageKind: "brightfield",
            knownBox: [2000, 100, 2600, 500],
            loadPlane: async (url) => { urls.push(url); return strip; },
        });
        viewer.world.add(channelItem(0));
        const rect = await done;
        check("a known box is home at once, no overview read",
            boxes.length === 1 && urls.length === 0 && rect === boxes[0], { boxes, urls });
        check("...with a margin round it, in viewport coordinates",
            rect && rect.x < 2000 / 4000 && rect.x > 1900 / 4000 && rect.x + rect.width > 2600 / 4000
            && rect.y < 100 / 4000, { rect });
        check("...gone to at once, not glided to", viewer.calls.goHome.length === 1 && viewer.calls.goHome[0] === true,
            viewer.calls.goHome);
        check("...for any kind of image (brightfield here)", boxes.length === 1);
    }
    {
        const viewer = makeViewer({ items: [channelItem(0)] });
        viewer.state.center = { x: 0.2, y: 0.05 };   // a launch's region, set before
        const boxes = [];
        await TF.attach(viewer, { viewTransform: transform(boxes), datasource: "piece", knownBox: [2000, 100, 2600, 500] });
        check("a view something else set is kept; only Home goes to the box",
            boxes.length === 1 && viewer.calls.goHome.length === 0, viewer.calls.goHome);
    }
    {
        const viewer = makeViewer({ items: [channelItem(0)] });
        const boxes = [];
        const urls = [];
        const c = clock();
        const result = await TF.attach(viewer, { viewTransform: transform(boxes), datasource: "piece",
                                                 now: c.now, timer: c.timer,
                                                 knownBox: [0, 0, 3990, 800], channelName: () => "DNA",
                                                 loadPlane: async (url) => { urls.push(url); return strip; } });
        check("a box that is most of the image falls back to finding the tissue, as without one",
            urls.length === 1 && boxes.length === 1 && result === boxes[0], { result, boxes, urls });
    }
    {
        check("a box that is not four numbers is not used",
            TF.usableBox([1, 2, 3]) === null && TF.usableBox([5, 5, 1, 9]) === null
            && TF.usableBox(["a", 0, 1, 1]) === null && TF.usableBox(null) === null);
    }
}

attachCases().then(knownCases).then(() => {
    process.stderr.write(JSON.stringify({ checked, failures }, null, 2));
    process.exitCode = failures.length ? 1 : 0;
}, (error) => {
    failures.push({ name: "the probe threw", detail: String(error && error.stack || error) });
    process.stderr.write(JSON.stringify({ checked, failures }, null, 2));
    process.exitCode = 1;
});
