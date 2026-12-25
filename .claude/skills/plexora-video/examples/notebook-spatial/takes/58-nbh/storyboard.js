// The neighborhoods compared. Narration h10. State C5
PV.story({
  duration: 7.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 7.6, { from: -1 }),
  screenPoses: { RES: [950, 380, 1.45], ROW: [920, 320, 1.65] },
  screenCam: [[0, "RES"], [1.2, "RES"], [2.4, "ROW"], [7.6, "ROW"]],
  voice: [[0.5, "h10"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1240, 600], dur: 0.05 }],
    [2.2, { do: "ring", sel: UI.line(COMP, "CD4 T cell"), dur: 4.8, focus: false }],
  ],
});
