// Three groups, neighborhoods: B cells with CD4 T cells. Narration f08. State G3
PV.story({
  duration: 13.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 13.2, { from: -1 }),
  screenPoses: { RES: [950, 360, 1.5], SIDE: [1205, 380, 1.3], DOT: [950, 360, 1.55] },
  screenCam: [[0, "RES"], [3.2, "RES"], [4.2, "SIDE"], [5.6, "SIDE"], [6.6, "DOT"], [13.2, "DOT"]],
  voice: [[0.4, "f08"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [1.0, { do: "ring", sel: UI.line(COMP, "B cell + CD4 T cell"), dur: 2.4, focus: false }],
    ...PV.tap(3.2, UI.view("Samples"), { move: 1.0 }),
    [5.0, { do: "wait", until: drawn(/in each patient/), label: "Samples", max: 60 }],
    [5.6, { do: "move", to: [1240, 780], dur: 1.0 }],
    [5.8, { do: "ring", sel: UI.data("rec", 1.7, 2.3, -0.004, 0.038), dur: 1.8, focus: false }],
    [7.8, { do: "ring", sel: UI.said(/All 3 groups/), dur: 4.2, focus: false }],
  ],
});
