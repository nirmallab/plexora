// The markers' result, and why it is weaker. Narration d02. State C2
PV.story({
  duration: 8.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 8.6, { from: -1 }),
  screenPoses: { RES: [950, 390, 1.5], ROW: [950, 330, 1.7] },
  screenCam: [[0, "RES"], [1.6, "RES"], [2.8, "ROW"], [8.6, "ROW"]],
  voice: [[0.4, "d02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [2.0, { do: "ring", sel: UI.line(COMP, "CD3e"), dur: 5.6, focus: false }], [2.4, { do: "ring", sel: UI.line(COMP, "CD8a"), dur: 5.2, focus: false }],
  ],
});
