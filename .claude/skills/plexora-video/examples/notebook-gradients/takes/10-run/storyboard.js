// Distance gradients: where it is, what it measures from, the markers, the cell types, how far, run. Narration b01-b05. State A
const done = () => { const g = UI.plot(GRAD)(); return !!g?.querySelector(".main-svg") && !!within(GRAD, "button", /^Rerun$/)(); };
const list = scrollEl(".sm-tools", [[0, 0], [0.6, () => { const e = document.querySelector(".sm-tools"); return e.scrollHeight - e.clientHeight; }]], 0.9);
const page = scrollEl(UI.main, [[0, null], [7.0, scrollTo(step(GRAD), 140)], [58.92, scrollTo(step(GRAD), 110)]], [1.0, 0.03]);
const farthest = UI.number(GRAD, "Farthest distance");
PV.story({
  duration: 61.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 61.6),
  screenPoses: { LIST: [487, 760, 1.97], LIB: [960, 540, 1.12], CARD: [1160, 620, 1.7], FORM: [950, 340, 1.6], PICK: [950, 420, 1.5], MORE: [950, 440, 1.6], RES: [950, 440, 1.45] },
  screenCam: [[0, "LIST"], [2.9, "LIST"], [3.8, "LIB"], [4.2, "LIB"], [5.2, "CARD"], [6.7, "CARD"], [7.7, "FORM"], [10.6, "FORM"], [11.6, "PICK"], [15.0, "PICK"], [16.0, "FORM"], [37.6, "FORM"], [38.8, "MORE"], [58.9, "MORE"], [59.0, "RES"], [61.6, "RES"]],
  voice: [[0.5, "b01"], [15.8, "b02"], [27.8, "b03"], [37.4, "b04"], [49.3, "b05"]],
  tracks(s) { list(s); page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.5, vis(".sm-tools button, .sm-tools a, .sm-tools [role=button]", /^Advanced analysis/), { move: 1.0 }),
    ...PV.tap(4.5, vis('button[aria-label="Add Distance gradients"]'), { move: 1.2 }),
    [6.7, { do: "wait", until: () => !!UI.pickIn("Structure")(), label: "step added", max: 90 }], [6.9, { do: "move", to: [1190, 700], dur: 0.8 }],
    [8.2, { do: "ring", sel: UI.row(GRAD, "Measure from"), dur: 2.6, focus: false }],
    ...PV.tap(10.9, UI.pickIn("Structure"), { move: 0.7 }), ...PV.tap(12.4, UI.choice("Epithelial"), { move: 0.6, ring: false }), ...PV.tap(14.0, vis(".sm-ui-picker .sm-ui-pop-x"), { move: 0.5, ring: false }),
    [16.4, { do: "ring", sel: UI.row(GRAD, "Structure"), dur: 3.4, focus: false }], [20.6, { do: "ring", sel: UI.row(GRAD, "Measure from"), dur: 6.2, focus: false }],
    [28.2, { do: "ring", sel: UI.row(GRAD, "Markers"), dur: 2.8, focus: false }], [31.6, { do: "ring", sel: UI.row(GRAD, "Cell types"), dur: 4.4, focus: false }],
    ...PV.tap(37.4, () => within(GRAD, "button", /^More settings/)(), { move: 0.8 }),
    ...PV.tap(39.4, farthest, { move: 0.8 }), [40.7, { do: "call", fn: setField(farthest) }], [40.9, { do: "type", text: "300", cps: 6 }], [41.7, { do: "call", fn: () => { document.activeElement.blur(); } }],
    [42.2, { do: "ring", sel: UI.row(GRAD, "Farthest distance"), dur: 5.8, focus: false }], [42.4, { do: "move", to: [1400, 660], dur: 0.9 }],
    [49.7, { do: "ring", sel: UI.row(GRAD, "Distance bins"), dur: 2.6, focus: false }], [52.7, { do: "ring", sel: UI.row(GRAD, "Nearest distance"), dur: 3.4, focus: false }],
    ...PV.tap(57.4, within(GRAD, "button", /^Compute gradients$/), { move: 0.9 }),
    [58.9, { do: "wait", until: done, label: "gradients", max: 600 }], [59.2, { do: "move", to: [1240, 940], dur: 0.8 }],
  ],
});
