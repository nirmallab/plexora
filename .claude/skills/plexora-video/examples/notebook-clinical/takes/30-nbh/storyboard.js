// The same question of the neighborhoods: B cells with CD4 T cells passes. Narration d01. State P2
PV.story({
  duration: 14.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 14.0),
  screenPoses: { RES: [950, 330, 1.5], TOP: [930, 270, 1.8] },
  screenCam: [[0, "RES"], [5.6, "RES"], [6.8, "TOP"], [14.0, "TOP"]],
  voice: [[0.6, "d01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(ASSOC), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [7.4, { do: "ring", sel: UI.line(ASSOC, "B cell + CD4 T cell"), dur: 5.6, focus: false }],
  ],
});
