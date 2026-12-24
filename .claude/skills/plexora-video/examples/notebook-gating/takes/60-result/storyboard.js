// The result: the heatmap's known pairs, Check these, and the CD11c gate it blames (sample two: 47% positive to 5.5%).
// Narration h01-h06. State E, the cell types step open
const first = () => document.querySelector(".sm-check-these li");
const drawn = () => { const c = step(GATE)(); return !!UI.images() && !!UI.grip(1)()?.offsetParent && !/Drawing/.test(c.textContent); };
PV.story({
  duration: 53.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 53.6, { from: 0.4 }),
  screenPoses: { MAP: [955, 640, 1.62], PAIRS: [880, 700, 1.8], CHECK: [840, 730, 1.9], GATE: [950, 695, 1.55] },
  screenCam: [[0, "F"], [1.2, "F"], [2.3, "MAP"], [8.0, "MAP"], [9.0, "PAIRS"], [18.0, "PAIRS"], [19.2, "CHECK"], [37.6, "CHECK"], [38.4, "GATE"], [53.6, "GATE"]],
  voice: [[0.5, "h01"], [7.1, "h02"], [18.4, "h03"], [22.4, "h04"], [37.4, "h05"], [44.4, "h06"]],
  tracks: scrollEl(UI.main, [[0, 0], [1.2, 160], [18.0, () => { const m = document.querySelector(UI.main); return m.scrollTop + first().closest(".sm-check-these").getBoundingClientRect().top - 570; }], [37.6, null]]),
  cues: [
    [0.3, { do: "cursor", show: true }],
    [3.4, { do: "move", to: [1500, 760], dur: 1.2 }],
    [9.4, { do: "ring", sel: UI.heat(["Melanocytic cell"], ["SOX10", "MART1"]), dur: 2.8, focus: false }],
    [9.2, { do: "move", to: beside(UI.heat(["Melanocytic cell"], ["SOX10", "MART1"]), 14, 6), dur: 0.8 }],
    [12.6, { do: "ring", sel: UI.heat(["Endothelial"], ["CD31"]), dur: 2.2, focus: false }],
    [12.3, { do: "move", to: beside(UI.heat(["Endothelial"], ["CD31"]), 5, 5), dur: 0.8 }],
    [15.2, { do: "ring", sel: UI.heat(["Treg"], ["FOXP3"]), dur: 2.6, focus: false }],
    [14.9, { do: "move", to: beside(UI.heat(["Treg"], ["FOXP3"]), 5, 5), dur: 0.8 }],
    [19.6, { do: "move", to: [1230, 860], dur: 1.0 }],
    [23.8, { do: "ring", sel: first, dur: 11.0, focus: false }],
    ...PV.tap(36.2, vis(".sm-check-gate", "CD11c"), { move: 0.9 }),
    [37.7, { do: "wait", until: drawn, label: "gate step open", max: 60 }],
    ...PV.tap(38.6, UI.images, { move: 0.6, ring: false }),
    ...PV.tap(39.7, UI.only("Sample_2"), { move: 0.5, ring: false }),
    ...PV.tap(40.8, UI.images, { move: 0.5, ring: false }),
    [42.0, { do: "move", to: UI.grip(0), dur: 0.9 }],
    [44.4, { do: "down" }],
    [44.5, { do: "move", to: beside(UI.grip(0), 36), dur: 2.2 }],
    [46.9, { do: "up" }],
    [47.6, { do: "move", to: UI.gateDone, dur: 1.0 }],
    [49.6, { do: "ring", sel: UI.gateDone, dur: 1.8, focus: false }],
  ],
});
