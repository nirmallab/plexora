// The settings again: Count each back to patient, and run. Narration c01. State C1
PV.story({
  duration: 11.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 11.6),
  screenPoses: { RES: [950, 440, 1.4], FORM: [950, 340, 1.55] },
  screenCam: [[0, "RES"], [1.6, "RES"], [2.4, "FORM"], [11.6, "FORM"]],
  voice: [[0.5, "c01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: result(COMP), label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    ...PV.tap(0.7, UI.gear, { move: 0.6 }), [2.0, { do: "wait", until: () => !!UI.pick("Count each")(), label: "the settings", max: 60 }],
    ...PV.tap(2.4, UI.pick("Count each"), { move: 0.5 }), opened(3.35, UI.opt("patient")), ...PV.tap(3.4, UI.opt("patient"), { move: 0.4, ring: false }),
    [4.9, { do: "ring", sel: UI.row(COMP, "Count each"), dur: 3.6, focus: false }],
    ...PV.tap(9.1, within(COMP, "button", /^Run as/), { move: 0.7 }),
  ],
});
