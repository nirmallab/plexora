/**
 * Where the guide's card goes: services/guidePlacement.js, with numbers.
 *
 * The hard rules (inside the safe area; never over the target, an open menu,
 * or the zone a popover is about to open into), the order they give way in
 * (the predicted popover zone first, then a corner over the least obstacle,
 * then a compact strip), and the soft ones (the preferred side, keeping the
 * previous spot, a pinned spot).
 *
 * Run directly: `node tests/js/guide_placement_probe.mjs`
 * Prints `ok  <check>` per check held; exit 1 if any did not.
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const SOURCE = join(REPO, "plexora", "client", "src", "js", "services", "guidePlacement.js");
const context = createContext({ window: {} });
runInContext(readFileSync(SOURCE, "utf8"), context, { filename: "guidePlacement.js" });
const { place, overlapArea } = context.window.PlexoraGuidePlacement;

const failures = [];
function check(name, fn) {
    try {
        fn();
        console.log(`ok  ${name}`);
    } catch (error) {
        failures.push(name);
        console.log(`FAIL  ${name}\n      ${String(error && error.stack || error).split("\n").join("\n      ")}`);
    }
}

const view = { left: 0, top: 0, width: 1200, height: 800 };
const safe = { left: 8, top: 8, width: 1184, height: 784 };
const size = { width: 340, height: 220, compactHeight: 120 };
const box = (left, top, width, height) => ({ left, top, width, height });
const cardOf = (pos) => box(pos.left, pos.top, pos.width, pos.height);
const inside = (r, s) => r.left >= s.left - 0.5 && r.top >= s.top - 0.5
    && r.left + r.width <= s.left + s.width + 0.5 && r.top + r.height <= s.top + s.height + 0.5;

check("beside the target on the preferred side, clear of it by the gap, the arrow pointing at it", () => {
    const target = box(300, 300, 120, 32);
    const pos = place({ view, safe, target, size, prefer: "right" });
    assert.equal(pos.mode, "anchored");
    assert.equal(pos.side, "right");
    assert.equal(pos.valid, true);
    assert.ok(pos.left >= 300 + 120 + 12, "the gap is kept");
    assert.equal(pos.arrow.side, "left");
    const centre = 300 + 16;
    assert.ok(Math.abs(pos.top + pos.arrow.offset - centre) <= 1, "the arrow is at the target's centre");
    const left = place({ view, safe, target: box(800, 300, 120, 32), size, prefer: "left" });
    assert.equal(left.side, "left");
    assert.ok(left.left + left.width <= 800 - 12);
});

check("never over an open menu: the card goes to another side", () => {
    const target = box(300, 300, 120, 32);
    const menu = box(430, 200, 400, 400);
    const pos = place({ view, safe, target, size, prefer: "right", obstacles: [menu] });
    assert.equal(pos.valid, true);
    assert.equal(overlapArea(cardOf(pos), menu), 0);
    assert.notEqual(pos.side, "right");
});

check("the zone a popover will open into is kept clear while anything else fits", () => {
    const target = box(300, 100, 120, 32);
    const keepOut = box(300, 132, 360, 520);
    const pos = place({ view, safe, target, size, prefer: "bottom", keepOut });
    assert.equal(pos.valid, true);
    assert.equal(overlapArea(cardOf(pos), keepOut), 0);
    assert.notEqual(pos.side, "bottom");
});

check("the popover zone is the first rule relaxed, before any corner", () => {
    const sv = box(0, 0, 1000, 700);
    const target = box(480, 100, 40, 30);
    const keepOut = box(480, 130, 360, 520);
    const obstacles = [box(0, 0, 470, 700), box(850, 0, 150, 700)];
    const pos = place({ view: sv, safe: sv, target, size: { width: 300, height: 200 }, keepOut, obstacles });
    assert.equal(pos.valid, true);
    assert.equal(pos.mode, "anchored", "still beside the target");
    assert.ok(overlapArea(cardOf(pos), keepOut) > 0, "over the predicted zone, since nothing else fits");
    for (const ob of obstacles) assert.equal(overlapArea(cardOf(pos), ob), 0);
});

check("nothing fits: the corner over the least obstacle, never over the target", () => {
    const sv = box(0, 0, 1000, 700);
    const target = box(450, 300, 100, 60);
    // No spot is free; of the four corners the bottom-left is covered least.
    const obstacles = [box(0, 0, 1000, 290), box(560, 290, 440, 410), box(0, 290, 440, 80),
                       box(0, 370, 560, 280), box(0, 650, 100, 50)];
    const pos = place({ view: sv, safe: sv, target, size: { width: 300, height: 200 }, obstacles });
    assert.equal(pos.valid, false);
    assert.equal(pos.mode, "docked");
    assert.equal(pos.side, "bottom-left");
    assert.equal(overlapArea(cardOf(pos), target), 0);
    const heavier = [...obstacles, box(0, 500, 300, 200)];
    const other = place({ view: sv, safe: sv, target, size: { width: 300, height: 200 }, obstacles: heavier });
    assert.notEqual(other.side, "bottom-left");
    assert.equal(overlapArea(cardOf(other), target), 0);
});

check("the previous spot is kept while it is valid and close to the best, and dropped when it is not", () => {
    const target = box(300, 300, 120, 32);
    const first = place({ view, safe, target, size, prefer: "right" });
    // The target moves a little: the card stays.
    const moved = box(296, 304, 120, 32);
    const again = place({ view, safe, target: moved, size, prefer: "right", previous: first });
    assert.equal(again.left, first.left);
    assert.equal(again.top, first.top);
    // A menu opens over the old spot: it moves.
    const menu = box(first.left, first.top, 50, 50);
    const away = place({ view, safe, target: moved, size, prefer: "right", previous: first, obstacles: [menu] });
    assert.equal(overlapArea(cardOf(away), menu), 0);
    // Far from where the best now is: it moves.
    const far = place({ view, safe, target: box(900, 600, 120, 32), size, previous: first });
    assert.ok(far.left !== first.left || far.top !== first.top);
});

check("a pinned spot wins when it breaks nothing, and gives way when it would cover the target", () => {
    const target = box(300, 300, 120, 32);
    const pinned = { left: 820, top: 40 };
    const pos = place({ view, safe, target, size, pinned });
    assert.equal(pos.left, 820);
    assert.equal(pos.top, 40);
    assert.equal(pos.side, "pinned");
    const over = place({ view, safe, target, size, pinned: { left: 250, top: 250 } });
    assert.equal(overlapArea(cardOf(over), target), 0);
    assert.notEqual(over.side, "pinned");
});

check("a target that fills the view is the ground: a free corner over it, clear of obstacles, no arrow", () => {
    const target = box(0, 0, 1200, 800);
    const legend = box(safe.left + safe.width - 160, safe.top + safe.height - 90, 150, 80);
    const pos = place({ view, safe, target, size, obstacles: [legend] });
    assert.equal(pos.mode, "docked");
    assert.equal(pos.valid, true);
    assert.equal(pos.arrow, null);
    assert.equal(overlapArea(cardOf(pos), legend), 0);
});

check("a card too large for the safe area gets a compact strip on the bottom edge", () => {
    const pos = place({ view, safe, target: box(40, 40, 60, 30), size: { width: 340, height: 5000 } });
    assert.equal(pos.mode, "compact");
    assert.equal(pos.valid, false);
    assert.equal(pos.height, 120);
    assert.ok(Math.abs(pos.top + pos.height - (safe.top + safe.height - 8)) <= 1, "on the bottom edge");
    assert.ok(pos.width >= safe.width - 16 - 1, "full width less the margins");
});

check("no target: the bottom-right corner of the safe area", () => {
    const pos = place({ view, safe, target: null, size });
    assert.equal(pos.side, "bottom-right");
    assert.equal(pos.left + pos.width, safe.left + safe.width);
    assert.equal(pos.top + pos.height, safe.top + safe.height);
});

check("across random layouts the card stays in the safe area, off the target, and off every obstacle when valid", () => {
    let seed = 7;
    const random = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < 400; i += 1) {
        const w = 40 + random() * 400;
        const h = 20 + random() * 300;
        const target = box(random() * (1200 - w), random() * (800 - h), w, h);
        const obstacles = Array.from({ length: Math.floor(random() * 3) },
                                     () => box(random() * 1000, random() * 600, 60 + random() * 300, 60 + random() * 300))
            .filter((ob) => overlapArea(ob, target) === 0);
        const keepOut = random() < 0.5 ? box(target.left, target.top + target.height, 360, 520) : null;
        const pos = place({ view, safe, target, size, obstacles, keepOut, prefer: ["right", "left", "top", "bottom"][i % 4] });
        const card = cardOf(pos);
        if (pos.mode === "compact") continue;
        assert.ok(inside(card, safe), `inside the safe area (#${i})`);
        assert.equal(overlapArea(card, target), 0, `off the target (#${i})`);
        if (pos.valid) for (const ob of obstacles) assert.equal(overlapArea(card, ob), 0, `off obstacles (#${i})`);
    }
});

if (failures.length) process.exit(1);
