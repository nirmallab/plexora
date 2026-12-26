// Neighborhood detection: the labels, how far, how many, count each patient, run. Narration b01-b05. State A
const done = () => { const g = UI.plot(NICHE)(); return !!g?.querySelector(".main-svg") && !!within(NICHE, "button", /^Rerun$/)(); };
PV.story({
  duration: 52.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 52.4),
  screenPoses: { LIST: [487, 790, 1.97], FORM: [950, 340, 1.6], RES: [950, 380, 1.45] },
  screenCam: [[0, "LIST"], [2.6, "LIST"], [3.7, "FORM"], [50.0, "FORM"], [50.1, "RES"], [52.4, "RES"]],
  voice: [[0.5, "b01"], [5.8, "b02"], [18.4, "b03"], [32.2, "b04"], [40.8, "b05"]],
  tracks: scrollEl(UI.main, [[0, null], [2.7, scrollTo(step(NICHE), 140)], [50.02, scrollTo(step(NICHE), 110)]], [1.0, 0.03]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.8, UI.tool("neighborhoods"), { move: 1.0 }),
    [2.5, { do: "wait", until: () => !!UI.number(NICHE, "Radius")(), label: "step added", max: 60 }],
    [3.4, { do: "ring", sel: UI.row(NICHE, "Cell labels"), dur: 1.9, focus: false }],
    [6.4, { do: "ring", sel: UI.row(NICHE, "Neighbors"), dur: 1.6, focus: false }],
    ...PV.tap(8.4, within(NICHE, "button", /^Nearest cells$/), { move: 0.8 }), ...PV.tap(10.0, within(NICHE, "button", /^Within a radius$/), { move: 0.6 }),
    [11.2, { do: "move", to: UI.number(NICHE, "Radius"), dur: 0.7 }], [12.0, { do: "click" }],
    [12.2, { do: "call", fn: setField(UI.number(NICHE, "Radius")) }], [12.5, { do: "type", text: "92", cps: 5 }],
    [13.4, { do: "move", to: [1340, 620], dur: 0.8 }], [14.4, { do: "ring", sel: UI.row(NICHE, "Radius"), dur: 3.4, focus: false }],
    [20.6, { do: "ring", sel: UI.row(NICHE, "Neighborhoods"), dur: 10.8, focus: false }],
    [36.8, { do: "move", to: UI.number(NICHE, "Neighborhoods"), dur: 0.9 }], [38.2, { do: "click" }],
    [38.4, { do: "call", fn: setField(UI.number(NICHE, "Neighborhoods")) }], [39.0, { do: "type", text: "12", cps: 5 }],
    ...PV.tap(40.7, () => within(NICHE, "button", /^More settings/)(), { move: 0.8 }),
    ...PV.tap(42.2, UI.pick("Count each"), { move: 0.7 }), ...PV.tap(43.7, UI.opt("patient"), { move: 0.5, ring: false }),
    [45.0, { do: "ring", sel: UI.row(NICHE, "Count each"), dur: 2.4, focus: false }],
    ...PV.tap(47.5, within(NICHE, "button", /^Find neighborhoods/), { move: 1.0 }),
    [50.0, { do: "wait", until: done, label: "neighborhoods", max: 400 }],
  ],
});
