// Regions sheet: the polygon maths, with no page in it.
//
// Outlines here are in the working file's coordinates, the frame the map draws the cells in. A cell is in a
// region when its centre is (the step's rule, SCIMAP Pro's `contains_xy`): `inside` tests a point against every
// ring with even-odd filling, so a hole leaves its cells out, as shapely does. `countInside` runs over an image's
// interleaved x,y with a bounding-box test first, so a drawn region's count is shown as soon as it is closed.
window.ScimapRegionGeom = (function () {
    "use strict";

    /** The outer rings and holes of a GeoJSON Polygon or MultiPolygon, as lists of [x, y]. */
    function rings(geometry) {
        if (!geometry) return [];
        if (geometry.type === "Polygon") return geometry.coordinates || [];
        if (geometry.type === "MultiPolygon") return [].concat(...(geometry.coordinates || []));
        return [];
    }

    function bounds(geometry) {
        let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
        rings(geometry).forEach((ring) => ring.forEach(([x, y]) => {
            if (x < x0) x0 = x;
            if (x > x1) x1 = x;
            if (y < y0) y0 = y;
            if (y > y1) y1 = y;
        }));
        return isFinite(x0) ? [x0, y0, x1, y1] : null;
    }

    /** Even-odd point in polygon over every ring. */
    function inside(x, y, all) {
        let hit = false;
        for (const ring of all) {
            for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) {
                const xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
                if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) hit = !hit;
            }
        }
        return hit;
    }

    /** A Uint8Array, 1 for each point (of interleaved `xy`) inside `geometry`. */
    function mask(xy, geometry) {
        const n = xy.length >> 1;
        const out = new Uint8Array(n);
        const all = rings(geometry);
        const b = bounds(geometry);
        if (!b || !all.length) return out;
        for (let i = 0, p = 0; i < n; i += 1, p += 2) {
            const x = xy[p], y = xy[p + 1];
            if (x < b[0] || x > b[2] || y < b[1] || y > b[3]) continue;
            if (inside(x, y, all)) out[i] = 1;
        }
        return out;
    }

    function countInside(xy, geometry) {
        const m = mask(xy, geometry);
        let count = 0;
        for (let i = 0; i < m.length; i += 1) count += m[i];
        return count;
    }

    /** How many cells hold each code of `values` (a code past `size` counts as none, at `size`), among the cells with a
     *  place here (another image's are NaN) and, with `geometry`, inside it: `{counts, total}`. */
    function countCodes(xy, values, size, geometry) {
        const m = geometry ? mask(xy, geometry) : null;
        const counts = new Uint32Array(size + 1);
        let total = 0;
        for (let i = 0; i < values.length; i += 1) {
            if (m ? !m[i] : xy[2 * i] !== xy[2 * i] || xy[2 * i + 1] !== xy[2 * i + 1]) continue;
            counts[Math.min(size, values[i])] += 1;
            total += 1;
        }
        return { counts, total };
    }

    /** Shoelace area of the outer rings less the holes (absolute). */
    function area(geometry) {
        const ringArea = (ring) => {
            let s = 0;
            for (let i = 0, j = ring.length - 1; i < ring.length; j = i, i += 1) s += (ring[j][0] + ring[i][0]) * (ring[j][1] - ring[i][1]);
            return Math.abs(s / 2);
        };
        if (!geometry) return 0;
        const polys = geometry.type === "Polygon" ? [geometry.coordinates] : (geometry.coordinates || []);
        return polys.reduce((sum, poly) => sum + (poly || []).reduce((s, ring, k) => s + (k ? -1 : 1) * ringArea(ring), 0), 0);
    }

    /** Ramer-Douglas-Peucker on an open path of [x, y] (tolerance in the same units). */
    function simplify(points, tolerance) {
        if (points.length < 4 || !(tolerance > 0)) return points.slice();
        const keep = new Uint8Array(points.length);
        keep[0] = 1;
        keep[points.length - 1] = 1;
        const stack = [[0, points.length - 1]];
        const t2 = tolerance * tolerance;
        while (stack.length) {
            const [a, b] = stack.pop();
            const [ax, ay] = points[a], [bx, by] = points[b];
            const dx = bx - ax, dy = by - ay;
            const len = dx * dx + dy * dy || 1e-12;
            let best = -1, far = t2;
            for (let i = a + 1; i < b; i += 1) {
                const [px, py] = points[i];
                const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len));
                const ex = ax + t * dx - px, ey = ay + t * dy - py;
                const d = ex * ex + ey * ey;
                if (d > far) { far = d; best = i; }
            }
            if (best > 0) {
                keep[best] = 1;
                stack.push([a, best], [best, b]);
            }
        }
        return points.filter((_, i) => keep[i]);
    }

    /** A hand-drawn path as a closed GeoJSON Polygon, thinned to what the hand meant (null when too small). */
    function polygon(path, tolerance) {
        const thin = simplify(path, tolerance || 0);
        if (thin.length < 3) return null;
        const ring = thin.map(([x, y]) => [x, y]);
        const first = ring[0], last = ring[ring.length - 1];
        if (first[0] !== last[0] || first[1] !== last[1]) ring.push([first[0], first[1]]);
        const geometry = { type: "Polygon", coordinates: [ring] };
        return area(geometry) > 0 ? geometry : null;
    }

    /** `geometry` with every point mapped by the 2x3 affine `m` ([[a, b, c], [d, e, f]]). */
    function transform(geometry, m) {
        const map = (ring) => ring.map(([x, y]) => [m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2]]);
        if (geometry.type === "Polygon") return { type: "Polygon", coordinates: geometry.coordinates.map(map) };
        return { type: "MultiPolygon", coordinates: geometry.coordinates.map((p) => p.map(map)) };
    }

    /** The centre of a geometry's box, where its label goes. */
    function centre(geometry) {
        const b = bounds(geometry);
        return b ? [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] : null;
    }

    /** The image a file most likely belongs to: the longest image name inside its file name (case and
     *  separators ignored), or the only image. The server's `regionfiles.match_image`, for the page. */
    function matchImage(filename, names) {
        if (names.length === 1) return names[0];
        const flat = (s) => String(s).toLowerCase().replace(/[^a-z0-9]/g, "");
        const file = flat(filename);
        let best = null;
        names.forEach((name) => {
            const key = flat(name);
            if (key && file.includes(key) && (!best || key.length > flat(best).length)) best = name;
        });
        return best;
    }

    return { rings, bounds, inside, mask, countInside, countCodes, area, simplify, polygon, transform, centre, matchImage };
})();
