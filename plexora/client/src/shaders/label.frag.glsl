#version 300 es
// The cell layer, one label tile, one layer: the GPU twin of renderLabelTile
// (views/labelTile.js), which stays the reference. Every rule below mirrors a
// line there; when one changes, both change, and tests/test_label_gpu_parity.py
// renders both and compares.
//
// Drawn into a viewport exactly the output's size. At full resolution and
// coarser (u_mag 1) that is the tile's size and gl_FragCoord IS the label
// pixel; past full resolution the output shows the label pixels from u_origin,
// u_mag output pixels each (labelTile.js renderMagnifiedLabelTile). y counts
// from the bottom (the tile was uploaded without a flip, so its first row is
// image row 0 and the flip is here).
//
// Nothing is blended and nothing is discarded: a pixel the CPU path skips is
// written as transparent black, so the quad overwrites the viewport and no
// previous tile can show through.
precision highp float;
precision highp int;
precision highp usampler2D;

uniform usampler2D u_tile;   // RGBA8UI: the label id in its four bytes, low first
uniform usampler2D u_gate;   // R8UI, id-indexed: 1 = the gate passes this cell,
                             // 2 = not called (QC), drawn grey
uniform usampler2D u_lut;    // RGBA8UI, id-indexed: the layer's colour per cell
uniform usampler2D u_alpha;  // R8UI 256 x 2: row 0 tint[a], row 1 edge[a]

uniform ivec2 u_size;        // the tile, in label pixels
uniform ivec2 u_out;         // the output, in its own pixels (u_size at u_mag 1)
uniform ivec2 u_origin;      // the label pixel the output starts at ((0, 0) at u_mag 1)
uniform int u_mag;           // output pixels per label pixel: 1, or past full resolution 2, 4, ...
uniform int u_table_width;   // texels per row of u_gate and u_lut
uniform int u_gate_present;  // 0: no gate, every cell passes
uniform uint u_gate_max;     // highest id u_gate describes
uniform int u_lut_present;   // 0: plain white at 220
uniform uint u_lut_max;      // highest id u_lut describes
uniform int u_derive;        // 1: boundaries are derived here (labels stored whole)
uniform int u_fill_on;       // 1: this tile's small-cell fill weight is non-zero

out vec4 color;

// A cell QC says cannot be called for a gated marker: neither positive nor
// negative, so grey at the plain layer's alpha, whatever the colour table
// says (labelTile.js NOT_CALLED_RGB; agent/render.py's QC grey).
const uvec4 NOT_CALLED = uvec4(122u, 122u, 122u, 220u);

uint idAt(ivec2 p) {
    uvec4 b = texelFetch(u_tile, p, 0);
    return b.r | (b.g << 8u) | (b.b << 16u) | (b.a << 24u);
}

ivec2 tableTexel(uint id) {
    int i = int(id);
    return ivec2(i % u_table_width, i / u_table_width);
}

// Eight-neighbour, on raw ids; the tile's own border counts as "same"
// (labelTile.js isBoundary, and the comment at its call site). `sub` is where
// in its label pixel this output pixel sits: only a side (or corner) it
// touches is asked about, so the outline is one output pixel on each side of a
// border at any magnification. At u_mag 1 it touches every side: the plain test.
bool isBoundary(ivec2 p, uint id, ivec2 sub) {
    int last = u_mag - 1;
    for (int dy = -1; dy <= 1; dy++) {
        for (int dx = -1; dx <= 1; dx++) {
            if (dx == 0 && dy == 0) continue;
            if ((dx == -1 && sub.x != 0) || (dx == 1 && sub.x != last)
                || (dy == -1 && sub.y != 0) || (dy == 1 && sub.y != last)) continue;
            ivec2 q = p + ivec2(dx, dy);
            if (q.x < 0 || q.y < 0 || q.x >= u_size.x || q.y >= u_size.y) continue;
            if (idAt(q) != id) return true;
        }
    }
    return false;
}

void main() {
    ivec2 o = ivec2(int(gl_FragCoord.x), u_out.y - 1 - int(gl_FragCoord.y));
    ivec2 cell = o / u_mag;
    ivec2 sub = o - cell * u_mag;
    ivec2 p = u_origin + cell;
    color = vec4(0.0);
    uint id = idAt(p);
    if (id == 0u) return;
    uint gate = 1u;
    if (u_gate_present == 1) {
        if (id > u_gate_max) return;
        gate = texelFetch(u_gate, tableTexel(id), 0).r;
        if (gate == 0u) return;
    }
    uvec4 c = uvec4(255u, 255u, 255u, 220u);
    if (gate == 2u) {
        c = NOT_CALLED;
    } else if (u_lut_present == 1) {
        if (id > u_lut_max) return;
        c = texelFetch(u_lut, tableTexel(id), 0);
        if (c.a == 0u) return;
    }
    uint a = c.a;
    if (u_derive == 1) {
        // The alpha arithmetic (rounding included) was done on the CPU, in
        // the same expressions renderLabelTile uses; this only looks it up.
        uint tint = u_fill_on == 1 ? texelFetch(u_alpha, ivec2(int(a), 0), 0).r : 0u;
        if (!isBoundary(p, id, sub)) {
            if (tint == 0u) return;
            a = tint;
        } else if (u_fill_on == 1) {
            a = texelFetch(u_alpha, ivec2(int(a), 1), 0).r;
        }
        if (a == 0u) return;
    }
    // The context is premultiplied (the WebGL default), and so is this.
    float alpha = float(a) / 255.0;
    color = vec4(vec3(c.rgb) / 255.0 * alpha, alpha);
}
