// Every cell of an embedding, drawn on the GPU.
//
// A UMAP of four million cells is four million points, and a plot that drew a
// sample would make a lasso a guess. This draws all of them with WebGL2: the
// coordinates go to the GPU once (two float32 per cell), a colour per cell
// (four bytes) when the colour-by changes, and one byte per cell -- selected,
// in the region under the pointer -- when the selection changes. Panning and
// zooming change two uniforms and redraw; nothing is re-uploaded.
//
// Two passes, so selected cells are never buried under the rest: everything
// unselected first, then the selected (and the region's) on top. Within a pass
// the points go in a fixed shuffled order, so no group is drawn over the others.
//
// The look of a selection is the caller's (`setStyle`): the notebook's light
// page paints the selected cells in its primary colour over faded others; the
// viewer's glass window paints them white, and its Highlight / Dim others /
// Only follow the tissue.
//
// Also the selection tools' test: `inside(polygonScreen)` (a lasso, a
// polygon) and `stroke(pathScreen, radius)` (a brush, the eraser) paint the
// shape into a mask at the canvas's resolution and look every point up in it
// -- one pass over the cells, exact to the pixel the hand drew at, and fast
// enough for millions on the main thread.
//
// A point whose colour has no alpha is not drawn at all, selected or not: a
// group hidden from the legend disappears, and so cannot be picked.
// `style.scale` is the user's point size, over the density-fitted size.
window.ScimapScatterGL = (function () {
    "use strict";

    const VERT = `#version 300 es
in vec2 a_pos;
in vec4 a_color;
in float a_flag;
uniform vec2 u_center;
uniform vec2 u_scale;
uniform float u_size;
uniform int u_pass;
uniform int u_hasSel;
uniform vec4 u_sel;
uniform vec4 u_gold;
uniform float u_rest;
uniform int u_selOwn;
uniform float u_lift;
uniform float u_liftAt;
out vec4 v_color;
void main() {
  int flag = int(a_flag + 0.5);
  bool sel = (flag & 1) != 0;
  bool region = (flag & 2) != 0;
  bool lift = a_color.a > u_liftAt;
  bool top = sel || region || lift;
  if ((u_pass == 0 && top) || (u_pass == 1 && !top) || a_pos.x != a_pos.x || a_color.a < 0.002) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    gl_PointSize = 0.0;
    return;
  }
  gl_Position = vec4((a_pos - u_center) * u_scale, 0.0, 1.0);
  vec4 c = a_color;
  if (region) {
    c = u_gold;
  } else if (sel) {
    c = u_selOwn == 1 ? vec4(a_color.rgb, 1.0) : u_sel;
  } else if (u_hasSel == 1) {
    c = vec4(a_color.rgb, a_color.a * u_rest);
  }
  v_color = c;
  gl_PointSize = u_size * (sel || region ? 1.25 : 1.0) * (lift ? u_lift : 1.0);
}`;

    const FRAG = `#version 300 es
precision mediump float;
in vec4 v_color;
out vec4 outColor;
void main() {
  vec2 d = gl_PointCoord - vec2(0.5);
  float r = dot(d, d);
  if (r > 0.25) discard;
  float edge = 1.0 - smoothstep(0.16, 0.25, r);
  outColor = vec4(v_color.rgb, v_color.a * edge);
}`;

    // Arrows (Cell polarization, scimapPolar.js): one instanced quad per arrow, the arrow cut out of it in the
    // fragment shader with a dark casing so it reads over the image and over the plain map. An instance is twelve
    // bytes -- its position and its four bytes (angle, length, strength, toward) -- uploaded when the marker or
    // the pair changes; the vector scale, opacity and minimum strength are uniforms, so a slider uploads nothing.
    // The arrow starts at the cell, as SCIMAP Pro's quiver draws it. The same program draws the Contacts layer
    // (Point toward Where they touch): a bar with no head (u_head 0) centred on its point (u_centered 1), one per
    // stretch of outline a cell shares with a target, coloured by its own lookup. u_color: 0 by the fourth byte
    // (255: u_none), 1 by the strength, 2 all u_none (the arrows white while the Contacts layer is on).
    const ARROW_VERT = `#version 300 es
in vec2 a_at;
in vec4 a_pol;
uniform vec2 u_center;
uniform vec2 u_scale;
uniform float u_upp;
uniform float u_len;
uniform float u_min;
uniform float u_hw;
uniform float u_pad;
uniform int u_color;
uniform vec4 u_none;
uniform sampler2D u_lut;
uniform float u_centered;
out vec2 v_local;
flat out vec4 v_color;
flat out float v_length;
void main() {
  float lengthData = a_pol.y / 255.0 * u_len;
  float lengthPx = lengthData / u_upp;
  if (a_at.x != a_at.x || a_pol.z / 255.0 < u_min || lengthPx < 1.5) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    return;
  }
  float angle = a_pol.x / 256.0 * 6.283185307179586;
  vec2 d = vec2(cos(angle), sin(angle));
  vec2 n = vec2(-d.y, d.x);
  int corner = gl_VertexID;
  float t = (corner == 1 || corner == 2 || corner == 4) ? 1.0 : 0.0;
  float s = (corner == 2 || corner == 4 || corner == 5) ? 1.0 : -1.0;
  float across = 3.0 * u_hw + u_pad;
  float along = mix(-u_pad, lengthPx + u_pad, t);
  vec2 world = a_at + (d * (along - u_centered * 0.5 * lengthPx) + n * s * across) * u_upp;
  gl_Position = vec4((world - u_center) * u_scale, 0.0, 1.0);
  v_local = vec2(along, s * across);
  v_length = lengthPx;
  if (u_color == 2) {
    v_color = u_none;
  } else if (u_color == 0) {
    v_color = a_pol.w > 254.5 ? u_none : texelFetch(u_lut, ivec2(int(a_pol.w * 255.0 / 254.0 + 0.5), 0), 0);
  } else {
    v_color = texelFetch(u_lut, ivec2(int(a_pol.z + 0.5), 0), 0);
  }
}`;

    const ARROW_FRAG = `#version 300 es
precision highp float;
in vec2 v_local;
flat in vec4 v_color;
flat in float v_length;
uniform float u_hw;
uniform float u_pad;
uniform float u_opacity;
uniform vec4 u_casing;
uniform float u_head;
out vec4 outColor;
bool inside(vec2 p, float e) {
  float L = v_length;
  float head = min(6.4 * u_hw, 0.5 * L);
  float y = abs(p.y);
  if (p.x < -e || p.x > L + e) return false;
  if (u_head < 0.5) return y <= u_hw + e;
  if (p.x <= L - head) return y <= u_hw + e;
  return y <= 3.0 * u_hw * (L - p.x) / head + e;
}
void main() {
  if (inside(v_local, 0.0)) outColor = vec4(v_color.rgb, u_opacity);
  else if (inside(v_local, u_pad)) outColor = vec4(u_casing.rgb, u_casing.a * u_opacity);
  else discard;
}`;

    /** The area the cells cover, in data units: the extent cut into a 256 x 256 grid, the squares holding a cell
     *  counted. With few cells the squares are made larger until one holds about four: finer than the spacing
     *  between cells, the empty squares between neighbors would read as no tissue. Null when there is nothing to
     *  measure. */
    function occupiedArea(xy, extent) {
        const n = xy ? xy.length >> 1 : 0;
        const [x0, x1, y0, y1] = extent || [0, 0, 0, 0];
        const w = x1 - x0, hgt = y1 - y0;
        if (!n || !(w > 0) || !(hgt > 0)) return null;
        for (let G = 256; ; G >>= 1) {
            const seen = new Uint8Array(G * G);
            let count = 0, placed = 0;
            for (let i = 0; i < n; i += 1) {
                const x = xy[2 * i], y = xy[2 * i + 1];
                if (Number.isNaN(x) || Number.isNaN(y)) continue;   // a cell of another image: no position here
                placed += 1;
                const gx = Math.min(G - 1, Math.max(0, Math.floor(((x - x0) / w) * G)));
                const gy = Math.min(G - 1, Math.max(0, Math.floor(((y - y0) / hgt) * G)));
                const k = gy * G + gx;
                if (!seen[k]) { seen[k] = 1; count += 1; }
            }
            if (!placed) return null;
            if (placed >= 4 * count || G <= 8) return (count / (G * G)) * w * hgt;
        }
    }

    /** How many cells have a position: on a map of one image of many, that image's cells, not the data's. */
    function placedCells(xy) {
        let count = 0;
        for (let i = 0; i + 1 < xy.length; i += 2) if (!Number.isNaN(xy[i]) && !Number.isNaN(xy[i + 1])) count += 1;
        return count;
    }

    /** 0..n-1 shuffled (Fisher-Yates, a fixed seed): the same picture on every draw and every reload. */
    function drawOrder(n) {
        const order = new Uint32Array(n);
        for (let i = 0; i < n; i += 1) order[i] = i;
        let seed = 0x9e3779b9;
        for (let i = n - 1; i > 0; i -= 1) {
            seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5;
            const j = (seed >>> 0) % (i + 1);
            const t = order[i]; order[i] = order[j]; order[j] = t;
        }
        return order;
    }

    function compile(gl, type, source) {
        const shader = gl.createShader(type);
        gl.shaderSource(shader, source);
        gl.compileShader(shader);
        if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
            const log = gl.getShaderInfoLog(shader);
            gl.deleteShader(shader);
            throw new Error("WebGL shader: " + log);
        }
        return shader;
    }

    class ScatterGL {
        constructor(canvas) {
            this.canvas = canvas;
            const gl = canvas.getContext("webgl2", { antialias: false, premultipliedAlpha: false, alpha: true,
                                                    preserveDrawingBuffer: true });
            if (!gl) throw new Error("This browser cannot draw WebGL2, which the embedding needs.");
            this.gl = gl;
            const program = gl.createProgram();
            gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, VERT));
            gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, FRAG));
            gl.linkProgram(program);
            if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
            this.program = program;
            this.loc = {};
            ["a_pos", "a_color", "a_flag"].forEach((n) => { this.loc[n] = gl.getAttribLocation(program, n); });
            ["u_center", "u_scale", "u_size", "u_pass", "u_hasSel", "u_sel", "u_gold", "u_rest", "u_selOwn",
             "u_lift", "u_liftAt"]
                .forEach((n) => { this.loc[n] = gl.getUniformLocation(program, n); });
            this.vao = gl.createVertexArray();
            this.buffers = { pos: gl.createBuffer(), color: gl.createBuffer(), flag: gl.createBuffer(), order: gl.createBuffer() };
            this.n = 0;
            this.placed = 0;      // the cells with a position: what the dots are sized for
            this.xy = null;
            this.extent = [0, 1, 0, 1];
            this.bounds = this.extent;
            this.view = { cx: 0.5, cy: 0.5, zoom: 1 };
            // +1: data y grows up the screen (an embedding); -1: down, as in
            // an image (cell positions, C5).
            this.ySign = 1;
            this.style = { sel: [43, 50, 75, 242], gold: [242, 201, 76, 255], rest: 0.35, selOwn: false, base: 2.2, scale: 1 };
            this.onView = null;
            this.hasSelection = false;
            this.frame = 0;
            this.flags = null;
            this.arrows = null;
        }

        // -- arrows (Cell polarization) -------------------------------------------------------------------------

        arrowProgram() {
            if (this.arrowGl) return this.arrowGl;
            const gl = this.gl;
            const program = gl.createProgram();
            gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, ARROW_VERT));
            gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, ARROW_FRAG));
            gl.linkProgram(program);
            if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
            const loc = {};
            ["a_at", "a_pol"].forEach((n) => { loc[n] = gl.getAttribLocation(program, n); });
            ["u_center", "u_scale", "u_upp", "u_len", "u_min", "u_hw", "u_pad", "u_color", "u_none", "u_lut",
             "u_opacity", "u_casing", "u_head", "u_centered"].forEach((n) => { loc[n] = gl.getUniformLocation(program, n); });
            const lut = gl.createTexture();
            const contactLut = gl.createTexture();
            this.arrowGl = { program, loc, lut, contactLut, sets: {} };
            return this.arrowGl;
        }

        /** One set of arrows (`name`: "cells", "field" or "contacts"): `at` interleaved x, y (data) and `pol` four bytes each. */
        setArrowSet(name, at, pol) {
            const gl = this.gl;
            const a = this.arrowProgram();
            let set = a.sets[name];
            if (!set) {
                set = { vao: gl.createVertexArray(), at: gl.createBuffer(), pol: gl.createBuffer(), n: 0 };
                a.sets[name] = set;
            }
            set.n = at ? at.length >> 1 : 0;
            gl.bindVertexArray(set.vao);
            gl.bindBuffer(gl.ARRAY_BUFFER, set.at);
            gl.bufferData(gl.ARRAY_BUFFER, at || new Float32Array(0), gl.STATIC_DRAW);
            gl.enableVertexAttribArray(a.loc.a_at);
            gl.vertexAttribPointer(a.loc.a_at, 2, gl.FLOAT, false, 0, 0);
            gl.vertexAttribDivisor(a.loc.a_at, 1);
            gl.bindBuffer(gl.ARRAY_BUFFER, set.pol);
            gl.bufferData(gl.ARRAY_BUFFER, pol || new Uint8Array(0), gl.STATIC_DRAW);
            gl.enableVertexAttribArray(a.loc.a_pol);
            gl.vertexAttribPointer(a.loc.a_pol, 4, gl.UNSIGNED_BYTE, false, 0, 0);
            gl.vertexAttribDivisor(a.loc.a_pol, 1);
            gl.bindVertexArray(null);
            this.redraw();
        }

        /**
         * The arrows to draw, or null for none: `{color: "toward" | "strength", lut (256 RGBA), none (RGB of no
         * target), scale, opacity, min (0..1 of the strength range), plan(unitsPerPixel) -> {set, step, lengthPerUnit}}`.
         * `plan` runs inside each draw, so the level of detail follows the camera in the same frame.
         */
        setArrows(arrows) {
            this.arrows = arrows || null;
            if (arrows) {
                const a = this.arrowProgram();
                if (a.lutData !== arrows.lut) {
                    this.uploadLut(a.lut, arrows.lut);
                    a.lutData = arrows.lut;
                }
            }
            this.redraw();
        }

        uploadLut(texture, data) {
            const gl = this.gl;
            gl.bindTexture(gl.TEXTURE_2D, texture);
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, 256, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, data);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
            gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
            gl.bindTexture(gl.TEXTURE_2D, null);
        }

        /**
         * The Contacts layer, or null for none: `{lut (256 RGBA), none (RGB: not measured on that side), length
         * (data units of a full bar), opacity, casing}`, its bars in the set "contacts". Drawn over the arrows, and
         * only while they are one per cell: a bar is a stretch of one cell's outline.
         */
        setContacts(contacts) {
            this.contacts = contacts || null;
            if (contacts) {
                const a = this.arrowProgram();
                if (a.contactLutData !== contacts.lut) {
                    this.uploadLut(a.contactLut, contacts.lut);
                    a.contactLutData = contacts.lut;
                }
            }
            this.redraw();
        }

        /** The sliders: vector scale, opacity, minimum strength. Uniforms only. */
        setArrowStyle(style) {
            if (!this.arrows) return;
            Object.assign(this.arrows, style || {});
            this.redraw();
        }

        drawArrows() {
            const r = this.arrows;
            if (!r || !r.plan) return;
            const u = this.unitsPerPixel();
            const plan = r.plan(u);
            this.arrowDrawn = plan ? plan.set : null;
            const a = this.arrowGl;
            const set = plan && a && a.sets[plan.set];
            if (!set || !set.n) return;
            const gl = this.gl;
            gl.useProgram(a.program);
            const loc = a.loc;
            gl.uniform2f(loc.u_center, this.view.cx, this.view.cy);
            gl.uniform2f(loc.u_scale, 2 / (u * this.canvas.clientWidth), 2 * this.ySign / (u * this.canvas.clientHeight));
            // The arrow's own frame is the image's (y down): with data y up the screen flips it, so draw in data
            // units and let u_scale's sign carry it.
            gl.uniform1f(loc.u_upp, u);
            gl.uniform1f(loc.u_len, plan.lengthPerUnit * (r.scale || 1));
            gl.uniform1f(loc.u_min, r.min || 0);
            gl.uniform1f(loc.u_hw, plan.set === "field" ? 1.4 : 1.1);
            gl.uniform1f(loc.u_pad, 0.9);
            gl.uniform1i(loc.u_color, r.solid ? 2 : r.color === "toward" ? 0 : 1);
            gl.uniform1f(loc.u_head, 1);
            gl.uniform1f(loc.u_centered, 0);
            const none = r.solid || r.none || [217, 217, 217];
            gl.uniform4f(loc.u_none, none[0] / 255, none[1] / 255, none[2] / 255, 1);
            gl.uniform1f(loc.u_opacity, r.opacity === undefined ? 0.9 : r.opacity);
            // Light over an image (dark tissue), dark over the plain map: the ramp's dark ends read on both.
            const casing = r.casing || [20, 23, 33, 0.78];
            gl.uniform4f(loc.u_casing, casing[0] / 255, casing[1] / 255, casing[2] / 255, casing[3]);
            gl.activeTexture(gl.TEXTURE0);
            gl.bindTexture(gl.TEXTURE_2D, a.lut);
            gl.uniform1i(loc.u_lut, 0);
            gl.bindVertexArray(set.vao);
            gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, set.n);
            gl.bindVertexArray(null);
        }

        /** The Contacts layer's bars, in the arrow program. Not while the arrows are a mean field: a bar is a
         *  stretch of one cell's outline (too short to see then, and culled as an arrow is below 1.5 px). */
        drawContacts() {
            const c = this.contacts;
            const a = this.arrowGl;
            const set = c && a && a.sets.contacts;
            if (!set || !set.n || (this.arrows && this.arrowDrawn === "field")) return;
            const gl = this.gl;
            const loc = a.loc;
            const u = this.unitsPerPixel();
            gl.useProgram(a.program);
            gl.uniform2f(loc.u_center, this.view.cx, this.view.cy);
            gl.uniform2f(loc.u_scale, 2 / (u * this.canvas.clientWidth), 2 * this.ySign / (u * this.canvas.clientHeight));
            gl.uniform1f(loc.u_upp, u);
            gl.uniform1f(loc.u_len, c.length || 1);
            gl.uniform1f(loc.u_min, 0);
            gl.uniform1f(loc.u_hw, 1.6);
            gl.uniform1f(loc.u_pad, 0.9);
            gl.uniform1i(loc.u_color, 0);
            gl.uniform1f(loc.u_head, 0);
            gl.uniform1f(loc.u_centered, 1);
            const none = c.none || [217, 217, 217];
            gl.uniform4f(loc.u_none, none[0] / 255, none[1] / 255, none[2] / 255, 1);
            gl.uniform1f(loc.u_opacity, c.opacity === undefined ? 0.95 : c.opacity);
            const casing = c.casing || [20, 23, 33, 0.78];
            gl.uniform4f(loc.u_casing, casing[0] / 255, casing[1] / 255, casing[2] / 255, casing[3]);
            gl.activeTexture(gl.TEXTURE0);
            gl.bindTexture(gl.TEXTURE_2D, a.contactLut);
            gl.uniform1i(loc.u_lut, 0);
            gl.bindVertexArray(set.vao);
            gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, set.n);
            gl.bindVertexArray(null);
        }

        /** Coordinates (interleaved x,y float32) and their extent. `yDown`:
         *  y grows down the screen, as in the image the cells came from.
         *  `frame`: the part the camera fits (an embedding's cells without its
         *  far tail); the extent when not given. */
        setPoints(xy, extent, yDown, frame) {
            const gl = this.gl;
            this.ySign = yDown ? -1 : 1;
            this.xy = xy;
            this.n = xy.length >> 1;
            this.placed = placedCells(xy);
            this.extent = extent;
            this.bounds = frame || extent;
            this.occupied = occupiedArea(xy, extent);
            gl.bindVertexArray(this.vao);
            gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers.pos);
            gl.bufferData(gl.ARRAY_BUFFER, xy, gl.STATIC_DRAW);
            gl.enableVertexAttribArray(this.loc.a_pos);
            gl.vertexAttribPointer(this.loc.a_pos, 2, gl.FLOAT, false, 0, 0);
            this.flags = new Uint8Array(this.n);
            gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers.flag);
            gl.bufferData(gl.ARRAY_BUFFER, this.flags, gl.DYNAMIC_DRAW);
            gl.enableVertexAttribArray(this.loc.a_flag);
            gl.vertexAttribPointer(this.loc.a_flag, 1, gl.UNSIGNED_BYTE, false, 0, 0);
            // The order the points are drawn in: shuffled, the same every time. Cells come sorted (by image, by
            // cluster), and drawn as they come the last group covers the others, so a plot of how well images mix
            // shows only the last image on top.
            gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.buffers.order);
            gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, drawOrder(this.n), gl.STATIC_DRAW);
            gl.bindVertexArray(null);
            this.fit();
        }

        /** One RGBA (uint8) per point. */
        setColors(rgba) {
            const gl = this.gl;
            gl.bindVertexArray(this.vao);
            gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers.color);
            gl.bufferData(gl.ARRAY_BUFFER, rgba, gl.DYNAMIC_DRAW);
            gl.enableVertexAttribArray(this.loc.a_color);
            gl.vertexAttribPointer(this.loc.a_color, 4, gl.UNSIGNED_BYTE, true, 0, 0);
            gl.bindVertexArray(null);
            this.redraw();
        }

        /** One byte per point: bit 0 selected, bit 1 in the region. */
        setFlags(flags, hasSelection) {
            const gl = this.gl;
            this.flags = flags;
            this.hasSelection = Boolean(hasSelection);
            gl.bindBuffer(gl.ARRAY_BUFFER, this.buffers.flag);
            gl.bufferSubData(gl.ARRAY_BUFFER, 0, flags);
            this.redraw();
        }

        setStyle(style) {
            Object.assign(this.style, style || {});
            this.redraw();
        }

        // -- the camera: data centre and a zoom over the fitted extent --------

        size() {
            const dpr = window.devicePixelRatio || 1;
            const w = Math.max(1, Math.round(this.canvas.clientWidth * dpr));
            const h = Math.max(1, Math.round(this.canvas.clientHeight * dpr));
            if (this.canvas.width !== w || this.canvas.height !== h) {
                this.canvas.width = w;
                this.canvas.height = h;
            }
            return { w, h, dpr };
        }

        /** Data units per CSS pixel at the current zoom, equal on both axes. */
        unitsPerPixel() {
            const [x0, x1, y0, y1] = this.bounds;
            const w = Math.max(1, this.canvas.clientWidth);
            const h = Math.max(1, this.canvas.clientHeight);
            const pad = 0.92;
            const span = Math.max((x1 - x0) / (w * pad), (y1 - y0) / (h * pad)) || 1;
            return span / this.view.zoom;
        }

        /** How far out a zoom goes: half the frame, or further when the
         *  frame leaves cells out, so every cell can be brought into view. */
        minZoom() {
            const [x0, x1, y0, y1] = this.bounds;
            const [e0, e1, f0, f1] = this.extent;
            const share = Math.min((x1 - x0) / ((e1 - e0) || 1), (y1 - y0) / ((f1 - f0) || 1));
            return Math.min(0.5, Math.max(0.05, share * 0.5));
        }

        fit(animate) {
            const [x0, x1, y0, y1] = this.bounds;
            const to = { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, zoom: 1 };
            if (animate) this.animateTo(to);
            else { this.view = to; this.redraw(); }
        }

        /** Zoom by `factor` about the centre of the plot, eased. */
        zoomBy(factor) {
            const zoom = Math.min(400, Math.max(this.minZoom(), this.view.zoom * factor));
            this.animateTo({ cx: this.view.cx, cy: this.view.cy, zoom });
        }

        animateTo(to, ms) {
            cancelAnimationFrame(this.tween || 0);
            const from = Object.assign({}, this.view);
            const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            const span = reduce ? 0 : (ms || 180);
            const start = performance.now();
            const tick = (now) => {
                const t = span ? Math.min(1, (now - start) / span) : 1;
                const e = 1 - Math.pow(1 - t, 3);
                // The zoom is eased in log space, so a step in feels even.
                this.view = { cx: from.cx + (to.cx - from.cx) * e, cy: from.cy + (to.cy - from.cy) * e,
                              zoom: Math.exp(Math.log(from.zoom) + (Math.log(to.zoom) - Math.log(from.zoom)) * e) };
                this.draw();
                if (t < 1) this.tween = requestAnimationFrame(tick);
            };
            this.tween = requestAnimationFrame(tick);
        }

        /** CSS pixel (relative to the canvas) -> data (y up, or down with `yDown`). */
        toData(px, py) {
            const u = this.unitsPerPixel();
            const w = this.canvas.clientWidth;
            const h = this.canvas.clientHeight;
            return [this.view.cx + (px - w / 2) * u, this.view.cy - (py - h / 2) * u * this.ySign];
        }

        toScreen(x, y) {
            const u = this.unitsPerPixel();
            return [(x - this.view.cx) / u + this.canvas.clientWidth / 2,
                    (this.view.cy - y) * this.ySign / u + this.canvas.clientHeight / 2];
        }

        zoomAt(px, py, factor) {
            const before = this.toData(px, py);
            this.view.zoom = Math.min(400, Math.max(this.minZoom(), this.view.zoom * factor));
            const after = this.toData(px, py);
            this.view.cx += before[0] - after[0];
            this.view.cy += before[1] - after[1];
            this.redraw();
        }

        panBy(dxPx, dyPx) {
            const u = this.unitsPerPixel();
            this.view.cx -= dxPx * u;
            this.view.cy += dyPx * u * this.ySign;
            this.redraw();
        }

        /** A point size that keeps a dense embedding readable: smaller with
         *  more cells, larger as one zooms in. `style.floor` (CSS pixels) is the
         *  least it may be, and `style.fill` sizes a dot to that share of the mean
         *  spacing between cells on screen: a map over an image sets both, so the
         *  dots read as colour zoomed out over bright tissue and keep the size of
         *  the cells under them as one zooms in. */
        pointSize(dpr) {
            const scale = this.style.scale || 1;
            const cells = this.placed || this.n;
            const density = Math.max(0.6, Math.min(this.style.base * 1.6, this.style.base * Math.sqrt(150000 / Math.max(1, cells))));
            let size = Math.min(18, density * Math.sqrt(this.view.zoom) * scale);
            let cap = Infinity;
            if (this.style.fill) {
                // The spacing over the area the cells cover, not their bounding box: two tissue pieces far apart
                // on a wide slide made the box mostly empty and every dot several cells wide (owner, 2026-12-14).
                const [x0, x1, y0, y1] = this.extent;
                const area = this.occupied || Math.abs((x1 - x0) * (y1 - y0));
                const spacing = Math.sqrt(area / Math.max(1, cells)) / this.unitsPerPixel();
                size = Math.max(size, Math.min(18, this.style.fill * spacing * scale));
                // Zoomed out, neighbors touch at most: the floor never grows a dot over the next cell's.
                cap = Math.max(1, spacing * scale);
            }
            return Math.min(Math.max(size, (this.style.floor || 0) * scale), cap) * dpr;
        }

        /** How much larger the lifted dots are (`style.lift`, those at an alpha over `style.liftAt`): in full while
         *  the dots are small, not at all once they are 9 pixels and seen on their own. */
        liftNow(dpr) {
            const size = this.pointSize(dpr) / dpr;
            return 1 + ((this.style.lift || 1) - 1) * Math.max(0, Math.min(1, (9 - size) / 5));
        }

        redraw() {
            if (this.frame) return;
            this.frame = requestAnimationFrame(() => {
                this.frame = 0;
                this.draw();
            });
        }

        draw() {
            const gl = this.gl;
            const { w, h, dpr } = this.size();
            gl.viewport(0, 0, w, h);
            gl.clearColor(0, 0, 0, 0);
            gl.clear(gl.COLOR_BUFFER_BIT);
            if (!this.n) return;
            gl.useProgram(this.program);
            gl.enable(gl.BLEND);
            gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
            const u = this.unitsPerPixel();
            gl.uniform2f(this.loc.u_center, this.view.cx, this.view.cy);
            gl.uniform2f(this.loc.u_scale, 2 / (u * this.canvas.clientWidth), 2 * this.ySign / (u * this.canvas.clientHeight));
            gl.uniform1f(this.loc.u_size, this.pointSize(dpr));
            const s = this.style;
            gl.uniform4f(this.loc.u_sel, s.sel[0] / 255, s.sel[1] / 255, s.sel[2] / 255, s.sel[3] / 255);
            gl.uniform4f(this.loc.u_gold, s.gold[0] / 255, s.gold[1] / 255, s.gold[2] / 255, s.gold[3] / 255);
            gl.uniform1f(this.loc.u_rest, s.rest);
            gl.uniform1i(this.loc.u_selOwn, s.selOwn ? 1 : 0);
            gl.uniform1f(this.loc.u_lift, this.liftNow(dpr));
            gl.uniform1f(this.loc.u_liftAt, s.liftAt === undefined ? 2 : s.liftAt);
            gl.uniform1i(this.loc.u_hasSel, this.hasSelection ? 1 : 0);
            gl.bindVertexArray(this.vao);
            // Under a cell mask drawn as outlines or fills the dots step aside (the mask is each cell), the arrows
            // over it stay.
            if (!s.hideDots) {
                for (const pass of [0, 1]) {
                    gl.uniform1i(this.loc.u_pass, pass);
                    gl.drawElements(gl.POINTS, this.n, gl.UNSIGNED_INT, 0);
                }
            }
            gl.bindVertexArray(null);
            this.drawArrows();
            this.drawContacts();
            if (this.onView) this.onView();
        }

        /**
         * A bool per point: inside the polygon `screen` ([[x, y], ...] in CSS
         * pixels of the canvas). The polygon is filled into a mask the size of
         * the canvas and every point is looked up in it.
         */
        inside(screen) {
            if (!screen || screen.length < 3) return new Uint8Array(this.n);
            return this.maskTest((g) => {
                g.beginPath();
                g.moveTo(screen[0][0], screen[0][1]);
                for (let i = 1; i < screen.length; i += 1) g.lineTo(screen[i][0], screen[i][1]);
                g.closePath();
                g.fillStyle = "#fff";
                g.fill();
            });
        }

        /** A bool per point: within `radius` CSS pixels of the path `screen`. */
        stroke(screen, radius) {
            if (!screen || !screen.length) return new Uint8Array(this.n);
            return this.maskTest((g) => {
                g.strokeStyle = "#fff";
                g.fillStyle = "#fff";
                g.lineWidth = radius * 2;
                g.lineCap = "round";
                g.lineJoin = "round";
                g.beginPath();
                g.moveTo(screen[0][0], screen[0][1]);
                if (screen.length === 1) {
                    g.arc(screen[0][0], screen[0][1], radius, 0, Math.PI * 2);
                    g.fill();
                    return;
                }
                for (let i = 1; i < screen.length; i += 1) g.lineTo(screen[i][0], screen[i][1]);
                g.stroke();
            });
        }

        /** Paint a shape with `paint(context)` into a canvas-sized mask; a
         *  bool per point under it. Points not drawn (no alpha) never are. */
        maskTest(paint) {
            const w = Math.max(1, Math.round(this.canvas.clientWidth));
            const h = Math.max(1, Math.round(this.canvas.clientHeight));
            const out = new Uint8Array(this.n);
            if (!this.n) return out;
            const mask = typeof OffscreenCanvas === "function" ? new OffscreenCanvas(w, h)
                : Object.assign(document.createElement("canvas"), { width: w, height: h });
            const g = mask.getContext("2d", { willReadFrequently: true });
            paint(g);
            const alpha = g.getImageData(0, 0, w, h).data;
            const u = this.unitsPerPixel();
            const cx = this.view.cx;
            const cy = this.view.cy;
            const hw = this.canvas.clientWidth / 2;
            const hh = this.canvas.clientHeight / 2;
            const xy = this.xy;
            const shown = this.shown;
            for (let i = 0, p = 0; i < this.n; i += 1, p += 2) {
                if (shown && !shown[i]) continue;
                const x = Math.floor((xy[p] - cx) / u + hw);
                const y = Math.floor((cy - xy[p + 1]) * this.ySign / u + hh);
                if (x < 0 || y < 0 || x >= w || y >= h) continue;
                if (alpha[(y * w + x) * 4 + 3] > 127) out[i] = 1;
            }
            return out;
        }

        /** Which points are drawn (null: all); the tools skip the rest. */
        setShown(shown) {
            this.shown = shown || null;
        }

        destroy() {
            const gl = this.gl;
            if (this.frame) cancelAnimationFrame(this.frame);
            Object.values(this.buffers).forEach((b) => gl.deleteBuffer(b));
            if (this.arrowGl) {
                Object.values(this.arrowGl.sets).forEach((set) => {
                    gl.deleteBuffer(set.at);
                    gl.deleteBuffer(set.pol);
                    gl.deleteVertexArray(set.vao);
                });
                gl.deleteTexture(this.arrowGl.lut);
                gl.deleteTexture(this.arrowGl.contactLut);
                gl.deleteProgram(this.arrowGl.program);
            }
            gl.deleteVertexArray(this.vao);
            gl.deleteProgram(this.program);
            gl.getExtension("WEBGL_lose_context")?.loseContext();
        }
    }

    return { ScatterGL, create: (canvas) => new ScatterGL(canvas) };
})();
