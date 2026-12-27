// Add PCA & neighbors, run. Narration c02. State A
TOOL = PCAN;
const done = () => !!canvasOf() && !!within(PCAN, "button", /^Rerun$/)();
const page = scrollEl(UI.main, [[0, null], [2.7, scrollTo(step(PCAN), 140)], [16.0, scrollTo(step(PCAN), 110)]], [0.8, 0.03]);
PV.story({
  duration: 18.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 18.2, { from: -1 }),
  screenPoses: { ALL: [960, 540, 1.0], LIST: [487, 420, 1.97], FORM: [950, 340, 1.6], RES: [950, 440, 1.35] },
  screenCam: [[0, "LIST"], [2.3, "LIST"], [3.3, "FORM"], [15.95, "FORM"], [16.05, "RES"], [18.2, "RES"]],
  voice: [[0.5, "c02"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...hit(1.9, UI.tool("pca"), { move: 0.9 }), [2.4, { do: "wait", until: () => !!UI.row(PCAN, "Components")(), label: "step added", max: 30 }], [2.7, { do: "move", to: [1190, 700], dur: 0.8 }],
    [3.8, { do: "ring", sel: UI.row(PCAN, "Components"), dur: 1.8, focus: false }], [6.0, { do: "ring", sel: UI.row(PCAN, "Variable genes only"), dur: 7.6, focus: false }],
    ...hit(15.2, within(PCAN, "button", /^Run PCA & neighbors$/), { move: 0.9 }), [15.9, { do: "wait", until: done, label: "PCA and neighbors", max: 900 }], [16.2, { do: "move", to: [1520, 900], dur: 0.8 }],
  ],
});
