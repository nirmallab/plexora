// Add Normalize, one number, run. Narration b01. State O
const done = () => !!UI.plot(NORM)()?._fullLayout && !!within(NORM, "button", /^Rerun$/)();
const page = scrollEl(UI.main, [[0, null], [2.7, scrollTo(step(NORM), 140)], [12.4, scrollTo(step(NORM), 110)]], [0.8, 0.03]);
PV.story({
  duration: 14.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 14.2),
  screenPoses: { ALL: [960, 540, 1.0], LIST: [487, 420, 1.97], FORM: [950, 340, 1.6], RES: [950, 400, 1.45] },
  screenCam: [[0, "ALL"], [0.3, "ALL"], [1.3, "LIST"], [2.3, "LIST"], [3.3, "FORM"], [12.35, "FORM"], [12.45, "RES"], [14.2, "RES"]],
  voice: [[0.5, "b01"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...hit(2.2, UI.tool("normalize"), { move: 0.9 }), [2.6, { do: "wait", until: () => !!UI.row(NORM, "Counts per cell")(), label: "step added", max: 30 }], [2.9, { do: "move", to: [1190, 640], dur: 0.8 }],
    [4.2, { do: "ring", sel: UI.row(NORM, "Counts per cell"), dur: 5.4, focus: false }],
    ...hit(11.9, within(NORM, "button", /^Normalize$/), { move: 0.9 }), [12.3, { do: "wait", until: done, label: "the counts", max: 400 }], [12.6, { do: "move", to: [1520, 880], dur: 0.8 }],
  ],
});
