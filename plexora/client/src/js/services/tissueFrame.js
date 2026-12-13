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
 */
(function (global) {
    "use strict";

    //: At most this many channels are read: the first is nearly always the
    //: nuclear stain, which is the tissue's outline on its own.
    const MAX_CHANNELS = 4;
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

    /** The per-pixel maximum of `planes`, sampled on the first one's grid. */
    function brightest(planes) {
        const { width, height } = planes[0];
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
        const { width, height } = usable[0];
        const signal = smooth(brightest(usable), width, height);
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
    async function loadPlane(url, fetchImpl = global.fetch) {
        const response = await fetchImpl(url);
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

    /** Whether `b` is still the view `a` was: no pan, no zoom, no scene. */
    function sameView(a, b) {
        if (!a || !b || !(a.zoom > 0) || !(b.zoom > 0)) return false;
        const width = 1 / a.zoom;
        return Math.abs(a.center.x - b.center.x) <= STILL * width
            && Math.abs(a.center.y - b.center.y) <= STILL * width
            && Math.abs(b.zoom / a.zoom - 1) <= STILL;
    }

    /**
     * Frame the first view of `viewer` (OpenSeadragon) on the tissue.
     *
     * When the world's first image channel lands -- OpenSeadragon has just
     * gone home for it -- the overviews of the channels on screen are read,
     * the tissue's box becomes home (`viewTransform.setHomeBox`), and the view
     * glides there if it is still where home first put it: a saved scene, a
     * bookmark or a person's own pan is never undone. Once per viewer.
     *
     * opts:
     *   viewTransform  the view's ViewTransform (setHomeBox)
     *   datasource     the project's datasource name
     *   imageKind      config.image_kind; only a channel stack is read
     *   channels()     full names of the channels on screen (may be empty)
     *   channelName(srcIdx) the full name of a world item's channel
     *   loadPlane(url) overview loader (tests); loadPlane above by default
     *   defer(fn)      runs fn after OpenSeadragon's own home (setTimeout 0)
     * Returns a promise of the box in viewport coordinates, or null.
     */
    function attach(viewer, {
        viewTransform, datasource, imageKind = "", channels = () => [], channelName = () => null,
        loadPlane: load = loadPlane, defer = (fn) => global.setTimeout(fn, 0),
    } = {}) {
        const world = viewer?.world;
        if (!world || !viewTransform?.setHomeBox || !datasource) return Promise.resolve(null);
        if (["brightfield", "rgb", "blank"].includes(imageKind)) return Promise.resolve(null);
        return new Promise((resolve) => {
            const firstChannel = () => {
                for (let i = 0; i < world.getItemCount(); i += 1) {
                    const item = world.getItemAt(i);
                    if (channelOf(item)) return item;
                }
                return null;
            };
            const run = async () => {
                const item = firstChannel();
                if (!item) return null;
                // Where OpenSeadragon's home has just put the view (its
                // target, not a frame of the way there).
                const home = viewOf(viewer.viewport);
                const names = [];
                for (const name of [...(channels() || []), channelName(item.source.srcIdx)]) {
                    if (name && !names.includes(name)) names.push(name);
                }
                const planes = await Promise.all(names.slice(0, MAX_CHANNELS).map(
                    (name) => load(overviewUrl(datasource, name)).catch(() => null)));
                const found = box(planes.filter(Boolean));
                if (!found) return null;
                const size = item.source.dimensions;
                const rect = item.imageToViewportRectangle(
                    found.x * size.x, found.y * size.y, found.width * size.x, found.height * size.y);
                viewTransform.setHomeBox(rect);
                if (sameView(home, viewOf(viewer.viewport))) {
                    viewer.viewport.goHome(false);
                }
                return rect;
            };
            const start = () => defer(() => run().then(resolve, (error) => {
                console.warn("tissueFrame: the tissue could not be found", error);
                resolve(null);
            }));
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

    const TissueFrame = { box, loadPlane, attach, overviewUrl };
    global.PlexoraTissueFrame = TissueFrame;
    if (typeof module !== "undefined" && module.exports) {
        module.exports = TissueFrame;
    }
})(typeof window !== "undefined" ? window : globalThis);
