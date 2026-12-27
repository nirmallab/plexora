// Marker expression, Tumor against Stroma, within each cell type. Narration f01 f01b. State R2
TOOL = EXPR;
const done = () => !!UI.plot(EXPR)()?._fullLayout && !!right(UI.plot(EXPR))()?._fullLayout && !/Drawing|Reading/.test(step(EXPR)().innerText) && !!within(EXPR, "button", /^Rerun$/)();
const list = scrollEl(".sm-tools", [[0, 0]]);
PV.story({
  duration: 22.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 22.8),
  screenPoses: { LIST: [487, 760, 1.97], FORM: [950, 340, 1.55], LEFT: [800, 455, 1.5] },
  screenCam: [[0, "LIST"], [2.9, "LIST"], [3.8, "FORM"], [22.0, "FORM"], [22.2, "LEFT"], [22.8, "LEFT"]],
  voice: [[0.5, "f01"], [8.0, "f01b"]],
  tracks: scrollEl(UI.main, [[0, null], [3.0, scrollTo(step(EXPR), 140)], [22.0, scrollTo(step(EXPR), 110)]], [0.7, 0.03]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.5, UI.tool("expression"), { move: 0.8 }),
    [2.8, { do: "wait", until: () => !!UI.pick("Group by")(), label: "step added", max: 60 }],
    ...PV.tap(3.75, UI.pick("Group by"), { move: 0.4 }), opened(4.5, UI.opt("ROI")), ...PV.tap(4.55, UI.opt("ROI"), { move: 0.3, ring: false }),
    [5.2, { do: "wait", until: () => !!UI.pick("Compare")(), label: "the regions", max: 60 }],
    ...PV.tap(5.2, UI.pick("Compare"), { move: 0.3 }), opened(5.85, UI.opt("Tumor")), ...PV.tap(5.9, UI.opt("Tumor"), { move: 0.3, ring: false }),
    ...PV.tap(6.55, UI.pick("Against"), { move: 0.3 }), opened(7.25, UI.opt("Stroma")), ...PV.tap(7.3, UI.opt("Stroma"), { move: 0.3, ring: false }),
    ...PV.tap(8.2, UI.more, { move: 0.4 }), [9.1, { do: "wait", until: () => !!UI.row(EXPR, "Within each cell type")(), label: "more settings", max: 30 }],
    [9.9, { do: "ring", sel: UI.row(EXPR, "Within each cell type"), dur: 6.5, focus: false }],
    ...PV.tap(20.0, within(EXPR, "button", /^(Summarize|Compare|Test) expression$/), { move: 0.8 }), [21.4, { do: "move", to: [1520, 980], dur: 0.5 }],
    [21.95, { do: "wait", until: done, label: "the markers", max: 400 }],
  ],
});
