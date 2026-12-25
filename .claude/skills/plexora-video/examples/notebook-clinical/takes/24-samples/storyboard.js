// The patients behind it: CD8 T cells in Samples. Narration c05. State P1
PV.story({
  duration: 14.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 14.4, { from: -1 }),
  screenPoses: { RES: [950, 330, 1.55], SIDE: [1205, 380, 1.4], DOT: [950, 370, 1.5] },
  screenCam: [[0, "RES"], [0.4, "RES"], [1.4, "SIDE"], [5.6, "SIDE"], [6.6, "DOT"], [14.4, "DOT"]],
  voice: [[0.6, "c05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(ASSOC), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    ...PV.tap(0.8, UI.view("Samples"), { move: 1.0 }),
    [2.6, { do: "wait", until: drawn(/B cell in each patient/), label: "Samples", max: 60 }],
    ...PV.tap(2.8, UI.side("Cell type"), { move: 0.8 }), ...PV.tap(4.2, UI.opt("CD8 T cell"), { move: 0.6, ring: false }),
    [5.4, { do: "wait", until: drawn(/CD8 T cell in each patient/), label: "CD8 T cells", max: 60 }],
    [5.9, { do: "move", to: [1240, 760], dur: 0.9 }],
    [6.0, { do: "ring", sel: UI.data("high", -0.28, 0.28, 0.04, 0.11), dur: 2.6, focus: false }],
    [9.4, { do: "ring", sel: UI.data("low", -0.28, 0.28, -0.004, 0.022), dur: 3.4, focus: false }],
  ],
});
