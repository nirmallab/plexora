// The interactions compared agree. Narration h09. State C4
PV.story({
  duration: 10.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 10.6, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.4], ROW: [900, 330, 1.75] },
  screenCam: [[0, "RES"], [2.2, "RES"], [3.4, "ROW"], [10.6, "ROW"]],
  voice: [[0.5, "h09"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1240, 640], dur: 0.05 }],
    [3.0, { do: "ring", sel: UI.line(COMP, "Epithelial next to Macrophage"), dur: 7.0, focus: false }],
  ],
});
