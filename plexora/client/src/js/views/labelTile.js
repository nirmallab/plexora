/**
 * renderLabelTile -- one decoded segmentation tile, one cell layer, one canvas.
 *
 * Extracted verbatim from imageViewer.js, where it lived as a closure inside the
 * constructor. Nothing about what it draws changed in the move; the one closed-over
 * value it read off `this` (the datasource's segmentationMode) is now the last
 * argument, which is also what makes it testable without building a viewer.
 *
 * The label layer is NOT drawn by the WebGL shader. handleTileLoaded runs every
 * label tile through here once per drawn layer into tile._layerContexts, and the
 * tile-drawing handler blits those canvases in stack order -- so this is the only
 * place cell boundaries are derived for a datasource storing filled labels
 * (segmentationMode === "filled"), and the only place per-cell colour reaches the
 * mask.
 *
 * `layer` is one entry of the cell-layer registry, or coreLayerView() when no
 * plugin has registered one -- it carries the gate, the colours and the mode this
 * pass draws with. Passed in rather than read off a viewer because several layers
 * are rendered from the SAME decoded tile, once each, and they must not see each
 * other's state.
 *
 * Also the REFERENCE for the GPU cell layer (views/labelGpu.js and
 * shaders/label.frag.glsl), which draws the same pixels on the GPU: the fill
 * weight and the alpha tables it uses are computed here, by the same
 * expressions, so the two cannot round differently.
 *
 * Served as a classic script (see base.html) and must load BEFORE imageViewer.js.
 */

//: Outlines stop being readable once most of a cell is outline: at 8 px across
//: 44% of its pixels are boundary, at 4 px 75%, and a whole-slide view of a
//: Visium HD run is a carpet of nothing else. Measured per tile, as the share
//: of labelled pixels on a boundary -- which, because OSD picks the level
//: whose pixels are about the screen's, is how small the cells are ON SCREEN.
//: Up to OUTLINE_READABLE the tile is outlines; from OUTLINE_UNREADABLE it is
//: each cell's colour as a translucent fill; between, the one fades into the
//: other, so neighbouring tiles of different density do not meet at a seam.
const OUTLINE_READABLE = 0.5;
const OUTLINE_UNREADABLE = 0.75;
//: The fill's share of the layer's alpha. A tint over the tissue, not paint
//: on it: the morphology is what the cells are being looked at against.
const SMALL_CELL_TINT = 0.45;
//: A cell QC says cannot be called for a gated marker (a gate mask's 2):
//: neither positive nor negative, so grey -- #7a7a7a, the grey
//: agent/render.py draws QC's left-out cells in -- at the plain layer's alpha.
const NOT_CALLED_RGB = [122, 122, 122];

/** Eight-neighbour boundary test on unpacked ids; the tile's own border counts
 *  as "same" (see the comment at the call site in renderLabelTile). */
function isBoundary(ids, p, width, height) {
    const cellId = ids[p];
    const x = p % width;
    const y = (p - x) / width;
    const up = y > 0;
    const down = y < height - 1;
    const left = x > 0;
    const right = x < width - 1;
    return (left && ids[p - 1] !== cellId)
        || (right && ids[p + 1] !== cellId)
        || (up && ids[p - width] !== cellId)
        || (down && ids[p + width] !== cellId)
        || (up && left && ids[p - width - 1] !== cellId)
        || (up && right && ids[p - width + 1] !== cellId)
        || (down && left && ids[p + width - 1] !== cellId)
        || (down && right && ids[p + width + 1] !== cellId);
}

/** How far this tile has gone from outlines (0) to fill (1): the share of its
 *  labelled pixels on a boundary, mapped between the two thresholds. Every
 *  cell counts, drawn or not -- the question is how small cells are here, and
 *  hiding most of a legend does not make them bigger. Sampled on every other
 *  row and column, a quarter of the work for the same answer. */
function smallCellWeight(ids, width, height) {
    let labelled = 0;
    let boundary = 0;
    for (let y = 0; y < height; y += 2) {
        for (let x = 0; x < width; x += 2) {
            const p = y * width + x;
            if (!ids[p]) continue;
            labelled += 1;
            if (isBoundary(ids, p, width, height)) boundary += 1;
        }
    }
    if (!labelled) return 0;
    const share = boundary / labelled;
    const t = (share - OUTLINE_READABLE) / (OUTLINE_UNREADABLE - OUTLINE_READABLE);
    return Math.min(1, Math.max(0, t));
}

/** The tile's ids as a Uint32Array, without a copy when the bytes allow it.
 *  Same values as the byte arithmetic in renderLabelTile (little-endian). */
function labelIds(tileArray, width, height) {
    const n = width * height;
    if (tileArray.byteOffset % 4 === 0 && tileArray.buffer.byteLength >= tileArray.byteOffset + n * 4) {
        return new Uint32Array(tileArray.buffer, tileArray.byteOffset, n);
    }
    const ids = new Uint32Array(n);
    for (let p = 0; p < n; p += 1) {
        const i = p * 4;
        ids[p] = tileArray[i] + tileArray[i + 1] * 256 + tileArray[i + 2] * 65536
            + tileArray[i + 3] * 16777216;
    }
    return ids;
}

/** smallCellWeight for a decoded tile: what renderLabelTile computes as `fill`
 *  when it derives outlines. The GPU path computes it once per tile, at decode. */
function fillWeightOf(tileArray, width, height) {
    return smallCellWeight(labelIds(tileArray, width, height), width, height);
}

/**
 * The derived-outline alpha rules as two 256-entry tables, for one fill weight:
 * row 0 is the interior tint, row 1 the boundary. Exactly the expressions in
 * renderLabelTile's inner loop -- JavaScript's Math.round, so a tie such as
 * 49.5 rounds the way the CPU path rounds it. The shader only looks these up.
 */
function alphaTables(fill) {
    const out = new Uint8Array(512);
    for (let alpha = 0; alpha < 256; alpha += 1) {
        const tint = fill ? Math.round(alpha * SMALL_CELL_TINT * fill) : 0;
        out[alpha] = tint;
        out[256 + alpha] = fill ? Math.max(tint, Math.round(alpha * (1 - fill))) : alpha;
    }
    return out;
}

function renderLabelTile(tileArray, width, height, layer, segmentationMode, crop = null) {
    if (crop && crop.mag > 1) {
        return renderMagnifiedLabelTile(tileArray, width, height, layer, segmentationMode, crop);
    }
    const allowedIds = layer.filterIds;
    // A gate evaluated in the browser (ImageViewer.updateSegmentationFilter):
    // one byte per cell id, 1 = passes, 2 = not called (QC), drawn grey. Ids
    // past its end are not in the table and do not pass, the same as a cell
    // missing from filterIds. With neither, `tableMask` (Settings > General, "only cells in the table"): the
    // cells with a row in the project's table, so a mask cell no table row describes is not drawn.
    const gateMask = layer.gateMask || (allowedIds ? null : layer.tableMask) || null;
    // Per-cell colour from the plugin owning this layer, or null for the
    // plain white layer this has always drawn. Read once per tile rather
    // than per pixel, and destructured so the inner loop does no
    // property lookups at all.
    const lut = layer.lut;
    const lutColors = lut?.colors || null;
    const lutMaxId = lutColors ? lut.maxId : 0;
    const lutMap = lutColors ? null : (lut?.map || null);
    // Filled draws the whole cell rather than its boundary. Only
    // possible where the labels are stored whole -- a pyramid that was
    // pre-reduced to outlines has no interior pixels to paint, so there
    // is nothing to fill and asking for it changes nothing.
    const fillMode = layer.mode === "filled"
        && segmentationMode === "filled";
    // Datasources imported with "Outline cells while viewing" store the
    // labels whole rather than pre-reduced to boundaries (config
    // segmentationMode = "filled"), so the boundary is derived here --
    // once per tile at load, not per frame. Everything else arrives
    // already reduced, where every labelled pixel *is* an outline.
    // Filled skips the derivation entirely, which is also the cheaper
    // path: no neighbour unpacking and no eight-way test per pixel.
    const deriveOutlines = segmentationMode === "filled" && !fillMode;
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    const imageData = context.createImageData(width, height);
    const output = imageData.data;

    // Unpacked up front so the neighbour lookups below are plain array
    // reads instead of re-decoding four bytes per tap.
    let ids = null;
    if (deriveOutlines) {
        ids = new Uint32Array(width * height);
        for (let p = 0; p < ids.length; p += 1) {
            const i = p * 4;
            ids[p] = tileArray[i]
                + tileArray[i + 1] * 256
                + tileArray[i + 2] * 65536
                + tileArray[i + 3] * 16777216;
        }
    }
    // 0 where the cells are big enough to outline, 1 where they are a few
    // screen pixels and only a fill can say anything -- see OUTLINE_READABLE.
    const fill = ids ? smallCellWeight(ids, width, height) : 0;

    for (let i = 0; i < tileArray.length; i += 4) {
        const cellId = ids
            ? ids[i >> 2]
            : tileArray[i]
                + tileArray[i + 1] * 256
                + tileArray[i + 2] * 65536
                + tileArray[i + 3] * 16777216;
        if (!cellId || (allowedIds && !allowedIds.has(cellId))
            || (gateMask && !gateMask[cellId])) continue;
        // White at the layer's long-standing alpha unless a plugin says
        // otherwise. Looked up BEFORE the boundary derivation below: a
        // hidden category or a cell with no value is skipped here, so it
        // never pays for the eight-neighbour test -- which is what makes
        // hiding most of a legend faster to draw, not slower.
        let red = 255;
        let green = 255;
        let blue = 255;
        let alpha = 220;
        if (gateMask && gateMask[cellId] === 2) {
            // Not called: grey whatever the colour table says, so a hidden
            // category does not hide it either -- the shader's NOT_CALLED.
            [red, green, blue] = NOT_CALLED_RGB;
        } else if (lutColors) {
            // Above maxId means the LUT simply does not describe this
            // cell -- a segmentation object with no row in the table.
            // Transparent, like every other kind of no-value.
            if (cellId > lutMaxId) continue;
            const offset = cellId * 4;
            alpha = lutColors[offset + 3];
            if (!alpha) continue;
            red = lutColors[offset];
            green = lutColors[offset + 1];
            blue = lutColors[offset + 2];
        } else if (lutMap) {
            const entry = lutMap.get(cellId);
            if (!entry || !entry[3]) continue;
            [red, green, blue, alpha] = entry;
        }
        if (ids) {
            const p = i >> 2;
            // Eight-neighbour, matching the "exact" method the offline
            // pyramid writer uses (segmentation_pyramid.py). Four-
            // neighbour leaves cells that meet only corner-to-corner
            // sharing an unbroken block of white, which reads as one
            // large cell; measured against a precomputed pyramid of the
            // same mask it also drew ~28% fewer boundary pixels overall.
            //
            // Compared against raw ids, not the gated subset: a cell's
            // edge against a filtered-out neighbour is still its edge.
            // A tile's own border counts as "same" rather than as a
            // boundary -- treating it as one would draw a bright grid
            // along every tile seam. The cost is that a real boundary
            // landing exactly on a seam loses that pixel; a cell simply
            // continuing across the seam stays correct, which is the
            // overwhelmingly common case.
            const tint = fill ? Math.round(alpha * SMALL_CELL_TINT * fill) : 0;
            if (!isBoundary(ids, p, width, height)) {
                if (!tint) continue;
                alpha = tint;
            } else if (fill) {
                // The outline fades out as the fill fades in, and never
                // draws fainter than the fill it sits on.
                alpha = Math.max(tint, Math.round(alpha * (1 - fill)));
            }
            if (!alpha) continue;
        }
        output[i] = red;
        output[i + 1] = green;
        output[i + 2] = blue;
        output[i + 3] = alpha;
    }
    context.putImageData(imageData, 0, 0);
    return context;
}

/**
 * A label tile past full resolution: `crop` ({x, y, width, height, mag}) is the
 * part of the decoded tile (`width` x `height` label pixels) this tile shows,
 * drawn `mag` output pixels per label pixel.
 *
 * WHY. Past full resolution the viewer used to stretch the finest tile, so an
 * outline -- one label pixel on each side of a border -- grew with the zoom: at
 * 14 screen pixels per label pixel it was a 28-pixel bar. The label layer now
 * has levels of its own past the image's (viewerManager.labelTileSource), each
 * drawn at its own resolution, and the outline is the ONE output pixel on each
 * side of a border: the same two pixels it is at full resolution, at any zoom.
 *
 * The same cells, colours, gate and modes as renderLabelTile, and the same
 * eight-neighbour test, asked per output pixel: an output pixel is boundary when
 * it touches its label pixel's side (or corner) and the label pixel across that
 * side (or corner) is another id. At mag 1 every output pixel touches every
 * side, which is renderLabelTile's test exactly. A neighbour outside the decoded
 * tile counts as the same id, as it does there. No small-cell fill: a tile is
 * magnified only where the cells are many screen pixels across.
 *
 * Cost: one pass over the crop's label pixels, each writing its mag x mag block;
 * the output is never larger than a tile, so a magnified tile costs what a tile
 * at full resolution does.
 */
function renderMagnifiedLabelTile(tileArray, width, height, layer, segmentationMode, crop) {
    const { mag } = crop;
    const outWidth = crop.width * mag;
    const outHeight = crop.height * mag;
    const canvas = document.createElement("canvas");
    canvas.width = outWidth;
    canvas.height = outHeight;
    const context = canvas.getContext("2d");
    const imageData = context.createImageData(outWidth, outHeight);
    const output = imageData.data;
    const fillMode = layer.mode === "filled" && segmentationMode === "filled";
    const deriveOutlines = segmentationMode === "filled" && !fillMode;
    const ids = labelIds(tileArray, width, height);
    const last = mag - 1;
    const same = (x, y, cellId) => x < 0 || y < 0 || x >= width || y >= height
        || ids[y * width + x] === cellId;
    // Neighbouring pixels are mostly one cell: its colour is looked up once a run.
    let lastId = -1;
    let colour = null;
    for (let cy = 0; cy < crop.height; cy += 1) {
        const y = crop.y + cy;
        for (let cx = 0; cx < crop.width; cx += 1) {
            const x = crop.x + cx;
            const cellId = ids[y * width + x];
            if (cellId !== lastId) {
                lastId = cellId;
                colour = cellColour(layer, cellId);
            }
            if (!colour) continue;
            const [red, green, blue, alpha] = colour;
            // Which sides and corners of this label pixel face another id.
            let left = false, right = false, up = false, down = false;
            let upLeft = false, upRight = false, downLeft = false, downRight = false;
            if (deriveOutlines) {
                left = !same(x - 1, y, cellId);
                right = !same(x + 1, y, cellId);
                up = !same(x, y - 1, cellId);
                down = !same(x, y + 1, cellId);
                upLeft = !same(x - 1, y - 1, cellId);
                upRight = !same(x + 1, y - 1, cellId);
                downLeft = !same(x - 1, y + 1, cellId);
                downRight = !same(x + 1, y + 1, cellId);
                if (!(left || right || up || down || upLeft || upRight || downLeft || downRight)) continue;
            }
            for (let sy = 0; sy < mag; sy += 1) {
                const top = sy === 0;
                const bottom = sy === last;
                let o = ((cy * mag + sy) * outWidth + cx * mag) * 4;
                for (let sx = 0; sx < mag; sx += 1, o += 4) {
                    if (deriveOutlines) {
                        const l = sx === 0;
                        const r = sx === last;
                        if (!((l && left) || (r && right) || (top && up) || (bottom && down)
                            || (top && l && upLeft) || (top && r && upRight)
                            || (bottom && l && downLeft) || (bottom && r && downRight))) continue;
                    }
                    output[o] = red;
                    output[o + 1] = green;
                    output[o + 2] = blue;
                    output[o + 3] = alpha;
                }
            }
        }
    }
    context.putImageData(imageData, 0, 0);
    return context;
}

/**
 * One cell's colour under `layer`, by renderLabelTile's own rule -- `[r, g,
 * b, a]`, or null when the layer does not draw the cell (no id, filtered out,
 * outside the gate, no colour). For what draws a cell somewhere other than a
 * label tile: a 3-D mask's cells where the XZ / YZ section panes cut them
 * (sectionCells.js), which must agree with the plane's outlines cell for cell.
 */
function cellColour(layer, cellId) {
    if (!cellId || (layer.filterIds && !layer.filterIds.has(cellId))) return null;
    const gateMask = layer.gateMask || (layer.filterIds ? null : layer.tableMask) || null;
    if (gateMask && !gateMask[cellId]) return null;
    if (gateMask && gateMask[cellId] === 2) return [...NOT_CALLED_RGB, 220];
    const lut = layer.lut;
    if (lut?.colors) {
        if (cellId > lut.maxId) return null;
        const offset = cellId * 4;
        const alpha = lut.colors[offset + 3];
        return alpha ? [lut.colors[offset], lut.colors[offset + 1], lut.colors[offset + 2], alpha]
            : null;
    }
    if (lut?.map) {
        const entry = lut.map.get(cellId);
        return entry && entry[3] ? [...entry] : null;
    }
    return [255, 255, 255, 220];
}

// Classic script, like every other file under client/src/js served straight to
// the page. The module shape is for the node probes, which load this file into a
// vm context and read the global back out.
const PLEXORA_LABEL_TILE = {
    renderLabelTile, renderMagnifiedLabelTile, isBoundary, smallCellWeight, fillWeightOf,
    alphaTables, labelIds, cellColour,
    NOT_CALLED_RGB,
};
if (typeof window !== "undefined") {
    window.PlexoraLabelTile = PLEXORA_LABEL_TILE;
}
if (typeof globalThis !== "undefined" && !globalThis.PlexoraLabelTile) {
    globalThis.PlexoraLabelTile = PLEXORA_LABEL_TILE;
}
