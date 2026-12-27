// Compare groups on the composition: repair status, each patient once. Narration g01. State R3
TOOL = COMP;
PV.story({
  duration: 16.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 16.8),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55], LOW: [950, 400, 1.4] },
  screenCam: [[0, "LIST"], [3.9, "LIST"], [4.8, "FORM"], [10.6, "FORM"], [11.4, "LOW"], [16.8, "LOW"]],
  voice: [[0.5, "g01"]],
  captions: [[8.2, 11.1, "dMMR: repair is broken · pMMR: repair works"]],
  tracks: scrollEl(UI.main, [[0, null], [4.0, scrollTo(step(COMP), 140)]], 0.7),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(2.5, UI.tool("compare"), { move: 0.9 }),
    [3.9, { do: "wait", until: () => !!within(COMP, "button", /^A spatial result$/)(), label: "step added", max: 30 }],
    ...PV.tap(4.7, within(COMP, "button", /^A spatial result$/), { move: 0.4 }),
    [5.6, { do: "wait", until: () => !!UI.pick("Spatial step")(), label: "the spatial steps", max: 30 }], ...PV.tap(5.7, UI.pick("Spatial step"), { move: 0.4 }),
    opened(6.65, spatial(/^roiEnrichment/)), ...PV.tap(6.7, spatial(/^roiEnrichment/), { move: 0.4, ring: false }),
    ...PV.tap(7.8, UI.pick("Compare"), { move: 0.4 }), opened(8.75, UI.opt("MMR")), ...PV.tap(8.8, UI.opt("MMR"), { move: 0.4, ring: false }),
    ...PV.tap(9.8, UI.more, { move: 0.5 }), [10.8, { do: "wait", until: () => !!UI.pick("Against")(), label: "more settings", max: 30 }], ...PV.tap(10.8, UI.pick("Against"), { move: 0.4 }), opened(11.65, UI.opt("pMMR")), ...PV.tap(11.7, UI.opt("pMMR"), { move: 0.4, ring: false }),
    [12.7, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 1.4, focus: false }],
    ...PV.tap(13.9, within(COMP, "button", /^Confirm$/), { move: 0.6 }), ...PV.tap(15.2, within(COMP, "button", /^Compare groups$/), { move: 0.6 }),
  ],
});
