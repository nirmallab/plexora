// Nine people; add the tool, six neighbors, every gene, count each patient, run. Narration b01 b02. State A
const done = () => { const g = UI.plot(GENES)(); return !!g?.querySelector(".main-svg") && !!within(GENES, "button", /^Rerun$/)(); };
const page = scrollEl(UI.main, [[0, null], [13.4, scrollTo(step(GENES), 140)], [27.62, scrollTo(step(GENES), 110)]], [0.8, 0.03]);
PV.story({
  duration: 30.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 30.6),
  screenPoses: { ALL: [960, 540, 1.0], TOP: [560, 330, 1.7], LIST: [487, 700, 1.97], FORM: [950, 340, 1.6], RES: [950, 400, 1.45] },
  screenCam: [[0, "ALL"], [0.8, "ALL"], [2.0, "TOP"], [9.0, "TOP"], [10.1, "LIST"], [12.6, "LIST"], [13.6, "FORM"], [27.6, "FORM"], [27.7, "RES"], [30.6, "RES"]],
  voice: [[0.5, "b01"], [14.8, "b02"]],
  tracks(s) { page(s); },
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    [2.2, { do: "ring", sel: UI.item(/^9 images/), dur: 3.0, focus: false }], [7.2, { do: "ring", sel: () => step("Normalize")(), dur: 1.8, focus: false }],
    ...PV.tap(11.3, UI.tool("svg"), { move: 1.0 }),
    [13.2, { do: "wait", until: () => !!UI.row(GENES, "Neighbors")(), label: "step added", max: 30 }], [13.6, { do: "move", to: [1190, 640], dur: 0.8 }],
    [15.2, { do: "ring", sel: UI.row(GENES, "Nearest"), dur: 2.4, focus: false }], [18.0, { do: "ring", sel: UI.row(GENES, "Genes"), dur: 2.6, focus: false }],
    ...PV.tap(20.8, UI.pick("Count each"), { move: 0.7 }), ...PV.tap(22.2, UI.opt("patient"), { move: 0.5, ring: false }),
    [23.2, { do: "ring", sel: UI.row(GENES, "Count each"), dur: 2.2, focus: false }],
    ...PV.tap(26.2, within(GENES, "button", /^Find variable genes$/), { move: 0.9 }),
    [27.6, { do: "wait", until: done, label: "the ranking", max: 400 }],
  ],
});
