// Against chance: read across, the colors, and the diagonal as a check. Narration c01 c02. State D1
PV.story({
  duration: 29.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 29.4),
  screenPoses: { RES: [950, 380, 1.45], MAT: [760, 400, 1.95] },
  screenCam: [[0, "RES"], [1.0, "RES"], [2.2, "MAT"], [29.4, "MAT"]],
  voice: [[0.5, "c01"], [17.0, "c02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 760], dur: 0.05 }],
    [2.6, { do: "ring", sel: UI.line(DIST, "CD4 T cell", 1), dur: 1.8, focus: false }],
    [4.6, { do: "move", to: UI.square(DIST, "CD4 T cell", "Epithelial"), dur: 0.9 }], [5.4, { do: "ring", sel: UI.box(DIST, "CD4 T cell", "Epithelial"), dur: 3.4, focus: false }],
    [9.0, { do: "move", to: [1190, 760], dur: 0.8 }], [9.2, { do: "ring", sel: UI.bar(DIST), dur: 6.6, focus: false }],
    [17.4, { do: "ring", sel: UI.box(DIST, "B cell", "B cell"), dur: 0.9, focus: false }], [18.2, { do: "ring", sel: UI.box(DIST, "CD8 T cell", "CD8 T cell"), dur: 0.9, focus: false }], [19.0, { do: "ring", sel: UI.box(DIST, "Macrophage", "Macrophage"), dur: 0.9, focus: false }], [19.8, { do: "ring", sel: UI.box(DIST, "Treg", "Treg"), dur: 0.9, focus: false }],
    [20.4, { do: "move", to: UI.square(DIST, "Endothelial", "Endothelial"), dur: 0.9 }], [21.2, { do: "ring", sel: UI.box(DIST, "Endothelial", "Endothelial"), dur: 5.6, focus: false }],
  ],
});
