// The matrix: its colors, its half, its diagonal. Narration c01 c02 c03. State J1
PV.story({
  duration: 37.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 37.4),
  screenPoses: { RES: [950, 380, 1.45], MAT: [760, 400, 1.95], DIAG: [770, 420, 2.05] },
  screenCam: [[0, "RES"], [1.0, "RES"], [2.2, "MAT"], [20.0, "MAT"], [21.2, "DIAG"], [37.4, "DIAG"]],
  voice: [[0.5, "c01"], [13.4, "c02"], [20.4, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 760], dur: 0.05 }],
    [6.8, { do: "ring", sel: UI.bar(INTER), dur: 5.6, focus: false }],
    [13.8, { do: "ring", sel: UI.block(INTER, "half", "Epithelial", "B cell", "Unknown", "Endothelial"), dur: 5.2, focus: false }],
    [20.8, { do: "ring", sel: UI.box(INTER, "B cell", "B cell"), dur: 1.0, focus: false }], [21.8, { do: "ring", sel: UI.box(INTER, "CD8 T cell", "CD8 T cell"), dur: 1.0, focus: false }],
    [22.8, { do: "ring", sel: UI.box(INTER, "Immune", "Immune"), dur: 1.0, focus: false }],
    [24.2, { do: "move", to: UI.square(INTER, "Endothelial", "Endothelial"), dur: 1.0 }],
    [25.2, { do: "ring", sel: UI.box(INTER, "Endothelial", "Endothelial"), dur: 7.0, focus: false }],
  ],
});
