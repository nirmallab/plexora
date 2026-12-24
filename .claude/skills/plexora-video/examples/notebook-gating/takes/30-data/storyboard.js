// Back in the notebook: the gates set on the images, Auto gate for the four markers left, the images looked through,
// CD45RO's gate in CRC_27 dragged to the dip between its two hills, and Apply gates. Narration d01-d05. State D
const filled = () => /gated in/.test(document.querySelector(".sm-gate-say")?.textContent || "") && !!UI.bar("CRC_27")()?.offsetParent;
const page = scrollEl(UI.main, [[0, 0], [12.7, 360]], 1.0), rows = scrollEl(".sm-gate-rows", [[21.6, 0], [21.7, 160]], 0.9);
PV.story({
  duration: 34.5, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 34.5, { from: 0.4 }),
  screenPoses: { TOP: [960, 470, 1.62], ROWS: [790, 560, 2.0], ROW: [900, 640, 2.3], APPLY: [1130, 700, 1.75] },
  screenCam: [[0, "F"], [1.2, "F"], [2.3, "TOP"], [12.6, "TOP"], [13.8, "ROWS"], [24.6, "ROWS"], [25.8, "ROW"], [32.0, "ROW"], [32.8, "APPLY"], [34.5, "APPLY"]],
  voice: [[0.5, "d01"], [7.6, "d02"], [13.0, "d03"], [18.9, "d04"], [31.6, "d05"]],
  tracks(s) { page(s); rows(s); },
  cues: [
    [0.2, { do: "cursor", show: true }],
    [2.6, { do: "ring", sel: ".sm-gate-headline", dur: 1.4, focus: false }],
    [3.6, { do: "ring", sel: ".sm-gate-legend", dur: 3.0, focus: false }],
    [2.4, { do: "move", to: [1000, 620], dur: 1.0 }],
    ...PV.tap(8.4, UI.autoGate, { move: 1.0 }),
    [9.9, { do: "wait", until: filled, label: "auto gate", max: 90 }],
    [10.2, { do: "ring", sel: ".sm-gate-legend", dur: 2.0, focus: false }],
    [12.6, { do: "move", to: [1010, 520], dur: 1.0 }],
    [15.4, { do: "move", to: () => { const r = UI.bar("CRC_16")().getBoundingClientRect(); return [r.left + 330, r.top + 10]; }, dur: 1.6 }],
    [19.2, { do: "ring", sel: UI.gateTab("Check"), dur: 2.4, focus: false }],
    [22.6, { do: "ring", sel: UI.imageRow("CRC_27"), dur: 3.4, focus: false }],
    [25.4, { do: "move", to: UI.bar("CRC_27"), dur: 1.0 }],
    [28.0, { do: "down" }],
    [28.2, { do: "move", to: UI.barAt("CRC_27", 6.07), dur: 2.0 }],
    [30.4, { do: "up" }],
    [30.8, { do: "move", to: [1010, 700], dur: 0.7 }],
    ...PV.tap(32.0, UI.applyGates, { move: 1.0 }),
  ],
});
