// Use these names, and one of them typed over. Narration f03. State N2
PV.story({
  duration: 10.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 10.6, { from: -1 }),
  screenPoses: { LOW: [900, 560, 1.6], FORM: [950, 470, 1.55], ROW: [900, 540, 1.7] },
  screenCam: [[0, "LOW"], [2.6, "LOW"], [3.6, "FORM"], [5.0, "FORM"], [6.0, "ROW"], [10.6, "ROW"]],
  voice: [[0.5, "f03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(UI.nhead("Neighborhood"), 235)], [2.5, scrollTo(step(NAME), 140)]], 0.9),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1525, 960], dur: 0.05 }],
    ...PV.tap(0.8, within(NICHE, "button", /^Use these names$/), { move: 0.9 }),
    [2.4, { do: "wait", until: () => !!step(NAME)() && !!UI.nameOf("domain_6")(), label: "the names", max: 60 }],
    [2.8, { do: "move", to: [1340, 900], dur: 0.8 }],
    [4.9, { do: "move", to: UI.nameOf("domain_6"), dur: 0.8 }], [5.9, { do: "click" }],
    [6.0, { do: "call", fn: setField(UI.nameOf("domain_6")) }], [6.2, { do: "type", text: "Tumor edge", cps: 9 }], [7.6, { do: "call", fn: () => UI.nameOf("domain_6")().blur() }],
    [8.0, { do: "move", to: [1340, 900], dur: 0.8 }],
  ],
});
