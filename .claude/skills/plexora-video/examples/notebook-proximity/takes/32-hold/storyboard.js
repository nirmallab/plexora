// The tumor held in place, run again. Narration d02 (it runs on into 34-again). State P1
PV.story({
  duration: 13.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 13.4),
  screenPoses: { TOP: [950, 340, 1.55] },
  screenCam: [[0, "TOP"], [13.4, "TOP"]],
  voice: [[0.5, "d02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(PROX), 140)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the step", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    ...PV.tap(1.0, UI.gear, { move: 0.8 }), [2.6, { do: "wait", until: () => !!step(PROX)()?.querySelector(".sm-form-label")?.offsetParent, label: "the settings", max: 60 }],
    ...PV.tap(2.7, pickIn(PROX, "Held in place"), { move: 0.6 }), ...PV.tap(4.1, UI.choice("Epithelial"), { move: 0.5, ring: false }), ...PV.tap(5.4, UI.close, { move: 0.5, ring: false }),
    [6.9, { do: "ring", sel: UI.row(PROX, "Held in place"), dur: 3.6, focus: false }],
    ...PV.tap(10.8, within(PROX, "button", /^Run as v2$/), { move: 0.8, ring: false }),
  ],
});
