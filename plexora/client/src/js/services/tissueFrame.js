/**
 * tissueFrame.js -- where the tissue is, so the first view shows it.
 *
 * A slide is often more glass than tissue: a long strip with a section at
 * each end, a core in one corner. Home used to frame the whole image (or fill
 * the viewer from its middle), and a first view of glass is a black screen
 * that reads as "nothing loaded". Here the tissue's bounding box is found on
 * the channels' whole-image overviews -- the mini-map's source,
 * GET /generated/overview/<datasource>/<channel>, ~200-400 px a side, in the
 * same byte domain as the tiles -- and handed to the view's home
 * (services/viewTransform.js `setHomeBox`). The first view glides there once
 * it is known, unless something has moved the view meanwhile.
 *
 * Never at the first picture's expense: nothing is asked until the first
 * channel has drawn its first view, the requests are low priority, and all of
 * it gives up at a deadline (see `attach`).
 *
 * Finding it: the brightest of the channels on screen, pixel by pixel,
 * smoothed over 3 x 3, cut at Otsu's threshold; pieces smaller than a
 * fiftieth of the largest are dust and dropped; the box of the rest, with a
 * margin. No answer (and home stays as it was) when the overview has no
 * contrast to cut, or when tissue covers nearly all of it.
 *
 * Fluorescence only: a brightfield project's overview is a colour picture
 * whose tissue is darker than its glass, and the RGB and blank kinds have no
 * channel to read.
 *
 * Classic script, `window.PlexoraTissueFrame`, loaded from base.html before
 * imageViewer.js.
 *
 *   box(planes)          -> {x, y, width, height} fractions of the image, or null
 *   loadPlane(url)       -> {data, width, height}: one overview, one byte a pixel
 *   attach(viewer, opts) -> the first view framed on the tissue, once it is found
 *
 * A KNOWN BOX FIRST. A project that is one piece of a slide (the SCIMAP
 * notebook's Separate samples) shows the whole slide, and the overview finds
 * every piece on it. Its record carries its own cells' box instead
 * (config.tissueBox, image pixels, written when the piece was made: scimap
 * server/pieceprojects.py BOX), and that is framed at once -- before the first
 * tiles are asked for, so only the piece's tiles are -- with nothing read.
 * Zooming out still shows the whole slide.
 */
(function (global) {
    "use strict";

    //: At most this many channels are read: the first is nearly always the
    //: nuclear stain, which is the tissue's outline on its own.
    const MAX_CHANNELS = 2;
    //: From the first channel landing, how long the first picture may take
    //: to settle and the overviews to come. Past it nothing moves: a glide
    //: that late reads as the viewer jumping, not as a first view.
    const DEADLINE_MS = 6000;
    //: The box is found on at most this many pixels; a larger overview is
    //: sampled down first. The mini-map's are ~200-400 px a side already.
    const MAX_GRID = 256 * 256;
    //: A piece smaller than this fraction of the largest piece is dust.
    const MIN_PIECE_OF_LARGEST = 0.02;
    //: ...and one smaller than this many overview pixels is noise.
    const MIN_PIECE_PIXELS = 6;
    //: Otsu's two classes closer than this (byte levels) are one: no tissue
    //: stands out from the glass.
    const MIN_CONTRAST = 8;
    //: Tissue over more than this fraction of the box is the whole image:
    //: nothing to frame.
    const MAX_COVER = 0.9;
    //: The margin around the box, a fraction of its larger side.
    const MARGIN = 0.06;

    /** The per-pixel maximum of `planes`, sampled on a `width` x `height` grid. */
    function brightest(planes, width, height) {
        const out = new Uint8Array(width * height);
        for (const plane of planes) {
            const same = plane.width === width && plane.height === height;
            for (let y = 0; y < height; y += 1) {
                const sy = same ? y : Math.min(plane.height - 1, Math.floor(y * plane.height / height));
                for (let x = 0; x < width; x += 1) {
                    const sx = same ? x : Math.min(plane.width - 1, Math.floor(x * plane.width / width));
                    const value = plane.data[sy * plane.width + sx];
                    const at = y * width + x;
                    if (value > out[at]) out[at] = value;
                }
            }
        }
        return out;
    }

    /** A 3 x 3 mean, edges averaged over what is inside. */
    function smooth(data, width, height) {
        const out = new Uint8Array(data.length);
        for (let y = 0; y < height; y += 1) {
            for (let x = 0; x < width; x += 1) {
                let sum = 0;
                let count = 0;
                for (let dy = -1; dy <= 1; dy += 1) {
                    const yy = y + dy;
                    if (yy < 0 || yy >= height) continue;
                    for (let dx = -1; dx <= 1; dx += 1) {
                        const xx = x + dx;
                        if (xx < 0 || xx >= width) continue;
                        sum += data[yy * width + xx];
                        count += 1;
                    }
                }
                out[y * width + x] = Math.round(sum / count);
            }
        }
        return out;
    }

    /** Otsu's threshold of byte data: {threshold, contrast} (class means apart). */
    function otsu(data) {
        const histogram = new Float64Array(256);
        for (let i = 0; i < data.length; i += 1) histogram[data[i]] += 1;
        const total = data.length;
        let sumAll = 0;
        for (let level = 0; level < 256; level += 1) sumAll += level * histogram[level];
        let weightLow = 0;
        let sumLow = 0;
        let best = -1;
        let threshold = 0;
        let contrast = 0;
        for (let level = 0; level < 255; level += 1) {
            weightLow += histogram[level];
            if (!weightLow) continue;
            const weightHigh = total - weightLow;
            if (!weightHigh) break;
            sumLow += level * histogram[level];
            const meanLow = sumLow / weightLow;
            const meanHigh = (sumAll - sumLow) / weightHigh;
            const between = weightLow * weightHigh * (meanLow - meanHigh) ** 2;
            if (between > best) {
                best = between;
                threshold = level;
                contrast = meanHigh - meanLow;
            }
        }
        return { threshold, contrast };
    }

    /** Connected pieces (4-neighbour) of `mask`: [{area, x0, y0, x1, y1}]. */
    function pieces(mask, width, height) {
        const label = new Int32Array(mask.length);
        const found = [];
        const stack = [];
        for (let start = 0; start < mask.length; start += 1) {
            if (!mask[start] || label[start]) continue;
            const piece = { area: 0, x0: width, y0: height, x1: -1, y1: -1 };
            label[start] = found.length + 1;
            stack.push(start);
            while (stack.length) {
                const at = stack.pop();
                const x = at % width;
                const y = (at - x) / width;
                piece.area += 1;
                if (x < piece.x0) piece.x0 = x;
                if (x > piece.x1) piece.x1 = x;
                if (y < piece.y0) piece.y0 = y;
                if (y > piece.y1) piece.y1 = y;
                const next = [
                    x > 0 ? at - 1 : -1,
                    x < width - 1 ? at + 1 : -1,
                    y > 0 ? at - width : -1,
                    y < height - 1 ? at + width : -1,
                ];
                for (const n of next) {
                    if (n >= 0 && mask[n] && !label[n]) {
                        label[n] = found.length + 1;
                        stack.push(n);
                    }
                }
            }
            found.push(piece);
        }
        return found;
    }

    /**
     * The tissue's box in `planes` (overviews of one image, one byte a pixel),
     * as fractions of the image: {x, y, width, height}. Null when there is no
     * tissue to tell from glass, or when it covers nearly all of the image.
     */
    function box(planes) {
        const usable = (planes || []).filter((plane) => plane && plane.width > 0 && plane.height > 0
            && plane.data && plane.data.length >= plane.width * plane.height);
        if (!usable.length) return null;
        const first = usable[0];
        const stride = Math.max(1, Math.ceil(Math.sqrt(first.width * first.height / MAX_GRID)));
        const width = Math.max(1, Math.floor(first.width / stride));
        const height = Math.max(1, Math.floor(first.height / stride));
        const signal = smooth(brightest(usable, width, height), width, height);
        const { threshold, contrast } = otsu(signal);
        if (contrast < MIN_CONTRAST) return null;
        const mask = new Uint8Array(signal.length);
        for (let i = 0; i < signal.length; i += 1) mask[i] = signal[i] > threshold ? 1 : 0;
        const found = pieces(mask, width, height);
        if (!found.length) return null;
        const largest = Math.max(...found.map((piece) => piece.area));
        const keep = found.filter((piece) => piece.area >= Math.max(MIN_PIECE_PIXELS, largest * MIN_PIECE_OF_LARGEST));
        if (!keep.length) return null;
        let x0 = width;
        let y0 = height;
        let x1 = -1;
        let y1 = -1;
        let area = 0;
        for (const piece of keep) {
            x0 = Math.min(x0, piece.x0);
            y0 = Math.min(y0, piece.y0);
            x1 = Math.max(x1, piece.x1);
            y1 = Math.max(y1, piece.y1);
            area += piece.area;
        }
        if (area > MAX_COVER * width * height) return null;
        // Pixel edges, not centres: a piece in columns 3..5 spans 3 to 6.
        const margin = MARGIN * Math.max(x1 + 1 - x0, y1 + 1 - y0) + 1;
        const left = Math.max(0, x0 - margin);
        const top = Math.max(0, y0 - margin);
        const right = Math.min(width, x1 + 1 + margin);
        const bottom = Math.min(height, y1 + 1 + margin);
        return {
            x: left / width,
            y: top / height,
            width: (right - left) / width,
            height: (bottom - top) / height,
        };
    }

    /**
     * One channel's overview, one byte a pixel. Decoded as the mini-map does
     * (views/miniMap.js `_fetchOverview`): no colour profile, no premultiply,
     * because these bytes are measurements. Throws on a failed answer.
     */
    async function loadPlane(url, fetchImpl = global.fetch, signal = undefined) {
        // Low: whatever tile is still on its way goes first.
        const response = await (fetchImpl || global.fetch)(url, { priority: "low", ...(signal ? { signal } : {}) });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const bitmap = await global.createImageBitmap(await response.blob(), {
            premultiplyAlpha: "none",
            colorSpaceConversion: "none",
        });
        const { width, height } = bitmap;
        const canvas = global.document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const context = canvas.getContext("2d", { willReadFrequently: true });
        context.drawImage(bitmap, 0, 0);
        bitmap.close?.();
        const rgba = context.getImageData(0, 0, width, height).data;
        const data = new Uint8Array(width * height);
        for (let pixel = 0, offset = 0; pixel < data.length; pixel += 1, offset += 4) {
            data[pixel] = rgba[offset];
        }
        return { data, width, height };
    }

    function overviewUrl(datasource, channel) {
        const path = `generated/overview/${encodeURIComponent(datasource)}/${encodeURIComponent(channel)}`;
        return typeof global.plexoraUrl === "function" ? global.plexoraUrl(path) : `/${path}`;
    }

    /** The image channel a world item draws, or null (a mask, a layer). */
    function channelOf(item) {
        const source = item?.source;
        if (!source || source.tileFormat === 32 || !Number.isInteger(source.srcIdx)) return null;
        return source;
    }

    //: How far the view may have drifted from home and still count as not
    //: moved: a hundredth of the view's width, a hundredth of its zoom.
    const STILL = 0.01;

    /** Where the viewport is headed: its centre and zoom. */
    function viewOf(viewport) {
        return { center: viewport.getCenter(false), zoom: viewport.getZoom(false) };
    }

    //: A glide smaller than this -- a tenth of the zoom, a twentieth of the
    //: view's width -- is not worth the tiles it fetches.
    const WORTH_ZOOM = 0.1;
    const WORTH_PAN = 0.05;

    /** Whether going from view `a` to view `b` changes what is seen enough. */
    function worthGlide(a, b) {
        if (!a || !b || !(a.zoom > 0) || !(b.zoom > 0)) return true;
        const width = 1 / a.zoom;
        return Math.abs(b.zoom / a.zoom - 1) > WORTH_ZOOM
            || Math.hypot(a.center.x - b.center.x, a.center.y - b.center.y) > WORTH_PAN * width;
    }

    /** Whether `b` is still the view `a` was: no pan, no zoom, no scene. */
    function sameView(a, b) {
        if (!a || !b || !(a.zoom > 0) || !(b.zoom > 0)) return false;
        const width = 1 / a.zoom;
        return Math.abs(a.center.x - b.center.x) <= STILL * width
            && Math.abs(a.center.y - b.center.y) <= STILL * width
            && Math.abs(b.zoom / a.zoom - 1) <= STILL;
    }

    /** Whether a world item has every tile its view needs on screen. */
    function loaded(item) {
        return typeof item?.getFullyLoaded === "function" ? Boolean(item.getFullyLoaded()) : true;
    }

    /**
     * Frame the first view of `viewer` (OpenSeadragon) on the tissue.
     *
     * NEVER AT THE PICTURE'S EXPENSE. A black screen for a moment is fine; a
     * slower first picture is not. So nothing here runs until the first
     * channel has drawn every tile of its first view (OSD's fully loaded):
     * the overview requests then compete with no tile, and the server's work
     * for them (a channel's window, a data node's answer) is not in the first
     * tiles' way. They are asked at low priority, at most MAX_CHANNELS of
     * them, and the whole thing has DEADLINE_MS from the first channel
     * landing: a picture that has not settled by then, or an overview that
     * has not come, and it gives up -- home as before, nothing moved, no
     * request left running. The box itself is worked out on at most
     * MAX_GRID pixels.
     *
     * Then the tissue's box becomes home (`viewTransform.setHomeBox`), and
     * the view glides there if it is still where home first put it -- a saved
     * scene, a bookmark or a person's own pan is never undone -- and if the
     * glide would change the view at all: a box that is the whole image
     * (sections at both ends of a strip) refetches nothing. Once per viewer.
     *
     * opts:
     *   viewTransform  the view's ViewTransform (setHomeBox, homeTarget)
     *   datasource     the project's datasource name
     *   imageKind      config.image_kind; only a channel stack is read
     *   knownBox       config.tissueBox, [x0, y0, x1, y1] image pixels: framed at once, nothing read
     *   channels()     full names of the channels on screen (may be empty)
     *   channelName(srcIdx) the full name of a world item's channel
     *   loadPlane(url, signal) overview loader (tests); loadPlane above by default
     *   defer(fn)      runs fn after OpenSeadragon's own home (setTimeout 0)
     *   now()          milliseconds, for the deadline (tests)
     *   timer(fn, ms)  setTimeout (tests)
     * Returns a promise of the box in viewport coordinates, or null.
     */
    /** `[x0, y0, x1, y1]` in image pixels as {x0, y0, x1, y1}, or null when unusable. */
    function usableBox(box) {
        if (!Array.isArray(box) || box.length !== 4) return null;
        const [x0, y0, x1, y1] = box.map(Number);
        if (![x0, y0, x1, y1].every(Number.isFinite) || x1 <= x0 || y1 <= y0) return null;
        return { x0, y0, x1, y1 };
    }

    /**
     * Home on a box already known, in image pixels: set as soon as the first
     * item is in the world, and gone to at once, with no glide -- it is the
     * first view, not a correction of one. Not over a view something else
     * has set meanwhile (a launch's region, a bookmark): then only Home goes
     * there. A box that is most of the image frames nothing new: home stays.
     */
    function frameKnown(viewer, viewTransform, known, defer) {
        const world = viewer.world;
        return new Promise((resolve) => {
            const go = () => {
                const item = world.getItemAt(0);
                const size = item?.source?.dimensions;
                if (!size || !(size.x > 0) || !(size.y > 0)) {
                    resolve(null);
                    return;
                }
                const x0 = Math.max(0, known.x0);
                const y0 = Math.max(0, known.y0);
                const x1 = Math.min(size.x, known.x1);
                const y1 = Math.min(size.y, known.y1);
                const width = x1 - x0;
                const height = y1 - y0;
                if (!(width > 0) || !(height > 0) || width * height >= MAX_COVER * size.x * size.y) {
                    resolve(null);
                    return;
                }
                const margin = MARGIN * Math.max(width, height);
                const left = Math.max(0, x0 - margin);
                const top = Math.max(0, y0 - margin);
                const rect = item.imageToViewportRectangle(left, top,
                    Math.min(size.x, x1 + margin) - left, Math.min(size.y, y1 + margin) - top);
                // The image's own home, where OpenSeadragon has just put the
                // view: anywhere else, something chose that view.
                const natural = viewTransform._homeTarget?.(null) || null;
                const untouched = !natural || sameView(natural, viewOf(viewer.viewport));
                viewTransform.setHomeBox(rect);
                if (untouched) viewer.viewport.goHome(true);
                resolve(rect);
            };
            if (world.getItemCount() > 0) {
                defer(go);
                return;
            }
            const onAdd = () => {
                world.removeHandler("add-item", onAdd);
                defer(go);
            };
            world.addHandler("add-item", onAdd);
        });
    }

    function attach(viewer, {
        viewTransform, datasource, imageKind = "", knownBox = null, channels = () => [], channelName = () => null,
        loadPlane: load = (url, signal) => loadPlane(url, undefined, signal),
        defer = (fn) => global.setTimeout(fn, 0),
        now = () => Date.now(),
        timer = (fn, ms) => global.setTimeout(fn, ms),
    } = {}) {
        const world = viewer?.world;
        if (!world || !viewTransform?.setHomeBox || !datasource) return Promise.resolve(null);
        // Known: any kind of image, and no overview read. A box that frames
        // nothing new falls back to finding the tissue, as without one.
        const known = usableBox(knownBox);
        if (known) {
            return frameKnown(viewer, viewTransform, known, defer).then((rect) => rect || fromOverview());
        }
        return fromOverview();

        function fromOverview() {
        if (["brightfield", "rgb", "blank"].includes(imageKind)) return Promise.resolve(null);
        return new Promise((resolve) => {
            let landedAt = 0;
            const firstChannel = () => {
                for (let i = 0; i < world.getItemCount(); i += 1) {
                    const item = world.getItemAt(i);
                    if (channelOf(item)) return item;
                }
                return null;
            };
            const left = () => DEADLINE_MS - (now() - landedAt);
            /** Resolves true once `item` is fully loaded, false at the deadline. */
            const settled = (item) => new Promise((done) => {
                if (loaded(item)) {
                    done(true);
                    return;
                }
                if (typeof item.addHandler !== "function") {
                    done(true);
                    return;
                }
                let over = false;
                const onChange = (event) => {
                    if (over || !(event?.fullyLoaded ?? loaded(item))) return;
                    over = true;
                    item.removeHandler?.("fully-loaded-change", onChange);
                    done(true);
                };
                item.addHandler("fully-loaded-change", onChange);
                timer(() => {
                    if (over) return;
                    over = true;
                    item.removeHandler?.("fully-loaded-change", onChange);
                    done(false);
                }, Math.max(0, left()));
            });
            const run = async () => {
                const item = firstChannel();
                if (!item) return null;
                // Where OpenSeadragon's home has just put the view (its
                // target, not a frame of the way there).
                const home = viewOf(viewer.viewport);
                if (!(await settled(item)) || left() <= 0) return null;
                const names = [];
                // The channel that landed first (on screen for certain), then
                // whatever else is on.
                for (const name of [channelName(item.source.srcIdx), ...(channels() || [])]) {
                    if (name && !names.includes(name)) names.push(name);
                }
                const abort = typeof global.AbortController === "function" ? new global.AbortController() : null;
                let late = false;
                timer(() => {
                    late = true;
                    abort?.abort();
                }, Math.max(0, left()));
                const planes = await Promise.all(names.slice(0, MAX_CHANNELS).map(
                    (name) => load(overviewUrl(datasource, name), abort?.signal).catch(() => null)));
                if (late || left() <= 0) return null;
                const found = box(planes.filter(Boolean));
                if (!found) return null;
                const size = item.source.dimensions;
                const rect = item.imageToViewportRectangle(
                    found.x * size.x, found.y * size.y, found.width * size.x, found.height * size.y);
                viewTransform.setHomeBox(rect);
                const current = viewOf(viewer.viewport);
                const target = viewTransform.homeTarget?.();
                if (worthGlide(current, target) && sameView(home, current)) {
                    viewer.viewport.goHome(false);
                }
                return rect;
            };
            const start = () => {
                landedAt = now();
                defer(() => run().then(resolve, (error) => {
                    console.warn("tissueFrame: the tissue could not be found", error);
                    resolve(null);
                }));
            };
            if (firstChannel()) {
                start();
                return;
            }
            const onAdd = () => {
                if (!firstChannel()) return;
                world.removeHandler("add-item", onAdd);
                start();
            };
            world.addHandler("add-item", onAdd);
        });
        }
    }

    const TissueFrame = { box, loadPlane, attach, overviewUrl, usableBox };
    global.PlexoraTissueFrame = TissueFrame;
    if (typeof module !== "undefined" && module.exports) {
        module.exports = TissueFrame;
    }
})(typeof window !== "undefined" ? window : globalThis);
