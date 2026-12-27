// How large the zone is in each image. Narration f01. State P2
PV.story({
  duration: 15.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 15.4),
  screenPoses: { SIDE: [1130, 400, 1.3], RES: [950, 400, 1.45] },
  screenCam: [[0, "SIDE"], [2.6, "SIDE"], [3.6, "RES"], [15.4, "RES"]],
  voice: [[0.5, "f01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(PROX), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the step", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    ...PV.tap(0.8, UI.view("Scores"), { move: 0.7 }), [2.4, { do: "wait", until: drawn(/% of cells in the zone/), label: "Scores", max: 90 }], [2.5, { do: "move", to: [1520, 900], dur: 0.6 }],
    [4.1, { do: "ring", sel: key(/^Of all cells/), dur: 2.3, focus: false }], [6.7, { do: "ring", sel: key(/^Of the chosen/), dur: 2.2, focus: false }],
  ],
});
