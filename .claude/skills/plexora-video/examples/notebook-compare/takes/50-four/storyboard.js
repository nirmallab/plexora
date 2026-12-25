// Four groups: every patient, and one p for the row. Narration g01-g03. State T1
PV.story({
  duration: 30.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 30.6),
  screenPoses: { RES: [950, 390, 1.45], SIDE: [1205, 380, 1.3], DOT: [950, 360, 1.55], P: [1060, 330, 1.7] },
  screenCam: [[0, "RES"], [5.8, "RES"], [6.8, "SIDE"], [8.4, "SIDE"], [9.4, "DOT"], [17.6, "DOT"], [18.8, "P"], [23.4, "P"], [30.6, "DOT"]],
  voice: [[0.5, "g01"], [8.6, "g02"], [18.3, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [2.8, { do: "ring", sel: UI.zone("grades", -0.01, 1.01, 1.01, 1.12), dur: 3.0, focus: false }],
    ...PV.tap(6.2, UI.view("Samples"), { move: 1.0 }),
    [8.0, { do: "wait", until: drawn(/CD8 T cell in each patient/), label: "Samples", max: 60 }],
    [8.6, { do: "move", to: [1240, 780], dur: 1.0 }],
    [18.6, { do: "ring", sel: UI.said(/All 4 groups/), dur: 2.8, focus: false }],
    [21.6, { do: "ring", sel: UI.data("marked", 2.65, 3.35, 0.022, 0.112), dur: 2.6, focus: false }],
  ],
});
