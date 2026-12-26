// The column to the tumor, a quiet red, gray, and what a nest does to chance. Narration c03 c04 c05 c06. State D1
PV.story({
  duration: 57.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 57.0, { from: -1 }),
  screenPoses: { MAT: [760, 400, 1.95] },
  screenCam: [[0, "MAT"], [57.0, "MAT"]],
  voice: [[0.5, "c03"], [16.4, "c04"], [30.3, "c05"], [40.1, "c06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 760], dur: 0.05 }],
    [1.0, { do: "ring", sel: UI.column(DIST, "Epithelial"), dur: 6.8, focus: false }],
    [7.8, { do: "move", to: UI.square(DIST, "CD4 T cell", "Epithelial"), dur: 0.9 }], [8.8, { do: "ring", sel: UI.box(DIST, "CD4 T cell", "Epithelial"), dur: 6.0, focus: false }],
    [17.8, { do: "move", to: UI.square(DIST, "CD4 T cell", "Treg"), dur: 0.9 }], [18.6, { do: "ring", sel: UI.box(DIST, "CD4 T cell", "Treg"), dur: 9.6, focus: false }],
    [30.0, { do: "move", to: [1190, 760], dur: 0.8 }], [30.7, { do: "ring", sel: UI.box(DIST, "CD4 T cell", "Immune"), dur: 2.4, focus: false }], [31.2, { do: "ring", sel: UI.block(DIST, "gray", "Endothelial", "Treg", "Endothelial", "Unknown"), dur: 2.6, focus: false }],
    [40.6, { do: "ring", sel: UI.column(DIST, "Epithelial"), dur: 9.6, focus: false }],
  ],
});
