// Against chance nothing passes: how many, not where; and macrophages, a lead. Narration g06 g07. State D3
TOOL = COMP;
PV.story({
  duration: 28.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 28.2, { from: -1 }),
  screenPoses: { RES: [950, 340, 1.5] },
  screenCam: [[0, "RES"], [28.2, "RES"]],
  voice: [[0.5, "g06"], [13.8, "g07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 900], dur: 0.05 }],
    [0.6, { do: "ring", sel: UI.pcol, dur: 1.6, focus: false }],
    [2.6, { do: "ring", sel: UI.line(COMP, "Epithelial to CD8 T cell"), dur: 9.6, focus: false }],
    [14.2, { do: "ring", sel: UI.line(COMP, "Epithelial to Macrophage"), dur: 10.4, focus: false }],
  ],
});
