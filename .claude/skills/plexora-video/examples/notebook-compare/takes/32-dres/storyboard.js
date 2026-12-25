// The distances' result: 121 pairs, none passes. Narration e02-e04. State C3
PV.story({
  duration: 29.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 29.2, { from: -1 }),
  screenPoses: { RES: [950, 430, 1.4], ROW: [950, 330, 1.65], P: [1010, 400, 1.55] },
  screenCam: [[0, "RES"], [2.6, "RES"], [3.8, "ROW"], [10.6, "ROW"], [11.8, "P"], [19.6, "P"], [29.2, "RES"]],
  voice: [[0.4, "e02"], [11.2, "e03"], [20.6, "e04"]],
  captions: [[11.4, 19.6, "The 20 clearest of 121 pairs"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [3.6, { do: "ring", sel: UI.line(COMP, "Epithelial to Macrophage"), dur: 6.6, focus: false }],
    [12.0, { do: "ring", sel: UI.pcol, dur: 6.8, focus: false }],
  ],
});
