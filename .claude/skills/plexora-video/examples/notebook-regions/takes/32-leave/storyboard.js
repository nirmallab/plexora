// The tumor cells left out, run again. Narration d02 (it runs on into 34-again). State R1
PV.story({
  duration: 14.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 14.2, { from: -1 }),
  screenPoses: { TOP: [950, 340, 1.55] },
  screenCam: [[0, "TOP"], [14.2, "TOP"]],
  voice: [[0.5, "d02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMPO), 140)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the step", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    ...PV.tap(1.2, UI.gear, { move: 0.8 }), [2.8, { do: "wait", until: () => !!step(COMPO)()?.querySelector(".sm-form-label")?.offsetParent, label: "the settings", max: 60 }],
    ...PV.tap(3.1, pickIn(COMPO, "Leave out"), { move: 0.6 }), opened(4.45, UI.choice("Epithelial")), ...PV.tap(4.5, UI.choice("Epithelial"), { move: 0.5, ring: false }), ...PV.tap(5.6, UI.close, { move: 0.5, ring: false }),
    [7.0, { do: "ring", sel: UI.row(COMPO, "Leave out"), dur: 4.4, focus: false }],
    ...PV.tap(12.0, within(COMPO, "button", /^Run as v2$/), { move: 0.8, ring: false }),
  ],
});
