// The blue row, and the gray squares. Narration c04 c05. State J1
PV.story({
  duration: 24.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 24.4, { from: -1 }),
  screenPoses: { MAT: [770, 420, 2.05], TOP: [760, 390, 2.0] },
  screenCam: [[0, "MAT"], [12.2, "MAT"], [13.4, "TOP"], [24.4, "TOP"]],
  voice: [[0.5, "c04"], [12.8, "c05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 760], dur: 0.05 }],
    [1.4, { do: "ring", sel: UI.line(INTER, "Epithelial"), dur: 4.8, focus: false }],
    [6.6, { do: "move", to: UI.square(INTER, "Epithelial", "Treg"), dur: 1.0 }],
    [7.6, { do: "ring", sel: UI.box(INTER, "Epithelial", "Treg"), dur: 4.0, focus: false }],
    [12.4, { do: "move", to: [1190, 760], dur: 0.9 }],
    [13.4, { do: "ring", sel: UI.box(INTER, "CD4 T cell", "Endothelial"), dur: 3.4, focus: false }],
    [17.4, { do: "ring", sel: UI.box(INTER, "Endothelial", "Smooth muscle cell"), dur: 5.0, focus: false }],
  ],
});
