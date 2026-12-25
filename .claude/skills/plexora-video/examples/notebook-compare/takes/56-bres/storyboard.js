// Each grade against Absent. The rest of g04. State T2
PV.story({
  duration: 6.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 6.2, { from: -1 }),
  screenPoses: { RES: [950, 390, 1.45], IN: [950, 370, 1.55] }, screenCam: [[0, "RES"], [6.2, "IN"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [1.6, { do: "ring", sel: UI.line(COMP, "CD8 T cell"), dur: 3.6, focus: false }],
  ],
});
