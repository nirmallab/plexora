/**
 * guidePlacement.js -- where the guide's card goes. Pure geometry, no DOM.
 *
 *   PlexoraGuidePlacement.place({view, safe, target, keepOut, obstacles, size,
 *                                prefer, previous, pinned, gap})
 *     -> {left, top, width, height, side, mode, arrow, valid}
 *
 * Every rect is {left, top, width, height} in window coordinates.
 *
 * Hard constraints, in the order they give way:
 *   1. inside `safe` (the window less the host's insets);
 *   2. never over the target (inflated by `gap`, 12 by default) -- this one
 *      never gives way: a target that leaves no room gets a compact strip;
 *   3. never over an obstacle (an open menu, picker or dialog);
 *   4. never over `keepOut`, the zone a target's popover is about to open
 *      into -- a prediction, so it is the first thing relaxed.
 * When nothing fits even without keepOut, the safe area's corner that covers
 * the least obstacle area (and none of the target) is used, `valid: false`.
 *
 * Candidates: twelve around the target (each side x start / centre / end,
 * slid along that side to stay in `safe`), the four corners of `safe`,
 * the previous position and the user's pinned one. A valid pinned position
 * always wins: the user put the card there. Otherwise the nearest to the
 * target wins, a preferred side gets a head start, and the previous spot is
 * kept while it is valid and within 25% of the best -- so the card does not
 * hop about as the target moves a few pixels.
 *
 * Classic script: `window.PlexoraGuidePlacement` (and globalThis, for node).
 */
(function (global) {
    "use strict";

    const GAP = 12;
    const MARGIN = 8;
    //: Keep the previous spot while its score is within this share of the best.
    const STICKY = 0.25;
    //: A preferred side's head start, in pixels of distance.
    const PREFER_BONUS = 48;
    //: How far along the card's edge the arrow may come to its corners.
    const ARROW_INSET = 16;
    const SIDES = ["right", "left", "bottom", "top"];
    const ALIGNS = ["start", "center", "end"];

    const right = (r) => r.left + r.width;
    const bottom = (r) => r.top + r.height;

    function rect(r) {
        if (!r) return null;
        const left = Number(r.left) || 0;
        const top = Number(r.top) || 0;
        const width = Math.max(0, Number(r.width) || 0);
        const height = Math.max(0, Number(r.height) || 0);
        return { left, top, width, height };
    }

    function inflate(r, by) {
        return { left: r.left - by, top: r.top - by, width: r.width + 2 * by, height: r.height + 2 * by };
    }

    function overlapArea(a, b) {
        if (!a || !b) return 0;
        const w = Math.min(right(a), right(b)) - Math.max(a.left, b.left);
        const h = Math.min(bottom(a), bottom(b)) - Math.max(a.top, b.top);
        return w > 0 && h > 0 ? w * h : 0;
    }

    const overlaps = (a, b) => overlapArea(a, b) > 0;

    function inside(r, box) {
        return r.left >= box.left - 0.5 && r.top >= box.top - 0.5
            && right(r) <= right(box) + 0.5 && bottom(r) <= bottom(box) + 0.5;
    }

    function clamp(value, lo, hi) {
        return hi < lo ? lo : Math.max(lo, Math.min(hi, value));
    }

    /** The shortest distance between two rects (0 when they touch). */
    function distance(a, b) {
        const dx = Math.max(0, b.left - right(a), a.left - right(b));
        const dy = Math.max(0, b.top - bottom(a), a.top - bottom(b));
        return Math.hypot(dx, dy);
    }

    function around(target, size, safe, gap) {
        const out = [];
        const w = size.width;
        const h = size.height;
        for (const side of SIDES) {
            for (const align of ALIGNS) {
                let left;
                let top;
                if (side === "right" || side === "left") {
                    // Beside the target, or as near as the safe area lets it come (a control in a
                    // sidebar the safe area leaves out): never nearer, so never over the target.
                    left = side === "right" ? Math.max(right(target) + gap, safe.left)
                        : Math.min(target.left - gap - w, right(safe) - w);
                    top = align === "start" ? target.top
                        : align === "end" ? bottom(target) - h
                            : target.top + target.height / 2 - h / 2;
                    top = clamp(top, safe.top, bottom(safe) - h);
                } else {
                    top = side === "bottom" ? Math.max(bottom(target) + gap, safe.top)
                        : Math.min(target.top - gap - h, bottom(safe) - h);
                    left = align === "start" ? target.left
                        : align === "end" ? right(target) - w
                            : target.left + target.width / 2 - w / 2;
                    left = clamp(left, safe.left, right(safe) - w);
                }
                out.push({ left, top, width: w, height: h, side, mode: "anchored", kind: `${side}-${align}` });
            }
        }
        return out;
    }

    function corners(size, safe) {
        const w = size.width;
        const h = size.height;
        return [
            { left: right(safe) - w, top: bottom(safe) - h, side: "bottom-right" },
            { left: safe.left, top: bottom(safe) - h, side: "bottom-left" },
            { left: right(safe) - w, top: safe.top, side: "top-right" },
            { left: safe.left, top: safe.top, side: "top-left" },
        ].map((c) => ({ ...c, width: w, height: h, mode: "docked", kind: "corner" }));
    }

    /** The arrow on the card's edge that faces the target, at the target's
     *  centre (kept off the rounded corners); none when they do not face. */
    function arrowFor(card, target) {
        if (!target || card.mode !== "anchored") return null;
        const facing = { right: "left", left: "right", bottom: "top", top: "bottom" }[card.side];
        if (!facing) return null;
        if (facing === "left" || facing === "right") {
            const centre = target.top + target.height / 2;
            if (centre < card.top + ARROW_INSET || centre > bottom(card) - ARROW_INSET) {
                const span = Math.min(bottom(card), bottom(target)) - Math.max(card.top, target.top);
                if (span < 2 * ARROW_INSET) return null;
            }
            const offset = clamp(centre - card.top, ARROW_INSET, card.height - ARROW_INSET);
            return { side: facing, offset: Math.round(offset) };
        }
        const centre = target.left + target.width / 2;
        if (centre < card.left + ARROW_INSET || centre > right(card) - ARROW_INSET) {
            const span = Math.min(right(card), right(target)) - Math.max(card.left, target.left);
            if (span < 2 * ARROW_INSET) return null;
        }
        const offset = clamp(centre - card.left, ARROW_INSET, card.width - ARROW_INSET);
        return { side: facing, offset: Math.round(offset) };
    }

    function finish(c, target, valid) {
        return {
            left: Math.round(c.left),
            top: Math.round(c.top),
            width: Math.round(c.width),
            height: Math.round(c.height),
            side: c.side,
            mode: c.mode,
            arrow: arrowFor(c, target),
            valid,
        };
    }

    function place(input) {
        const o = input || {};
        const view = rect({ left: 0, top: 0, width: 1024, height: 768, ...(o.view || {}) });
        const safe = rect(o.safe) || {
            left: view.left + MARGIN, top: view.top + MARGIN,
            width: Math.max(0, view.width - 2 * MARGIN), height: Math.max(0, view.height - 2 * MARGIN),
        };
        const gap = Number.isFinite(o.gap) ? o.gap : GAP;
        const size = { width: Math.max(1, Number(o.size && o.size.width) || 340),
                       height: Math.max(1, Number(o.size && o.size.height) || 200) };
        const compactHeight = Math.max(1, Number(o.size && o.size.compactHeight) || Math.min(size.height, 120));
        const given = rect(o.target);
        // A target that is most of the view (the image itself) is the ground
        // the card stands on, not a thing to step around: the card takes a
        // free corner over it, clear of the obstacles, with no arrow.
        const backdrop = Boolean(given && safe.width && safe.height
            && overlapArea(given, safe) >= BACKDROP * safe.width * safe.height);
        const target = backdrop ? null : given;
        const hit = target ? inflate(target, gap) : null;
        const obstacles = (o.obstacles || []).map(rect).filter((r) => r && r.width > 0 && r.height > 0);
        const keepOut = rect(o.keepOut);
        const prefer = o.prefer || null;

        const fits = (c, withKeepOut) => inside(c, safe)
            && !(hit && overlaps(c, hit))
            && !obstacles.some((ob) => overlaps(c, ob))
            && !(withKeepOut && keepOut && overlaps(c, keepOut));

        // The user's own spot, when it breaks nothing.
        if (o.pinned) {
            const p = { left: Number(o.pinned.left) || 0, top: Number(o.pinned.top) || 0,
                        width: size.width, height: size.height, side: "pinned", mode: "docked" };
            p.left = clamp(p.left, safe.left, right(safe) - p.width);
            p.top = clamp(p.top, safe.top, bottom(safe) - p.height);
            if (fits(p, false)) return finish(p, target, true);
        }

        const tooBig = size.width > safe.width || size.height > safe.height;
        if (!tooBig) {
            const candidates = target ? around(target, size, safe, gap) : [];
            // Beside the zone a popover opens into, too: next to a menu rather than in a corner.
            if (target && keepOut) {
                const l = Math.min(target.left, keepOut.left);
                const t = Math.min(target.top, keepOut.top);
                const both = { left: l, top: t,
                               width: Math.max(right(target), right(keepOut)) - l,
                               height: Math.max(bottom(target), bottom(keepOut)) - t };
                candidates.push(...around(both, size, safe, gap).map((c) => ({ ...c, kind: `menu-${c.kind}` })));
            }
            candidates.push(...corners(size, safe));

            const score = (c) => {
                if (!target) {
                    // No target: the corners in order, bottom right first.
                    return ["bottom-right", "bottom-left", "top-right", "top-left"].indexOf(c.side) * 10;
                }
                let s = distance(c, target);
                if (c.mode === "docked") s += 2 * PREFER_BONUS;
                if (prefer && c.side === prefer) s -= PREFER_BONUS;
                if (c.kind && c.kind.endsWith("-center")) s -= 1;
                return s;
            };

            for (const withKeepOut of [true, false]) {
                const ok = candidates.filter((c) => fits(c, withKeepOut));
                if (!ok.length) continue;
                let best = ok[0];
                let bestScore = score(best);
                for (const c of ok.slice(1)) {
                    const s = score(c);
                    if (s < bestScore) { best = c; bestScore = s; }
                }
                if (o.previous) {
                    const prev = { ...best, left: Number(o.previous.left), top: Number(o.previous.top),
                                   side: o.previous.side || best.side, mode: o.previous.mode || best.mode };
                    if (prev.mode === "compact") prev.mode = "docked";
                    if (Number.isFinite(prev.left) && Number.isFinite(prev.top) && fits(prev, withKeepOut)) {
                        const s = score(prev);
                        const slack = Math.max(Math.abs(bestScore) * STICKY, 8);
                        if (s <= bestScore + slack) return finish(prev, target, true);
                    }
                }
                return finish(best, target, true);
            }

            // Nothing fits: the corner over the least obstacle, never the target.
            const spare = corners(size, safe).filter((c) => !(hit && overlaps(c, hit)));
            if (spare.length) {
                let best = spare[0];
                let least = Infinity;
                for (const c of spare) {
                    const area = obstacles.reduce((sum, ob) => sum + overlapArea(c, ob), 0);
                    if (area < least) { least = area; best = c; }
                }
                return finish(best, target, false);
            }
        }

        // The target fills the view (or the card cannot fit at all): a strip
        // along the bottom of the safe area, or the top when that covers less.
        const strip = (atTop) => ({
            left: safe.left + MARGIN,
            top: atTop ? safe.top + MARGIN : bottom(safe) - compactHeight - MARGIN,
            width: Math.max(1, safe.width - 2 * MARGIN),
            height: compactHeight,
            side: atTop ? "top" : "bottom",
            mode: "compact",
        });
        const low = strip(false);
        const high = strip(true);
        const cost = (s) => (target ? overlapArea(s, target) : 0)
            + obstacles.reduce((sum, ob) => sum + overlapArea(s, ob), 0);
        const chosen = cost(high) < cost(low) ? high : low;
        return finish(chosen, null, false);
    }

    /** Of the safe area, how much a target may cover before it is the ground. */
    const BACKDROP = 0.55;

    const api = { place, overlapArea, distance, GAP, MARGIN };
    global.PlexoraGuidePlacement = api;
    if (typeof globalThis !== "undefined" && globalThis !== global) {
        globalThis.PlexoraGuidePlacement = api;
    }
})(typeof window !== "undefined" ? window : globalThis);
