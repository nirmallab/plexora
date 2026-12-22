// Step 4, Review (the page after the run was added to the project): the count; the page
// folded, the outlines on the whole section, then a close-up; a cell's hover card; the
// correction tools; the files; what comes next. Narration f01-f07.
// The hovered cell: the run's cell nearest the close-up's centre, asked of the
// correction API in setup (its own centroid, so the pointer lands inside it).
const HOVER = [CLOSE[0], CLOSE[1]];
async function nearestCell() {
  const ed = UI.sq()?.edit;
  for (let i = 0; i < 100 && !ed?.s?.jobId; i++) await new Promise((r) => setTimeout(r, 100));
  if (!ed?.s?.jobId) return;
  let best = null;
  for (const [dx, dy] of [[0, 0], [12, 0], [-12, 0], [0, 12], [0, -12], [20, 20], [-20, -20], [20, -20], [-20, 20]]) {
    try {
      const c = await ed.send("GET", `api/edit/${encodeURIComponent(ed.s.jobId)}/cell?x=${CLOSE[0] + dx}&y=${CLOSE[1] + dy}`);
      if (c?.id && c.x != null) {
        const d = Math.hypot(c.x - CLOSE[0], c.y - CLOSE[1]);
        if (!best || d < best.d) best = { d, x: Math.round(c.x), y: Math.round(c.y) };
      }
    } catch (_) { /* no cell there */ }
  }
  if (best) { HOVER[0] = best.x; HOVER[1] = best.y; }
}
PV.story({
  duration: 39.0, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST, PANCK, ["CD45", "#ff2b2b", [1600, 9000], false]], 0);
    const o = document.querySelector(UI.opacity);         // outlines at 100 %, the house rule
    if (o) { o.value = 100; o.dispatchEvent(new Event("input", { bubbles: true })); o.dispatchEvent(new Event("change", { bubbles: true })); }
    await nearestCell();
  },
  stepCards: [[0, 2.4, "Step 4", "Review the cells"]],
  hud: hud(LABEL, N, [[2.6, 4, "Review"]], 39.0, [[8.0, 26.4]]),
  screenPoses: { TOP: [1600, 300, 1.8], FILES: [1600, 420, 1.8], NEXT: [1600, 640, 1.8] },
  screenCam: [[0, "F"], [2.5, "F"], [3.2, "TOP"], [7.0, "TOP"], [7.7, "F"], [26.2, "F"], [26.9, "FILES"],
              [30.2, "FILES"], [30.9, "NEXT"], [37.8, "NEXT"], [38.5, "F"], [39.0, "F"]],
  imagePoses: { edge: EDGE, whole: WHOLE.slice(0, 2).concat([2300]), close: CLOSE },
  imageCam: [[0, "edge"], [7.8, "edge"], [8.8, "whole"], [10.6, "whole"], [13.4, "close"], [25.0, "close"], [26.4, "edge"]],
  voice: [[2.7, "f01"], [8.0, "f02"], [10.6, "f03"], [14.4, "f04"], [19.4, "f05"], [26.4, "f06"], [30.6, "f07"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [3.0, { do: "ring", sel: UI.hero2, dur: 3.4, focus: false }],
    ...PV.tap(6.6, UI.fold, { move: 0.7 }),
    [8.2, { do: "move", to: [1500, 900], dur: 1.0 }],
    [14.2, { do: "move", to: () => UI.at(HOVER[0], HOVER[1])(), dur: 0.9 }],
    [15.3, { do: "call", fn: () => UI.sq()?.edit?.hoverAt?.(HOVER) }],
    [19.6, { do: "ring", sel: UI.drawBar, dur: 5.4, focus: false }],
    [19.8, { do: "move", to: off(UI.drawBar, -60, 0), dur: 1.0 }],
    [21.2, { do: "move", to: off(UI.drawBar, 40, 0), dur: 2.2 }],
    ...PV.tap(25.6, UI.unfold, { move: 0.8 }),
    [27.2, { do: "ring", sel: UI.files, dur: 3.0, focus: false }],
    [31.0, { do: "ring", sel: UI.next, dur: 3.6, focus: false }],
    [30.9, { do: "move", to: off(UI.next, 0, 0), dur: 0.9 }],
    [35.0, { do: "ring", sel: UI.revert, dur: 2.2, focus: false }],
    [34.9, { do: "move", to: UI.revert, dur: 0.8 }],
  ],
});
