// The same test at four radii. Narration e01. State P2
PV.story({
  duration: 19.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 19.2),
  screenPoses: { SIDE: [1130, 400, 1.3], RES: [950, 400, 1.5] },
  screenCam: [[0, "SIDE"], [2.6, "SIDE"], [3.6, "RES"], [19.2, "RES"]],
  voice: [[0.5, "e01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(PROX), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the step", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    ...PV.tap(0.8, UI.view("By radius"), { move: 0.7 }), [2.4, { do: "wait", until: drawn(/radius/i), label: "By radius", max: 90 }], [2.5, { do: "move", to: [1520, 900], dur: 0.6 }],
    [3.9, { do: "ring", sel: UI.zone("x", 0, 0.99, 1, 1.06), dur: 2.8, focus: false }], [7.1, { do: "ring", sel: UI.zone("zero", 0, 0.91, 1, 0.98), dur: 1.3, focus: false }],
    [10.3, { do: "ring", sel: UI.zone("near", 0, 0.52, 0.12, 0.7), dur: 1.5, focus: false }], [16.6, { do: "ring", sel: UI.zone("all", 0, 0.52, 1, 0.94), dur: 2.0, focus: false }],
  ],
});
