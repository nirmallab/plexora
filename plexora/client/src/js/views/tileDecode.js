/**
 * Turning the bytes a tile request returned into a typed array the shader can
 * read: the worker pool, the three decoders, and the `tile-loaded` handler that
 * picks between them.
 *
 * Extracted verbatim from imageViewer.js, where all of this lived as closures in
 * the constructor. The decode paths are unchanged; the two values the handler read
 * off `this` -- renderTileLayers and forceRepaint -- are now named dependencies.
 *
 * Served as a classic script (see base.html) and must load BEFORE imageViewer.js.
 */

/**
 * Round-robin pool of tile-decode workers (see workers/tileDecoder.js).
 *
 * Decoding is per tile per channel, so the work scales with channel count: a
 * CPU profile put it at ~2% of a 7-channel pan but ~60% of a 15-channel one.
 * Spreading it across workers both takes it off the main thread and lets
 * several tiles decode in parallel.
 *
 * Falls back to null from create() if Worker/OffscreenCanvas are unavailable,
 * and callers then decode inline -- the inline path has to exist anyway for
 * the HD and segmentation formats.
 */
class TileDecoderPool {
    static create(url, size) {
        if (typeof Worker === "undefined" || typeof OffscreenCanvas === "undefined") {
            return null;
        }
        try {
            return new TileDecoderPool(url, size);
        } catch (err) {
            console.warn("Tile decode workers unavailable, decoding inline:", err);
            return null;
        }
    }

    constructor(url, size) {
        this.pending = new Map();
        this.nextId = 0;
        this.next = 0;
        this.workers = [];
        for (let i = 0; i < size; i++) {
            const worker = new Worker(url);
            worker.onmessage = (event) => {
                const { id, ok, array, width, height, error, unsupported } = event.data;
                const entry = this.pending.get(id);
                if (!entry) {
                    return;
                }
                this.pending.delete(id);
                if (ok) {
                    entry.resolve({ array, width, height });
                } else {
                    const err = new Error(error);
                    // Distinguishes "this worker cannot handle this input" from
                    // "the worker broke": the caller falls back rather than
                    // treating it as a failure.
                    err.unsupported = !!unsupported;
                    entry.reject(err);
                }
            };
            worker.onerror = (err) => {
                // A worker-level failure orphans everything queued on it, so
                // reject all outstanding work rather than leaving tiles hung on
                // promises OSD is awaiting.
                for (const [id, entry] of this.pending) {
                    entry.reject(err instanceof Error ? err : new Error(String(err && err.message)));
                    this.pending.delete(id);
                }
            };
            this.workers.push(worker);
        }
    }

    /**
     * @param buffer - the raw tile bytes as delivered by the server
     * @param kind - "webp" (default 8-bit path) or "gray16png" (HD path)
     * @param transfer - hand the buffer to the worker instead of copying it
     *   (tileFetch.js, which owns its responses); the caller must not touch
     *   it afterwards
     * @returns Promise<{array: Uint8Array, width: number, height: number}>
     */
    decode(buffer, kind, { transfer = false } = {}) {
        const id = this.nextId++;
        const worker = this.workers[this.next];
        this.next = (this.next + 1) % this.workers.length;
        return new Promise((resolve, reject) => {
            this.pending.set(id, { resolve, reject });
            // Copied unless the caller owns the bytes: an XHR response
            // belongs to OpenSeadragon, and detaching it would corrupt
            // whatever OSD does with it afterwards. The decoded result, which
            // is the large one, is always transferred back.
            worker.postMessage({ id, buffer, kind }, transfer ? [buffer] : []);
        });
    }

    terminate() {
        this.workers.forEach((w) => w.terminate());
        this.workers = [];
        this.pending.clear();
    }
}


/** The already-decoded tile one pyramid level up, or {} when it is not resident. */
const matchTile = (e, { x, y, level }) => {
    const grid = e.tiledImage.tilesMatrix[level];
    return ((grid || {})[x] || {})[y] || {};
};


const decodeLabelTile = (responseArray) => {
    const upng = window.UPNG;
    if (upng) {
        const img = upng.decode(responseArray);
        if (img.ctype == 6 && img.depth == 8) {
            return {
                data: img.data.slice(0, 4 * img.width * img.height),
                width: img.width,
                height: img.height,
            };
        }
    }

    const pngBuffer = new Buffer(responseArray);
    const pngArray = PNG.sync.read(pngBuffer);
    return {
        data: pngArray.data.slice(0, 4 * pngArray.width * pngArray.height),
        width: pngArray.width,
        height: pngArray.height,
    };
};


/**
 * A channel tile's bytes decoded on this thread (tileFetch.js's fallback when
 * there is no worker pool): `{array, width, height, format}`.
 */
const decodeTileInline = async (buffer, kind) => {
    if (kind === "webp") {
        const out = await decodeWebpInline(buffer);
        return { ...out, format: "u8" };
    }
    const img = window.UPNG.decode(buffer);
    if (img.ctype == 0 && img.depth == 16) {
        return { array: img.data.slice(0, 2 * img.width * img.height), width: img.width,
                 height: img.height, format: "u16" };
    }
    if (img.ctype == 6 && img.depth == 8) {
        return { array: img.data.slice(0, 4 * img.width * img.height), width: img.width,
                 height: img.height, format: "u32" };
    }
    throw new Error(`a tile PNG of an unexpected kind (ctype ${img.ctype}, depth ${img.depth})`);
};

// Same algorithm as the worker, for when workers aren't available.
const decodeWebpInline = async (responseArray) => {
    const blob = new Blob([responseArray], { type: "image/webp" });
    const bitmap = await createImageBitmap(blob, { premultiplyAlpha: "none", colorSpaceConversion: "none" });
    const { width, height } = bitmap; // capture before close() -- closing zeroes these
    const canvas = new OffscreenCanvas(width, height);
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(bitmap, 0, 0);
    const rgba = ctx.getImageData(0, 0, width, height).data;
    bitmap.close();
    const array = new Uint8Array(width * height);
    for (let i = 0; i < array.length; i++) {
        array[i] = rgba[i * 4];
    }
    return { array, width, height };
};


/**
 * Leave the decoded plane on the tile's CACHE RECORD as well as on the tile.
 *
 * A registered layer's channel is drawn by two world items over one tile url
 * (see LayerChannelSet): one takes the image underneath away in proportion to
 * the layer's coverage, the other adds the layer's colour. OpenSeadragon gives
 * the two of them a single shared cache record and raises `tile-loaded` with a
 * request for only whichever of them asked first -- the other's Tile is handed
 * the cached data and never passes through the decode above, so it has no
 * `_array` of its own.
 *
 * The pixels are a property of the cached tile rather than of either Tile, so
 * this is where they belong. They are freed when the record is evicted, which
 * is what would not be true of a map kept here. tileColorize.js reads them
 * back.
 */
function shareDecoded(tile) {
    if (!tile?._array) return;
    const cache = tile.getCache?.(tile.cacheKey);
    if (!cache || cache._plexoraArray === tile._array) return;
    cache._plexoraArray = tile._array;
    cache._plexoraFormat = tile._format;
    const waiter = sharedWaiters.get(tile.cacheKey);
    if (waiter) {
        sharedWaiters.delete(tile.cacheKey);
        waiter.resolve();
    }
}


/** Twins waiting on a decode their sibling is doing, by cache key. */
const sharedWaiters = new Map();
//: Past this a twin gives up and draws empty, as it always used to -- a sibling
//: whose decode failed must not hold the tile "loading" for ever.
const SHARED_WAIT_MS = 5000;

/**
 * Wait until the tile's cache record holds a decoded plane, and take it.
 *
 * The twin of a cover/paint pair (see shareDecoded) gets `tile-loaded` with no
 * response of its own while its sibling's decode is still in a worker. Ending
 * the handler there marked the twin LOADED with no pixels: OSD stopped drawing
 * the coarser level under it, the colorize pass drew it empty, and a channel
 * went black for a few frames on the first zoom into an area. `tile-loaded`
 * is awaited, so waiting here is what keeps the coarser level on screen until
 * the plane exists.
 */
async function adoptShared(tile) {
    const cache = () => tile.getCache?.(tile.cacheKey);
    if (!cache()?._plexoraArray) {
        let waiter = sharedWaiters.get(tile.cacheKey);
        if (!waiter) {
            waiter = {};
            waiter.promise = new Promise((resolve) => { waiter.resolve = resolve; });
            sharedWaiters.set(tile.cacheKey, waiter);
        }
        let timer = null;
        await Promise.race([
            waiter.promise,
            new Promise((resolve) => { timer = setTimeout(resolve, SHARED_WAIT_MS); }),
        ]);
        clearTimeout(timer);
        if (sharedWaiters.get(tile.cacheKey) === waiter && !cache()?._plexoraArray) {
            sharedWaiters.delete(tile.cacheKey);
        }
    }
    const shared = cache();
    if (!tile._array && shared?._plexoraArray) {
        tile._array = shared._plexoraArray;
        tile._format = shared._plexoraFormat;
    }
}

/**
 * @param decoderPool      - a TileDecoderPool, or null where Worker/OffscreenCanvas
 *                           are unavailable and everything decodes inline
 * @param renderTileLayers - ImageViewer.renderTileLayers, bound to the viewer
 * @param forceRepaint     - ImageViewer.forceRepaint, bound
 */
/** One decode's duration, for optional telemetry (performanceTelemetry.js). */
function perfDecoded(format, where, started) {
    const perf = globalThis.PlexoraPerf;
    if (perf) perf.decoded(format, where, performance.now() - started);
}

function createTileLoadedHandler({ decoderPool, renderTileLayers, forceRepaint }) {
    const handleTileLoaded = async (e) => {
        const { source } = e.tiledImage;
        const { tileFormat } = source;
        // Nothing to decode by hand: OSD turned the WebP into an image
        // already, and the drawer will blit it. Everything below unpacks
        // bytes into a typed array for the shader, which this tile never
        // reaches (see tileDrawingCustom).
        if (tileFormat === RGB_TILE_FORMAT) return;
        try {
            const responseArray = e.tileRequest?.response;
            if (tileFormat == 32) {
                e.tile._isLabel = true;
                // Past full resolution (viewerManager.labelTileSource's extra
                // levels) a label tile addresses the full-resolution tile it
                // sits in. Its ids are that tile's: borrowed when it is loaded,
                // decoded from this request's bytes (the same url) only when not.
                const magnified = source.toLabelCrop
                    ? source.toTileLevels(e.tile.level, e.tile.x, e.tile.y) : null;
                let borrowed = false;
                if (magnified && magnified.relativeImageScale < 1 && !e.tile._array) {
                    const parent = matchTile(e, magnified.outputTile);
                    if (parent?._array && parent._labelWidth && parent._labelHeight) {
                        e.tile._array = parent._array;
                        e.tile._format = parent._format;
                        e.tile._labelWidth = parent._labelWidth;
                        e.tile._labelHeight = parent._labelHeight;
                        borrowed = true;
                    }
                }
                let decodedHere = false;
                if (!e.tile?._array && responseArray) {
                    const started = performance.now();
                    const decoded = decodeLabelTile(responseArray);
                    perfDecoded("label", "inline", started);
                    e.tile._array = decoded.data;
                    e.tile._format = "u32";
                    // Kept so a layer turned back on later can be rendered
                    // into this tile without re-deriving the shape from the
                    // canvas it no longer has.
                    e.tile._labelWidth = decoded.width;
                    e.tile._labelHeight = decoded.height;
                    decodedHere = true;
                }
                if (magnified && magnified.relativeImageScale < 1 && e.tile._array) {
                    e.tile._labelCrop = source.toLabelCrop(e.tile.level, e.tile.x, e.tile.y,
                        e.tile._labelWidth, e.tile._labelHeight);
                }
                if (borrowed || decodedHere) {
                    renderTileLayers(e.tile);
                }
                // Decoded is done: with the CPU renderer the layer canvases
                // are built, and the GPU cell layer draws from _array itself.
                if (e.tile?._layerContexts || e.tile?._array) {
                    return;
                }
            }
            // Trigger loading of image
            const tileArgs = [e.tile.level, e.tile.x, e.tile.y];
            const tl = source.toTileLevels(...tileArgs);
            if (tl.relativeImageScale < 1) {
                const tile = matchTile(e, tl.outputTile);
                if (tile?._array && tile?._format) {
                    e.tile._format = tile._format;
                    e.tile._array = tile._array;
                }
                if (e.tile?._array) {
                    return;
                }
                // NOT RESIDENT YET -- the first zoom past native resolution
                // into an area. Returning empty-handed here handed OSD a
                // "loaded" tile with no pixels, which it drew instead of the
                // coarser level: a black flash. This request fetched the same
                // real-tile bytes (a magnified tile addresses its source
                // tile's url), so they are decoded below like any other.
            }
            if (tileFormat == 32) {
                return;
            }
            else if (responseArray) {
                const sig = new Uint8Array(responseArray, 0, 4);
                const isWebp = sig[0] === 0x52 && sig[1] === 0x49 && sig[2] === 0x46 && sig[3] === 0x46; // "RIFF"
                if (isWebp) {
                    // Fast/default tile path: quantized 8-bit, single value
                    // per pixel. Decoded via createImageBitmap (not
                    // UPNG.js, which can't parse WebP) -- confirmed safe
                    // for this opaque/single-channel case by an in-browser
                    // spike; segmentation tiles never take this path (see
                    // decodeLabelTile) because the same decode approach
                    // was found to corrupt RGB wherever alpha=0.
                    //
                    // Preferably in a worker: the canvas readback and the
                    // per-pixel RGBA->R strip cost ~60% of a 15-channel pan
                    // when run on the main thread. The inline branch is the
                    // fallback when workers or OffscreenCanvas are absent.
                    let decoded;
                    let started = performance.now();
                    try {
                        decoded = decoderPool
                            ? await decoderPool.decode(responseArray, "webp")
                            : await decodeWebpInline(responseArray);
                        perfDecoded("webp", decoderPool ? "worker" : "inline", started);
                    } catch (workerErr) {
                        // A worker failure must never cost us the tile --
                        // OSD is awaiting this handler, and a rejection here
                        // would leave the tile permanently blank.
                        console.warn("Worker tile decode failed, falling back inline:", workerErr);
                        globalThis.PlexoraPerf?.decodeFallback();
                        started = performance.now();
                        decoded = await decodeWebpInline(responseArray);
                        perfDecoded("webp", "inline", started);
                    }
                    e.tile._array = decoded.array;
                    e.tile._format = "u8";
                } else {
                    // HD (16-bit grayscale PNG) and segmentation tiles.
                    //
                    // The HD path goes to the worker, which inflates with the
                    // browser's native DecompressionStream rather than
                    // UPNG.js/pako. A CPU profile of a 7-channel HD pan put
                    // 81% of ALL time in pako's JS inflate. Segmentation
                    // tiles stay on UPNG here: they are RGBA8 rather than
                    // gray16, and there is only one label layer so the cost
                    // is not multiplied by the channel count.
                    let decoded = null;
                    let started = performance.now();
                    if (decoderPool && tileFormat != 32) {
                        try {
                            decoded = await decoderPool.decode(responseArray, "gray16png");
                            perfDecoded("gray16", "worker", started);
                        } catch (workerErr) {
                            if (!workerErr.unsupported) {
                                console.warn("Worker HD decode failed, falling back to UPNG:", workerErr);
                                globalThis.PlexoraPerf?.decodeFallback();
                            }
                        }
                    }
                    if (decoded) {
                        e.tile._array = decoded.array;
                        e.tile._format = "u16";
                    } else {
                        started = performance.now();
                        const img = window.UPNG.decode(responseArray);
                        perfDecoded("gray16", "inline", started);
                        if (img.ctype == 0 && img.depth == 16) {
                            e.tile._array = img.data.slice(0, 2 * img.width * img.height);
                            e.tile._format = "u16";
                        } else if (img.ctype == 6 && img.depth == 8) {
                            e.tile._array = img.data.slice(0, 4 * img.width * img.height);
                            e.tile._format = "u32";
                        }
                    }
                }
            }
            // No bytes of its own: a pair's twin, or a magnified tile whose
            // request came back empty. Its sibling is decoding the plane.
            if (!e.tile._array) {
                await adoptShared(e.tile);
            }
        } catch (err) {
            console.log("Load Error, Refreshing", err, e.tile.getUrl());
            forceRepaint();
        } finally {
            // In a `finally`, because half the branches above return the
            // moment they have pixels -- a scaled tile borrowed from its
            // neighbour returns before anything else runs, and that plane is
            // as worth sharing as a freshly decoded one.
            shareDecoded(e.tile);
        }
    };

    return handleTileLoaded;
}


if (typeof window !== "undefined") {
    window.PlexoraTileDecode = {
        TileDecoderPool, matchTile, decodeLabelTile, decodeWebpInline, decodeTileInline,
        createTileLoadedHandler, shareDecoded,
    };
}
if (typeof globalThis !== "undefined" && !globalThis.PlexoraTileDecode) {
    globalThis.PlexoraTileDecode = {
        TileDecoderPool, matchTile, decodeLabelTile, decodeWebpInline, decodeTileInline,
        createTileLoadedHandler, shareDecoded,
    };
}
