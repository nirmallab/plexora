// Cell composition split by ROI, against Stroma, each patient once. Narration c01. State R0
const done = () => !!UI.plot(COMPO)()?._fullLayout && !/Drawing|Reading/.test(step(COMPO)().innerText) && !!within(COMPO, "button", /^Rerun$/)();
const page = scrollEl(UI.main, [[0, null], [2.6, scrollTo(step(COMPO), 140)], [12.2, scrollTo(step(COMPO), 110)]], [0.7, 0.03]);
PV.story({
  duration: 13.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 13.0),
  screenPoses: { LIST: [487, 700, 1.97], FORM: [950, 340, 1.55], RES: [950, 440, 1.4] },
  screenCam: [[0, "LIST"], [2.4, "LIST"], [3.3, "FORM"], [12.0, "FORM"], [12.25, "RES"], [13.0, "RES"]],
  voice: [[0.5, "c01"]],
  tracks: page,
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(1.0, UI.tool("composition"), { move: 0.8 }),
    [2.4, { do: "wait", until: () => !!UI.pick("Split by")(), label: "step added", max: 60 }],
    ...PV.tap(3.35, UI.pick("Split by"), { move: 0.45 }), opened(4.15, UI.opt("ROI")), ...PV.tap(4.2, UI.opt("ROI"), { move: 0.35, ring: false }),
    [4.87, { do: "wait", until: () => !!UI.pick("Compare with")(), label: "the regions", max: 60 }],
    ...PV.tap(4.9, UI.pick("Compare with"), { move: 0.35 }), opened(5.6, UI.opt("Stroma")), ...PV.tap(5.65, UI.opt("Stroma"), { move: 0.35, ring: false }),
    [6.8, { do: "ring", sel: UI.row(COMPO, "Count each"), dur: 2.8, focus: false }],
    ...PV.tap(9.8, within(COMPO, "button", /^Compute composition$/), { move: 0.8 }), [11.3, { do: "move", to: [1520, 980], dur: 0.6 }],
    [12.1, { do: "wait", until: done, label: "the composition", max: 400 }],
  ],
});
