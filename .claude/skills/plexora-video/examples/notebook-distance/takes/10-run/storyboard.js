// Spatial distance: what it reads, what it keeps, the shuffles and the patients, run. Narration b01-b04. State A
const done = () => { const g = UI.plot(DIST)(); return !!g?.querySelector(".main-svg") && !!within(DIST, "button", /^Rerun$/)(); };
PV.story({
  duration: 44.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 44.2),
  screenPoses: { LIST: [487, 760, 1.97], FORM: [950, 340, 1.6], MORE: [950, 400, 1.6], RES: [950, 380, 1.45] },
  screenCam: [[0, "LIST"], [2.6, "LIST"], [3.7, "FORM"], [17.4, "FORM"], [18.6, "MORE"], [41.6, "MORE"], [41.7, "RES"], [44.2, "RES"]],
  voice: [[0.5, "b01"], [6.0, "b02"], [16.9, "b03"], [33.1, "b04"]],
  tracks: scrollEl(UI.main, [[0, null], [2.7, scrollTo(step(DIST), 140)], [41.62, scrollTo(step(DIST), 110)]], [1.0, 0.03]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.8, UI.tool("distance"), { move: 1.0 }),
    [2.5, { do: "wait", until: () => !!UI.row(DIST, "Summary")(), label: "step added", max: 30 }],
    [3.9, { do: "ring", sel: UI.row(DIST, "Cell labels"), dur: 1.6, focus: false }],
    [6.4, { do: "ring", sel: UI.row(DIST, "Summary"), dur: 8.6, focus: false }],
    ...PV.tap(17.0, () => within(DIST, "button", /^More settings/)(), { move: 0.9 }),
    [19.0, { do: "ring", sel: UI.row(DIST, "Shuffles"), dur: 8.0, focus: false }],
    ...PV.tap(33.5, UI.pick("Count each"), { move: 0.8 }), ...PV.tap(35.0, UI.opt("patient"), { move: 0.6, ring: false }),
    [36.4, { do: "ring", sel: UI.row(DIST, "Count each"), dur: 2.6, focus: false }],
    ...PV.tap(39.4, within(DIST, "button", /^Measure distances/), { move: 0.9 }),
    [41.6, { do: "wait", until: done, label: "distance", max: 300 }],
  ],
});
