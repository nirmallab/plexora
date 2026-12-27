// How large the patches are. Narration d01. State P2
PV.story({
  duration: 16.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 16.0),
  screenPoses: { SIDE: [1130, 400, 1.3], RES: [950, 400, 1.45] },
  screenCam: [[0, "SIDE"], [2.4, "SIDE"], [3.4, "RES"], [16.0, "RES"]],
  voice: [[0.5, "d01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(AGG), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the step", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    ...PV.tap(0.8, UI.view("Patch sizes"), { move: 0.7 }), [2.2, { do: "wait", until: drawn(/Patches by size/), label: "Patch sizes", max: 90 }], [2.3, { do: "move", to: [1520, 900], dur: 0.6 }],
    [4.5, { do: "ring", sel: UI.line(AGG, "Lymphocyte"), dur: 4.4, focus: false }],
    [13.0, { do: "ring", sel: UI.line(AGG, "Lymphocyte"), dur: 2.0, focus: false }],
  ],
});
