// Eight neighborhoods: none passes, but closer. Narration e06. State C4
PV.story({
  duration: 10.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 10.6, { from: -1 }),
  screenPoses: { RES: [950, 330, 1.6], ROW: [950, 300, 1.75] },
  screenCam: [[0, "RES"], [3.0, "RES"], [4.2, "ROW"], [10.6, "ROW"]],
  voice: [[0.5, "e06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [4.0, { do: "ring", sel: UI.line(COMP, "B cell + CD4 T cell"), dur: 5.6, focus: false }],
  ],
});
