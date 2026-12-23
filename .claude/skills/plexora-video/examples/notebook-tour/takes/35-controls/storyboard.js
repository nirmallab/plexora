// Step 3, continued: the step's own controls (scimapCells.js, scimapHistory.js). The state
// pill (Run details), the step menu, the cog (settings: Resolution 0.6 -> 0.8 by the arrow
// keys, Run as v2; real, the wait cue cuts it), the version chip (History: v1's call, Make
// current), then the x (deleted, no question) and Z (back). Narration e01-e05.
const CL = "Clustering";
// the slider's thumb, where the value puts it
const THUMB = () => {
  const i = stepEl(CL)?.querySelector("input.plx-slider-input");
  if (!i) return null;
  const r = i.getBoundingClientRect(), lo = +i.min || 0, hi = +i.max || 1, f = (+i.value - lo) / (hi - lo);
  return [r.left + 8 + f * (r.width - 16), r.top + r.height / 2];
};
const v1Row = () => [...(stepEl(CL)?.querySelectorAll("*") || [])].filter((e) => e.offsetParent && e.textContent.trim() === "v1").pop();
PV.story({
  duration: 27.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 27.0, 0, [[0, 27.0]]),
  screenPoses: { HEAD: [1150, 330, 1.5], SET: [930, 380, 1.45], HIST: [950, 400, 1.3], DEL: [960, 540, 1.0] },
  screenCam: [[0, "F"], [0.2, "F"], [1.0, "HEAD"], [9.4, "HEAD"], [10.2, "SET"], [15.0, "SET"], [15.8, "HIST"],
              [21.6, "HIST"], [22.4, "DEL"], [26.4, "DEL"], [27.0, "DEL"]],
  voice: [[0.3, "e01"], [4.4, "e02"], [10.2, "e03"], [15.2, "e04"], [22.0, "e05"]],
  captions: [[11.6, 13.6, "Resolution 0.6 → 0.8"]],
  cues: [
    // start in the gutter: from the default spot the first move crosses the heatmap (a hover label)
    [0.0, { do: "move", to: [1525, 300], dur: 0.05 }],
    [0.1, { do: "cursor", show: true }],
    ...PV.tap(0.4, UI.state(CL), { move: 0.9 }),
    keycap(3.8, "Escape", "Esc"),
    ...PV.tap(4.3, UI.menuBtn(CL), { move: 0.7 }),
    [6.2, { do: "move", to: off(UI.menuItem("History"), 30, 0), dur: 1.2 }],
    [7.6, { do: "move", to: off(UI.menuItem("Duplicate"), 30, 0), dur: 1.0 }],
    keycap(9.0, "Escape", "Esc"),
    ...PV.tap(9.4, UI.cog(CL), { move: 0.8 }),
    ...PV.tap(10.9, THUMB, { move: 0.8, ring: false }),
    keycap(12.2, "ArrowRight", "→"),
    keycap(12.7, "ArrowRight", "→"),
    ...PV.tap(13.0, UI.btn("Run as v2", ".sm-cell"), { move: 0.7 }),
    [14.1, { do: "move", to: [1525, 300], dur: 0.3 }],   // off the step while the result draws
    [14.5, { do: "wait", until: () => /v2/.test(UI.version(CL)()?.textContent || "") && /Done/.test(UI.state(CL)()?.textContent || ""), label: "Clustering v2", max: 180 }],
    [14.6, { do: "ring", sel: UI.version(CL), dur: 1.2, focus: false }],
    ...PV.tap(15.2, UI.version(CL), { move: 0.6 }),
    ...PV.tap(17.0, v1Row, { move: 0.8 }),
    [18.9, { do: "ring", sel: () => [...(stepEl(CL)?.querySelectorAll("*") || [])].find((e) => e.offsetParent && e.children.length === 0 && e.textContent.trim() === "Call")?.parentElement, dur: 1.6, focus: false }],
    ...PV.tap(19.6, UI.btn("Make current", ".sm-cell"), { move: 0.8 }),
    ...PV.tap(21.6, UI.del(CL), { move: 0.8 }),
    [23.0, { do: "move", to: [900, 600], dur: 0.6 }],
    keycap(24.0, "z", "Z"),
  ],
});
