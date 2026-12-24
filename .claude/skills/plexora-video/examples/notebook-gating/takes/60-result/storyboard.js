// The result: the heatmap's known pairs, Check these, and the marker behind it: CD45's gate cuts into the immune cells
// of CRC_39 (7.0, down to 6.6). Narration h01-h06 (h06 runs on into the next take). State F, the cell types step open
const li = (t) => () => [...document.querySelectorAll(".sm-check-these li")].find((e) => e.textContent.includes(t));
const drawn = () => { const c = step(GATE)(); return !!UI.bar("CRC_39")() && !!UI.mark("CD45")() && !/Drawing/.test(c.textContent); };
const main = () => document.querySelector(UI.main);
const toGate = () => { main().scrollTop = scrollTo(() => step(GATE)().querySelector(".sm-gate-main"), 150)(); };
const rows = scrollEl(".sm-gate-rows", [[36.0, 0], [36.2, () => 400]], 0.8);
const page = scrollEl(UI.main, [[0, 0], [1.2, 160], [16.4, () => main().scrollTop + document.querySelector(".sm-check-these").getBoundingClientRect().top - 420], [32.4, null]]);
PV.story({
  duration: 46.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 46.8, { from: 0.4 }),
  screenPoses: { MAP: [955, 600, 1.62], PAIRS: [900, 600, 1.75], CHECK: [840, 640, 1.9], GATE: [860, 520, 1.6], ROW: [830, 560, 2.0], APPLY: [1130, 700, 1.75] },
  screenCam: [[0, "F"], [1.2, "F"], [2.3, "MAP"], [6.4, "MAP"], [7.4, "PAIRS"], [15.6, "PAIRS"], [16.8, "CHECK"], [32.58, "CHECK"], [32.6, "GATE"], [36.2, "GATE"], [37.2, "ROW"], [43.0, "ROW"], [43.8, "APPLY"], [46.8, "APPLY"]],
  voice: [[0.5, "h01"], [6.0, "h02"], [16.0, "h03"], [20.0, "h04"], [32.4, "h05"], [43.2, "h06"]],
  // the link opens the gate step: the wait lands on it before the frame is filmed
  tracks(s) { page(s); if (s > 32.6) toGate(); rows(s); },
  cues: [
    [0.3, { do: "cursor", show: true }],
    [3.0, { do: "move", to: [1440, 760], dur: 1.2 }],
    [8.2, { do: "ring", sel: UI.heat(["B cell"], ["CD20"]), dur: 1.9, focus: false }],
    [8.0, { do: "move", to: beside(UI.heat(["B cell"], ["CD20"]), 8, 6), dur: 0.7 }],
    [10.5, { do: "ring", sel: UI.heat(["Endothelial"], ["CD31"]), dur: 1.9, focus: false }],
    [10.2, { do: "move", to: beside(UI.heat(["Endothelial"], ["CD31"]), 8, 5), dur: 0.7 }],
    [12.8, { do: "ring", sel: UI.heat(["Treg"], ["FOXP3"]), dur: 2.2, focus: false }],
    [12.5, { do: "move", to: beside(UI.heat(["Treg"], ["FOXP3"]), 8, 5), dur: 0.7 }],
    [16.6, { do: "move", to: [1230, 860], dur: 1.0 }],
    [20.4, { do: "ring", sel: li("CD3 was read"), dur: 2.6, focus: false }],
    [23.3, { do: "ring", sel: li("CD20 was read"), dur: 2.4, focus: false }],
    [26.2, { do: "ring", sel: li("CD4 was read"), dur: 2.0, focus: false }],
    ...PV.tap(30.6, vis(".sm-check-gate", "CD3e"), { move: 0.9 }),
    [32.6, { do: "wait", until: () => { if (!drawn()) return false; toGate(); return true; }, label: "gate step open", max: 60 }],
    ...PV.tap(33.2, UI.mark("CD45"), { move: 0.7 }),
    [35.0, { do: "move", to: [1000, 560], dur: 1.0 }],
    [37.8, { do: "ring", sel: UI.imageRow("CRC_39"), dur: 2.0, focus: false }],
    [38.6, { do: "move", to: UI.bar("CRC_39"), dur: 0.9 }],
    [40.4, { do: "down" }],
    [40.5, { do: "move", to: UI.barAt("CRC_39", 6.6), dur: 1.7 }],
    [42.4, { do: "up" }],
    ...PV.tap(43.4, UI.applyGates, { move: 1.0 }),
  ],
});
