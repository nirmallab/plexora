// How many of each cell: the differences, then every patient. Narration h03 h04. State C1
PV.story({
  duration: 18.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 18.0, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.45], ROW: [900, 330, 1.7], SIDE: [1130, 420, 1.3] },
  screenCam: [[0, "RES"], [2.6, "RES"], [3.8, "ROW"], [9.4, "ROW"], [10.6, "SIDE"], [12.4, "SIDE"], [13.4, "RES"], [18.0, "RES"]],
  voice: [[0.5, "h03"], [12.8, "h04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 640], dur: 0.05 }],
    [3.6, { do: "ring", sel: UI.line(COMP, "CD8 T cell"), dur: 5.4, focus: false }],
    ...PV.tap(10.4, UI.view("Samples"), { move: 1.1 }),
    [12.2, { do: "wait", until: () => /CD8 T cell in each sample/.test(step(COMP)().innerText), label: "Samples", max: 60 }],
    [12.6, { do: "move", to: [1190, 760], dur: 0.9 }],
  ],
});
