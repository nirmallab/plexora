/**
 * The per-tile colorize pass: one decoded tile plus one channel's colour and
 * range, through the fragment shader and onto the tile's own 2D context.
 *
 * Extracted verbatim from imageViewer.js, where both functions lived as closures
 * in the constructor. What each drew is unchanged; the values they read off `this`
 * are now named dependencies.
 *
 * `tileDrawingCustom` is deliberately NOT async here, though it was in its old
 * home. It never awaited anything -- it only worked at all because it ran to
 * completion synchronously, and OSD raises `tile-drawing` with raiseEvent (which
 * ignores the return value) rather than raiseEventAwaiting. Declaring it sync
 * states that requirement instead of hiding it behind a promise nobody waits for.
 *
 * Served as a classic script (see base.html) and must load BEFORE imageViewer.js.
 */

/**
 * Ready this tile's own canvas for a fresh colorization.
 *
 * Transparent when the tile's alpha is going to carry coverage, black when it
 * is not. Black is OPAQUE, and that is the whole of the difference: a tile
 * that has been filled black covers everything beneath it, so it can only be
 * the bottom of the picture. A tile that has been cleared can be composited
 * over something.
 */
function clearOrBlack(rendered, alphaMode, w, h) {
    if (alphaMode === 1) {
        rendered.clearRect(0, 0, w, h);
        return;
    }
    rendered.fillStyle = "black";
    rendered.fillRect(0, 0, w, h);
}

/**
 * @param renderer             - the GLRenderer from createGLRenderer
 * @param floatRange           - numericData.floatRange, the fallback channel range
 * @param findCurrentChannel   - ImageViewer.findCurrentChannel, bound
 * @param selectCenterProps    - ImageViewer.selectCenterProps, bound
 * @param labelOutlinesEnabled - () => whether the mask is being drawn at all
 * @param modeFlags            - () => ImageViewer.modeFlags
 * @param maskDrawList         - () => the cell layers to blit, bottom of the stack
 *                               first. BLIT ORDER IS Z-ORDER; see maskDrawList.
 * @param labelGpu             - the GPU cell layer (labelGpu.js), or null
 * @param labelGpuMode         - () => whether label tiles are drawn by labelGpu
 *                               now (ImageViewer.labelGpuMode)
 * @param segmentationMode     - () => the datasource's segmentationMode
 * @param itemRange            - (channel, source) => the channel's range in the
 *                               units of THIS item's pixels (ImageViewer.itemRange);
 *                               the channel's own range when absent
 * @param itemCofactor         - (channel, source) => the channel's asinh cofactor
 *                               in the same units (ImageViewer.itemCofactor); 0,
 *                               or absent, draws linear
 */
function createTileDrawing({
    renderer,
    floatRange,
    findCurrentChannel,
    itemRange = null,
    itemCofactor = null,
    selectCenterProps,
    labelOutlinesEnabled,
    modeFlags,
    maskDrawList,
    labelGpu = null,
    labelGpuMode = () => false,
    segmentationMode = () => undefined,
}) {
    // Whether the renderer's context cannot draw: lost, or restored without
    // its program yet (glInit.js keeps `contextLost` up until it is rebuilt).
    const glDown = () => Boolean(renderer.contextLost || renderer.gl?.isContextLost?.());

    // Default tile-drawing behavior, invoked as the "callback" from the
    // custom handler below.
    function tileDrawingDefault(e) {
        var w = e.rendered.canvas.width;
        var h = e.rendered.canvas.height;
        var gl_w = renderer.width;
        var gl_h = renderer.height;

        // Render a webGL canvas to an input canvas
        var output = renderer.loadArray(e, w, h);
        e.rendered.drawImage(output, 0, 0, gl_w, gl_h, 0, 0, w, h);
    }

    // Custom tile-drawing handler
    const tileDrawingCustom = (callback, e) => {
        // Read parameters from each tile
        const { source } = e.tiledImage;
        const { tileFormat } = source;

        // A brightfield tile is already the picture. `e.rendered` holds
        // the decoded RGB OSD loaded, and OSD blits it the moment this
        // handler returns -- so doing nothing here is what draws it. The
        // GL pass below exists to turn a grey plane into a coloured one,
        // which is the opposite of what this image needs.
        if (tileFormat === RGB_TILE_FORMAT) return;

        // A label tile past full resolution (viewerManager.labelTileSource's
        // extra levels) draws its part of the full-resolution tile, larger:
        // its canvas, which OSD made from that tile's PNG, takes the output's
        // size. One without its crop yet draws nothing rather than the whole
        // parent squeezed into its square.
        if (tileFormat == 32 && source.toLabelCrop) {
            const crop = e.tile._labelCrop;
            if (crop) {
                const cw = crop.width * crop.mag;
                const ch = crop.height * crop.mag;
                if (e.rendered.canvas.width !== cw || e.rendered.canvas.height !== ch) {
                    e.rendered.canvas.width = cw;
                    e.rendered.canvas.height = ch;
                    e.rendered._plexoraSig = null;
                }
            } else if (source.toTileLevels(e.tile.level, e.tile.x, e.tile.y).relativeImageScale < 1) {
                e.rendered.clearRect(0, 0, e.rendered.canvas.width, e.rendered.canvas.height);
                e.rendered._plexoraSig = null;
                return;
            }
        }

        const w = e.rendered.canvas.width;
        const h = e.rendered.canvas.height;

        if (tileFormat != 32) {
            // TWO WORLD ITEMS, ONE TILE. A registered layer's channel is
            // blitted twice -- once to take the base away in proportion to
            // its coverage, once to add its colour (see LayerChannelSet) --
            // and both items address the same url, so OpenSeadragon gives
            // them one shared cache record and raises `tile-loaded` with a
            // request for only the first of them. The second's Tile object
            // therefore never gets the decoded plane hung on it by
            // tileDecode.js, and without this it would draw nothing and blank
            // the canvas its twin just filled. The pixels belong to the cache
            // record rather than to either Tile, which is where tileDecode
            // leaves a copy.
            if (!e.tile._array) {
                const shared = e.tile.getCache?.(e.tile.cacheKey);
                if (shared?._plexoraArray) {
                    e.tile._array = shared._plexoraArray;
                    e.tile._format = shared._plexoraFormat;
                }
            }

            // WHICH CHANNEL'S COLOUR AND WINDOW THIS TILE IS DRAWN WITH, and
            // there are two kinds of answer.
            //
            // A REGISTERED LAYER carries its own record on the tile source
            // (`LayerChannelSet` in viewerManager.js owns it and mutates it in
            // place, so a colour or slider change is a repaint rather than a
            // refetch). It is not in `config.imageData` and so has no entry in
            // `currentChannels` at all.
            //
            // THE REFERENCE IMAGE is looked up by the channel key its tile url
            // ends in, as it always has been.
            //
            // The lookup is NOT a fallback for a layer. Both sides key
            // channels as `<file stem>_<N>`, so a layer whose file shares a
            // stem with the reference -- two exports of one slide, which is
            // exactly the registered-pair case -- would find the REFERENCE's
            // channel and draw this layer in that channel's colour and window.
            // Nothing throws and the picture is quietly wrong, so a layer item
            // with no record of its own draws nothing instead.
            let channel = source.channel;
            if (!channel) {
                if (source.layerId && source.layerId !== PlexoraLayerStack.REFERENCE_LAYER_ID) {
                    return;
                }
                // A tile's URL never changes, so derive sub_url once and keep it
                // on the tile. This was a getUrl() + String.split() allocation
                // per tile per channel per frame.
                let sub_url = e.tile._subUrl;
                if (sub_url === undefined) {
                    const group = e.tile.getUrl().split("/");
                    sub_url = group[group.length - 3];
                    e.tile._subUrl = sub_url;
                }
                channel = findCurrentChannel(sub_url);
            }
            // In the units this item's pixels were fetched in: an item still
            // on screen while its replacement loads at another quality or
            // window keeps drawing correctly with the range already moved.
            const range = (itemRange && itemRange(channel, source)) || _.get(channel, "range", floatRange);
            // The channel's display curve in the same units (0: linear).
            const cofactor = (itemCofactor && itemCofactor(channel, source)) || 0;
            const color = _.get(channel, "color", d3.color("white"));
            const floatColor = toFloatColor(color);
            // The fast/default tile path quantizes 16-bit -> 8-bit
            // server-side, linear against the channel's true max (see
            // get_channel_quantization_window). The shader works directly
            // in that same [0, 255] byte domain -- u_tile_range is
            // expressed in byte units too in this mode (see
            // viewerSidebar.js's getImageRange/toImageConnectorRange),
            // so no reconstruction back into 16-bit units is needed here.
            const tileFmt = e.tile._format === "u8" ? 8 : 16;
            // WHAT THIS TILE'S ALPHA WILL MEAN -- see u_alpha_mode in
            // frag.glsl. Coverage, for a channel drawn as a cover/paint pair,
            // which is every image layer the stack composites as a group --
            // the reference image included, since it stopped being the one
            // thing guaranteed to sit at the bottom.
            //
            // ASKED OF THE TILE SOURCE, not inferred from what else is on it.
            // This used to read `source.channel ? 1 : 0`, on the reasoning
            // that only a registered layer carries its own record; the moment
            // the reference image was composited the same way that stopped
            // being true, and an inference that has to be revisited every time
            // a second thing becomes true is not a test, it is a coincidence.
            const alphaMode = source.coverageAlpha ? 1 : 0;
            const modes = modeFlags();

            // `e.rendered` is this tile's OWN persistent 2D context -- OSD
            // resolves it per tile via DrawerBase.getDataToDraw() (the tile
            // cache) and blits it onto the canvas right after this handler
            // returns. So when it already holds exactly this colorization
            // there is nothing to do.
            //
            // This early return is the single biggest win available on the
            // client. A CPU profile of a 7-channel pan attributed 81.9% of
            // all wall time to one call: the WebGL-canvas -> 2D-canvas blit
            // at the end of this path, running ~103 times per frame at
            // ~2.3 ms each, because OSD re-raises tile-drawing for every
            // visible tile of every channel on every frame. The pixels were
            // almost always identical to the previous frame's.
            //
            // The signature covers everything the draw below depends on:
            // tile identity (cacheKey also changes when HD swaps the pixel
            // data), the pixel format, and the channel's colour/range/mode.
            const sig = `${e.tile.cacheKey}|${tileFmt}|${alphaMode}|${floatColor}|${range}|${cofactor}|${modes.edge},${modes.or}`;
            if (e.rendered._plexoraSig === sig) {
                return;
            }

            if (!e.tile._array) {
                // Not loaded yet -- e.g. right after the HD toggle forces
                // every visible tile to redraw immediately, before the
                // freshly-invalidated tile's fetch/decode has finished.
                // Falling through with pixels=undefined would still reach
                // gl.texImage2D, which allocates the texture with whatever
                // GPU memory happened to be there -- rendered as solid
                // static instead of skipping this frame.
                //
                // Blank rather than black for a layer, and the difference is
                // the whole of what "over" means: a black tile is OPAQUE, so
                // a layer's coverage blit would read it as full coverage and
                // take the image underneath away for this frame. A layer with
                // no pixels yet must cost the picture nothing.
                e.rendered._plexoraSig = null;
                clearOrBlack(e.rendered, alphaMode, w, h);
                console.warn("Missing Array for tile:", e.tile.getUrl(), "- skipping rendering");
                return;
            }

            // The WebGL context is lost, or restored but its program not yet
            // built again (glInit.js): a draw now would blit a blank canvas
            // and cache it as this colorization for the rest of the page.
            // Keep whatever the tile showed, and colour it once GL is back.
            if (glDown()) {
                e.rendered._plexoraSig = null;
                return;
            }

            // The black fill is load-bearing, not redundant: the shader
            // emits a partial alpha, so the GL output composites over whatever
            // is already in this reused canvas. A layer channel clears
            // instead, because its alpha is the thing being carried and a
            // black backing would flatten it to 1.
            clearOrBlack(e.rendered, alphaMode, w, h);

            // GROW ONLY, and that is the whole of the rule.
            //
            // The GL canvas is a fixed-size scratch: `loadArray` uploads this
            // tile as a `w x h` texture and draws it over a quad covering the
            // WHOLE canvas, and `tileDrawingDefault` reads the whole canvas
            // back into a `w x h` rectangle. So a tile smaller than the canvas
            // is upscaled and downscaled again, which is what every edge tile
            // of the reference image has always done -- and shrinking the
            // canvas to fit one would reallocate the drawing buffer per edge
            // tile, per frame.
            //
            // A tile LARGER than it is the case that is new. The canvas is
            // sized from the reference image's tile width (see createGLInit),
            // and a registered layer has its own pyramid and its own tile
            // size; drawn through a smaller canvas its pixels are downsampled
            // and blown back up, which reads as a layer that is soft at native
            // zoom. So the canvas grows to the largest tile it has been asked
            // to draw and stays there: once per distinct size, not per tile.
            if (w > renderer.width || h > renderer.height) {
                renderer.updateShape(Math.max(w, renderer.width),
                                     Math.max(h, renderer.height));
            }

            // Store channel color and range to send to shader
            renderer.gl_arguments = {
                ...selectCenterProps(e.tile, source),
                centers: [],
                id_end_1i: 0,
                picked_end_1i: 0,
                color_3fv: new Float32Array(floatColor),
                range_2fv: new Float32Array(range),
                cofactor_1f: cofactor,
                fmt_1i: tileFmt,
                alpha_mode_1i: alphaMode,
            };
            callback(e);
            e.rendered._plexoraSig = sig;
            return;
        }

        // THE GPU CELL LAYER (labelGpu.js). Each layer is drawn by the label
        // shader straight into this tile's own canvas, and -- unlike the CPU
        // branch below -- only when something it depends on changed: the same
        // signature cache the channel tiles use. A layer's `renderVersion` is
        // bumped by every gate, colour or visibility change
        // (ImageViewer.rerenderSegmentationTiles), and order, mode and opacity
        // are in the signature directly, so a pan re-blits nothing and a gate
        // tick redraws only the tiles on screen.
        if (labelGpu && labelGpuMode()) {
            const on = labelOutlinesEnabled();
            const draw = on ? maskDrawList() : [];
            let sig = `${e.tile.cacheKey}|gpu|${on ? "on" : "off"}`;
            for (const layer of draw) {
                sig += `|${layer.name}:${layer.renderVersion || 0}:${layer.mode}:${layer.opacity}`;
            }
            if (e.rendered._plexoraSig === sig) return;
            e.rendered.clearRect(0, 0, w, h);
            if (!draw.length) {
                e.rendered._plexoraSig = sig;
                return;
            }
            if (!e.tile._array) {
                e.rendered._plexoraSig = null;
                console.warn("Missing Array for tile:", e.tile.getUrl(), "- skipping rendering");
                return;
            }
            const previous = e.rendered.globalAlpha;
            let complete = true;
            for (const layer of draw) {
                e.rendered.globalAlpha = Number.isFinite(layer.opacity) ? layer.opacity : 1;
                if (!labelGpu.drawTile(e.tile, layer, e.rendered, w, h, segmentationMode())) {
                    complete = false;
                }
            }
            e.rendered.globalAlpha = previous;
            // A layer that could not draw is retried at the next frame rather
            // than cached as drawn.
            e.rendered._plexoraSig = complete ? sig : null;
            return;
        }

        // Label/segmentation tiles must stay transparent outside outlines
        // so image channels underneath remain visible. Not signature-cached:
        // the label tiled image is a single item (so this is not multiplied
        // by the channel count), and what it draws also depends on each
        // layer's gate and colours, which rerenderSegmentationTiles()
        // rebuilds out of band.
        e.rendered.clearRect(0, 0, w, h);

        if (e.tile._layerContexts) {
            if (labelOutlinesEnabled()) {
                // BLIT ORDER IS Z-ORDER, and it is the whole of the stacking
                // model for mask layers: bottom first, each one painting over
                // whatever the layers below it left. Reordering the sidebar
                // therefore costs a redraw and never a re-render -- the tile
                // canvases already hold the right pixels.
                //
                // Opacity is applied HERE rather than baked into a layer's
                // pixels for the same reason. This branch already re-runs
                // every frame, so a slider drag costs one extra blit
                // argument; folding it into renderLabelTile would instead
                // re-derive every visible tile's boundaries on every pointer
                // move.
                const previous = e.rendered.globalAlpha;
                let alpha = previous;
                for (const layer of maskDrawList()) {
                    const context = e.tile._layerContexts.get(layer.name);
                    if (!context) continue;
                    // Every layer's own opacity, core's included -- see
                    // ImageViewer.layerAlpha for why a layer with no colour
                    // table no longer composites at a fixed 1.
                    const next = Number.isFinite(layer.opacity) ? layer.opacity : 1;
                    if (next !== alpha) {
                        e.rendered.globalAlpha = next;
                        alpha = next;
                    }
                    e.rendered.drawImage(context.canvas, 0, 0, w, h);
                }
                if (alpha !== previous) e.rendered.globalAlpha = previous;
            }
            return;
        }

        if (!e.tile._array) {
            console.warn("Missing Array for tile:", e.tile.getUrl(), "- skipping rendering");
            return;
        }
        // Not cached, so it is simply drawn again at the next frame.
        if (glDown()) return;

        // Use new parameters for this tile
        renderer.gl_arguments = {
            ...selectCenterProps(e.tile, source),
            color_3fv: new Float32Array([1, 1, 1]),
            range_2fv: new Float32Array([0, 1]),
            fmt_1i: 32,
        };

        // Start webGL rendering
        callback(e);
    };

    return { tileDrawingDefault, tileDrawingCustom };
}


/**
 * A channel range (0..1 of its domain) carried from the units it is in
 * (`from`) to the units an item's pixels are in (`to`), through raw values.
 * A domain is `{hd, window}`: HD pixels are raw / `intMax`; 8-bit pixels are
 * bytes over `window` = {qmin, qmax}. Null when a window is unknown (the
 * caller then draws the range as it is).
 */
function rangeInUnits(range, from, to, intMax = 65535) {
    if (!range) return null;
    if ((!from.hd && !from.window) || (!to.hd && !to.window)) return null;
    const span = (w) => Math.max(1, Number(w.qmax) - Number(w.qmin));
    const toRaw = (v) => (from.hd ? v * intMax : Number(from.window.qmin) + v * span(from.window));
    const fromRaw = (raw) => (to.hd ? raw / intMax : (raw - Number(to.window.qmin)) / span(to.window));
    return [fromRaw(toRaw(range[0])), fromRaw(toRaw(range[1]))];
}


if (typeof window !== "undefined") {
    window.PlexoraTileColorize = { createTileDrawing, rangeInUnits };
}
if (typeof globalThis !== "undefined" && !globalThis.PlexoraTileColorize) {
    globalThis.PlexoraTileColorize = { createTileDrawing, rangeInUnits };
}
