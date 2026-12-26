// Five pairs: the same difference, a smaller p. Narration g05 g06. State J3
TOOL = COMP;
PV.story({
  duration: 20.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 20.6, { from: -1 }),
  screenPoses: { RES: [950, 360, 1.5], TOP: [950, 270, 1.7] },
  screenCam: [[0, "RES"], [1.0, "RES"], [2.2, "TOP"], [20.6, "TOP"]],
  voice: [[0.5, "g05"], [14.0, "g06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 900], dur: 0.05 }],
    [1.4, { do: "ring", sel: UI.line(COMP, "Epithelial next to Macrophage"), dur: 4.4, focus: false }],
    [6.6, { do: "ring", sel: UI.pcol, dur: 5.6, focus: false }],
  ],
});
