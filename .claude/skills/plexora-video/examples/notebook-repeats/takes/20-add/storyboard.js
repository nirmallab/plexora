// Compare groups on MMR, each image counted: the wrong way first. Narration b01. State A
PV.story({
  duration: 15.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 15.4),
  screenPoses: { LIST: [487, 806, 1.97], FORM: [950, 340, 1.55], LOW: [950, 400, 1.4] },
  screenCam: [[0, "LIST"], [1.7, "LIST"], [2.5, "FORM"], [10.2, "FORM"], [11.0, "LOW"], [15.4, "LOW"]],
  voice: [[0.5, "b01"]],
  captions: [[10.4, 13.0, "dMMR: repair is broken · pMMR: repair works"]],
  tracks: scrollEl(UI.main, [[0, null], [1.8, scrollTo(step(COMP), 140)]], 0.6),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [760, 640], dur: 0.05 }],
    ...PV.tap(0.7, UI.tool("compare"), { move: 0.7 }),
    [1.75, { do: "wait", until: () => !!UI.pick("Count each")(), label: "step added", max: 60 }],
    ...PV.tap(2.6, UI.pick("Compare"), { move: 0.4 }), opened(3.35, UI.opt("MMR")), ...PV.tap(3.4, UI.opt("MMR"), { move: 0.35, ring: false }),
    [4.2, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 2.6, focus: false }],
    ...PV.tap(8.0, UI.pick("Count each"), { move: 0.5 }), opened(9.2, UI.opt("imageid")), ...PV.tap(9.25, UI.opt("imageid"), { move: 0.4, ring: false }),
    ...PV.tap(10.2, UI.more, { move: 0.4 }), [11.0, { do: "wait", until: () => !!UI.pick("Against")(), label: "more settings", max: 30 }], ...PV.tap(11.0, UI.pick("Against"), { move: 0.35 }), opened(11.75, UI.opt("pMMR")), ...PV.tap(11.8, UI.opt("pMMR"), { move: 0.35, ring: false }),
    ...PV.tap(12.7, within(COMP, "button", /^Confirm$/), { move: 0.45 }), ...PV.tap(13.8, within(COMP, "button", /^Compare groups$/), { move: 0.5 }),
  ],
});
