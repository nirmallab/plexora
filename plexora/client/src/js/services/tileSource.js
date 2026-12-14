/**
 * tileSource.js -- what makes an object one of Plexora's OpenSeadragon tile
 * sources: its pyramid arithmetic, its tile addresses and its cache keys.
 *
 * Every tile source the viewer builds -- a channel, the label mask, a
 * brightfield slide, a registered layer, a layer's ground -- is a plain
 * object carrying these functions, and they run with `this` bound to it: OSD
 * calls `getTileUrl` and `getTileKey` on the source, and the colorize pass,
 * tileDecode.js and labelGpu.js call `toTileLevels` and `toMagnifiedBounds`.
 *
 * Extracted verbatim from viewerManager.js, where they were module-private
 * functions inside the webpack bundle and nothing outside it could reach
 * them. Here they are one module both sides share: ViewerManager builds its
 * sources from it, and a source built elsewhere -- a browser node supplying
 * tiles in a static build of these pages -- carries the same functions, so the
 * shader sees the same addresses, keys and levels whoever served the bytes.
 * No address, key or level changed on the way.
 *
 * An ES module, bundled into vendor_bundle.js through viewerManager.js (which
 * re-exports `tileQuality`) and exposed there as `window.PlexoraTileSource`
 * for scripts outside the bundle (vendor.js): one instance, so the HD flag
 * the toggle writes is the one every address reads.
 */

// Global HD-toggle state, read by getTileUrl() below and written by
// ViewerManager.setHdMode. A plain module-scope flag (not a ViewerManager
// instance field) because getTileUrl runs with `this` bound to the tileSource
// object it's attached to, not the ViewerManager -- this is the one place in
// the tile-loading path that needs the toggle state and can't reach it via
// `this`.
const tileQuality = { hd: false };

/**
 * A 1x1 opaque tile of one colour, as a data url.
 *
 * What a layer's background is made of. It is stretched over the layer's whole
 * footprint by a tile source with exactly one tile, which is why one pixel is
 * enough -- there is nothing in it to interpolate.
 *
 * A data url rather than a route, and one tile rather than a grid, because
 * both halves of that are free: nothing is fetched, nothing is decoded, and
 * OpenSeadragon keys its tile cache on the url, so every layer asking for the
 * same colour shares one record. Memoised for the same reason: `toDataURL` is
 * a PNG encode, and a slider dragged through a colour picker would otherwise
 * run one per frame.
 */
const GROUND_TILES = new Map();
function groundTileUrl(hex) {
    const held = GROUND_TILES.get(hex);
    if (held) return held;
    const canvas = document.createElement("canvas");
    canvas.width = 1;
    canvas.height = 1;
    const context = canvas.getContext("2d");
    context.fillStyle = hex;
    context.fillRect(0, 0, 1, 1);
    const url = canvas.toDataURL("image/png");
    GROUND_TILES.set(hex, url);
    return url;
}

/** The tile key an `imageData` entry's address ends in.
 *
 *  Read off `origSrc` when routing has rewritten `src` to point at a data node:
 *  the two addresses end in the same key, but only while `src` is this
 *  server's. See main.js's applyRouting, which sets both.
 */
function keyOf(channel) {
    const address = channel?.origSrc || channel?.src || "";
    return String(address).replace(/\/+$/, "").split("/").pop();
}

/**
 * @function toIdealTile -- full tile dimension in full image pixels
 * @param fullScale - scale factor to full image
 * @param useY - 0 for x and 1 for y
 * @returns Number
 */
function toIdealTile(fullScale, useY) {
    const { _tileWidth, _tileHeight } = this;
    return [_tileWidth, _tileHeight][useY] * fullScale;
}

/**
 * @function toIdealTile -- clipped tile dimension in full image pixels
 * @param fullScale - scale factor to full image
 * @param v - x or y index of tile
 * @param useY - x=0 and y=1
 * @returns Number
 */
function toRealTile(fullScale, v, useY) {
    const shape = [this.width, this.height][useY];
    const tileShape = this.toIdealTile(fullScale, useY);
    return Math.min(shape - v * tileShape, tileShape);
}

/**
 * @function toTileBoundary -- tile start and size in full image pixels
 * @param fullScale - scale factor to full image
 * @param v - x or y index of tile
 * @param useY - x=0 and y=1
 * @typedef {object} Bound
 * @property {number} start - full image pixel start of tile
 * @property {number} size - full image pixel size of tile
 * @returns Bound
 */
function toTileBoundary(fullScale, v, useY) {
    const start = v * this.toIdealTile(fullScale, useY);
    const size = this.toRealTile(fullScale, v, useY);
    return { start, size };
}

/**
 * @function toMagnifiedBounds -- return bounds of magnified tile
 * @param _level - openseadragon tile level
 * @param _x - openseadragon tile x index
 * @param _y - openseadragon tile y index
 * @typedef {object} Bounds
 * @property {Array} x - start and end image x-coordinates
 * @property {Array} y - start and end image y-coordinates
 * @returns Bounds
 */
function toMagnifiedBounds(_level, _x, _y) {
    const tl = this.toTileLevels(_level, _x, _y);
    if (tl.relativeImageScale >= 1) {
        return { x: [0, 1], y: [0, 1] };
    }
    const ownScale = tl.outputFullScale;
    const parentScale = tl.inputFullScale;
    const [x, y] = [tl.outputTile.x, tl.outputTile.y].map((parentOffset, i) => {
        const hd = this.toTileBoundary(ownScale, [_x, _y][i], i);
        const sd = this.toTileBoundary(parentScale, parentOffset, i);
        const start = (hd.start - sd.start) / sd.size;
        const end = start + hd.size / sd.size;
        return [
            [start, end],
            [1 - end, 1 - start],
        ][i];
    });
    return { x, y };
}

/**
 * @function toTileLevels -- measure scaled/non-scaled tile details
 * @param level - openseadragon tile level
 * @param x - openseadragon tile x index
 * @param y - openseadragon tile y index
 * @typedef {object} TileLevels
 * @property {number} inputFullScale - full scale of source tile
 * @property {number} outputFullScale - full scale of renedered tile
 * @property {number} relativeImageScale - scale relative to image pixels
 * @property {object} inputTile - level, x, and y of source tile
 * @property {object} outputTile - level, x, and y of rendered tile
 * @returns TileLevels
 */
function toTileLevels(level, x, y) {
    const { extraZoomLevels } = this;
    const flipped = this.maxLevel - level;
    const relativeLevel = flipped - extraZoomLevels;
    const sourceLevel = Math.max(relativeLevel, 0);
    const extraZoom = sourceLevel - relativeLevel;
    const inputTile = {
        x: Math.floor(x / 2 ** extraZoom),
        y: Math.floor(y / 2 ** extraZoom),
        level: sourceLevel,
    };
    const outputTile = {
        ...inputTile,
        level: level - extraZoom,
    };
    return {
        inputFullScale: 2 ** (flipped + extraZoom),
        relativeImageScale: 2 ** relativeLevel,
        outputFullScale: 2 ** flipped,
        inputTile,
        outputTile,
    };
}

/**
 * @function getTileUrl -- return url for tile
 * @param level - openseadragon tile level
 * @param x - openseadragon tile x index
 * @param y - openseadragon tile y index
 * @returns string
 */
function getTileUrl(level, x, y) {
    const s = this.toTileLevels(level, x, y).inputTile;
    // Segmentation (tileFormat 32) always ignores the HD toggle -- it has
    // its own fixed encoding regardless -- so its URL (and OSD's URL-keyed
    // tile cache) never churns when HD is flipped.
    //
    // PINNED ON THE SOURCE, falling back to the live flag for a source built
    // without one (the label layer, a plugin's own tiled layer). Reading the
    // global here moved every item's address space the instant the toggle
    // flipped, which was only ever safe because the flip tore every item down
    // in the same tick. It stopped being safe the moment the outgoing items
    // have to keep drawing until their replacements are ready (see
    // `handOverWhenReady`): an outgoing item would fetch the INCOMING quality
    // for any tile the user panned onto mid-swap, so the picture being held up
    // would be quietly rebuilt at the very quality it was there to cover for.
    const hd = this.tileFormat !== 32 && (this.hd ?? tileQuality.hd) ? "q=hd" : "";
    // Empty for a tile this server serves, which is every tile of an ordinary
    // project. A tile fetched straight from a data node carries its token and
    // the project's tile grid -- see services/resourceRouting.js. Joined with
    // `&` rather than concatenated blindly: the HD flag used to be written as
    // a bare "?q=hd", which is a second "?" the moment anything else is there.
    // A label tile's version. Tiles are cached by the browser for a year, and
    // a mask served before it was converted -- or by a server that drew every
    // level at full resolution -- is a different picture at the same address.
    // The server ignores the parameter; changing it is what changes the URL.
    const version = this.tileFormat === 32 && this.labelVersion
        ? `v=${encodeURIComponent(this.labelVersion)}` : "";
    // A plane, projection or section of a volume, pinned on the source like
    // `hd`. A 2-D mask is the same picture on every plane and names none; a
    // 3-D label volume names the plane its labels are read from (`labelView`).
    const viewToken = this.tileFormat === 32 ? this.labelView : this.view;
    const view = viewToken ? `view=${encodeURIComponent(viewToken)}` : "";
    // The window a volume's 8-bit tile is quantized with, pinned like the
    // view (services/volumeWindows.js): a provisional window's bytes and the
    // exact window's never share an address.
    const window = this.tileFormat !== 32 && !hd && viewToken && this.windowStamp
        ? `w=${this.windowStamp}` : "";
    const query = [hd, this.srcQuery || "", version, view, window].filter(Boolean).join("&");
    const suffix = query ? `?${query}` : "";
    return `${this.src}${s.level}/${s.x}_${s.y}.png${suffix}`;
}

/**
 * Mask pixels per image pixel for `config`: 1, or the power of two the server
 * drew a polygon mask at (`segmentationScale`). Anything else is read as 1 --
 * a tile source sized by a non-power-of-two would ask for levels that do not
 * exist.
 */
function maskScale(config) {
    const scale = Number(config?.segmentationScale) || 1;
    return scale >= 1 && Number.isInteger(Math.log2(scale)) ? scale : 1;
}

//: Bumped when label tiles already in browsers' caches must not be reused.
//: 2: single-level masks used to be served at full resolution at every level.
//: 3: an id's high byte (alpha) used to be dropped, so ids from 2^24 aliased.
const LABEL_TILE_REVISION = "3";

/**
 * @function getTileKey -- return string key for tile
 * @param level - openseadragon tile level
 * @param x - openseadragon tile x index
 * @param y - openseadragon tile y index
 * @returns string
 */
function getTileKey(level, x, y) {
    const { srcIdx, tileFormat } = this;
    const levels = this.toTileLevels(level, x, y);
    const s = levels.inputTile;
    // The view is part of the key (glInit.js caches GPU textures on it): plane
    // 13 of a channel must never bind plane 12's texture. Absent for a planar
    // image, so its keys are what they always were.
    const token = tileFormat === 32 ? this.labelView : this.view;
    const view = token ? `-${token}` : "";
    const window = tileFormat !== 32 && token && this.windowStamp && !this.hd
        ? `-w${this.windowStamp}` : "";
    // A label tile past full resolution draws ITS part of the decoded tile it
    // addresses (toLabelCrop), so it needs a canvas of its own: OSD gives every
    // tile with one key one cache record, and one canvas to draw in. Its ids
    // are still the parent's -- tileDecode.js borrows them, nothing is decoded
    // twice -- and the request is shared with the parent's (same url).
    const magnified = tileFormat === 32 && levels.relativeImageScale < 1
        ? `-m${level}-${x}-${y}` : "";
    return `${tileFormat}-${srcIdx}${view}${window}-${s.level}-${s.x}-${s.y}${magnified}`;
}

//: Levels the label layer has past the image's own finest
//: (viewerManager.labelTileSource): up to 16 output pixels a label pixel, which
//: covers the viewer's zoom ceiling (maxZoomPixelRatio 15).
const LABEL_EXTRA_LEVELS = 4;

/** How many extra levels a label source with these tiles can have: each
 *  magnified tile must start on a whole label pixel, so 2^n divides the tile. */
function labelExtraLevels(tileWidth, tileHeight) {
    // `?labelExtraLevels=0` (or a smaller number) for a side-by-side with the
    // stretched tiles, as `?labelRenderer=cpu` is for the CPU path.
    let most = LABEL_EXTRA_LEVELS;
    try {
        const asked = new URLSearchParams(window.location.search).get("labelExtraLevels");
        if (asked !== null && Number.isInteger(Number(asked))) {
            most = Math.max(0, Math.min(LABEL_EXTRA_LEVELS, Number(asked)));
        }
    } catch (e) { /* no window */ }
    let n = 0;
    while (n < most && tileWidth % 2 ** (n + 1) === 0 && tileHeight % 2 ** (n + 1) === 0) {
        n += 1;
    }
    return n;
}

/**
 * @function toLabelCrop -- the part of its decoded parent a label tile past
 * full resolution shows, or null at full resolution and coarser.
 * @param level, x, y - openseadragon tile address
 * @param width, height - the decoded parent tile, in label pixels
 * @returns {{x, y, width, height, mag}|null} label pixels of the parent, and
 *   output pixels per label pixel (the output is width*mag x height*mag)
 */
function toLabelCrop(level, x, y, width, height) {
    const tl = this.toTileLevels(level, x, y);
    if (tl.relativeImageScale >= 1) return null;
    const mag = Math.round(1 / tl.relativeImageScale);
    const spanX = (this._tileWidth || this.tileWidth) / mag;
    const spanY = (this._tileHeight || this.tileHeight) / mag;
    const cropX = (x - tl.inputTile.x * mag) * spanX;
    const cropY = (y - tl.inputTile.y * mag) * spanY;
    const cropWidth = Math.min(spanX, width - cropX);
    const cropHeight = Math.min(spanY, height - cropY);
    if (!(cropWidth > 0 && cropHeight > 0)) return null;
    return { x: cropX, y: cropY, width: cropWidth, height: cropHeight, mag };
}

/**
 * @function labelTileHashKey -- OpenSeadragon's cache key for a label tile.
 *
 * OSD keys its tile cache on the url (TileSource.getTileHashKey), and every
 * tile with one key shares one cache record -- and one canvas to draw in. A
 * label tile past full resolution addresses the full-resolution tile it sits
 * in, so without this all of them would draw into that tile's canvas, each over
 * the last. The url is unchanged, so the fetch is still shared.
 */
function labelTileHashKey(level, x, y, url, ajaxHeaders, postData) {
    const OSD = typeof window !== "undefined" ? window.OpenSeadragon : null;
    const base = OSD?.TileSource?.prototype?.getTileHashKey
        ? OSD.TileSource.prototype.getTileHashKey.call(this, level, x, y, url, ajaxHeaders, postData)
        : String(url);
    return this.toTileLevels(level, x, y).relativeImageScale < 1 ? `${base}#m${level}-${x}-${y}` : base;
}

/**
 * Two rules OpenSeadragon needs for a label layer with levels past the image's
 * (a source carrying `plexoraContentScale`, 2^extra levels). Installed once, on
 * TiledImage's prototype; every other item is untouched.
 *
 * - Its content size is its pixels WITHOUT the extra levels. OSD sets the zoom
 *   ceiling from the finest item, and extra levels must not let the view zoom
 *   16 times further than the image allows.
 * - A level past full resolution is drawn only where its pixels cover a whole
 *   screen point (OSD's minPixelRatio is half a device pixel). With OSD's rule
 *   the extra levels would be drawn already at 1:1 -- on a 2x display the 4x
 *   level, sixteen times the tiles that view draws without them. With this one
 *   a finer level comes in only once its tiles are at least as large on screen
 *   as a full-resolution tile at 1:1, so the layer never has more tiles on
 *   screen than it has at 1:1. Where full resolution is drawn smaller than a
 *   point nothing changes.
 */
function installLabelLevelRules(OSD) {
    const proto = OSD?.TiledImage?.prototype;
    if (!proto || proto._plexoraLabelLevels) return;
    proto._plexoraLabelLevels = true;
    const contentSize = proto.getContentSize;
    proto.getContentSize = function () {
        const size = contentSize.call(this);
        const scale = this.source?.plexoraContentScale || 1;
        return scale === 1 ? size : new OSD.Point(size.x / scale, size.y / scale);
    };
    Object.defineProperty(proto, "minPixelRatio", {
        configurable: true,
        get() {
            const base = this._plexoraMinPixelRatio;
            const scale = this.source?.plexoraContentScale || 1;
            if (scale === 1 || !this.viewport || !this._scaleSpring) return base;
            // How large a full-resolution label pixel is on screen now, in
            // OSD's own units (device pixels, as _updateLevelsForViewport
            // measures every level).
            const fullLevel = this.source.maxLevel - Math.round(Math.log2(scale));
            const full = this.viewport.deltaPixelsFromPointsNoRotate(
                this.source.getPixelRatio(fullLevel), true).x * this._scaleSpring.current.value;
            if (!(full >= base)) return base;
            // A level past full resolution only once its pixels are a whole
            // screen point (one CSS pixel, devicePixelRatio device pixels), and
            // never while full resolution is still smaller than that: then the
            // finest level drawn is the full-resolution one, as before.
            const point = OSD.pixelDensityRatio || 1;
            return Math.max(base, Math.min(point, full * 0.999));
        },
        set(value) {
            this._plexoraMinPixelRatio = value;
        },
    });
}

/**
 * @function getImagePixel -- return image pixel for screen position
 * @param tiledImage - openseadragon tiled image
 * @param position - screen position
 * @returns array
 */
function getImagePixel(tiledImage, position) {
    const tileScale = 2 ** this.extraZoomLevels;
    // Through the view transform when there is one: OSD's pointFromPixel
    // undoes a rotation but not a flip (services/viewTransform.js). Read off
    // window lazily, because this module is webpacked and that one is not.
    const transform = typeof window !== "undefined" ? window.PlexoraViewTransform : null;
    const frac = transform && tiledImage.viewer
        ? transform.pointFromPixel(tiledImage.viewer, position)
        : tiledImage.viewport.pointFromPixel(position);
    const zoomed = tiledImage.viewportToImageCoordinates(frac);
    return [zoomed.x, zoomed.y].map((v) => v / tileScale);
}

export {
    tileQuality, groundTileUrl, keyOf, toIdealTile, toRealTile, toTileBoundary,
    toMagnifiedBounds, toTileLevels, getTileUrl, maskScale, LABEL_TILE_REVISION,
    getTileKey, getImagePixel, labelExtraLevels, toLabelCrop, installLabelLevelRules,
    labelTileHashKey,
};
