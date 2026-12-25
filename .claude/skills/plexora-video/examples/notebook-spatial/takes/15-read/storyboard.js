// The distances against chance: what a square is, then CD4 T cells and the tumor. Narration e01 e02. State D1
PV.story({
  duration: 26.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 26.2),
  screenPoses: { RES: [830, 480, 1.35], MAT: [760, 425, 1.85] },
  screenCam: [[0, "RES"], [0.6, "RES"], [1.8, "MAT"], [26.2, "MAT"]],
  voice: [[0.5, "e01"], [9.8, "e02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 640], dur: 0.05 }],
    [2.0, { do: "ring", sel: UI.box(DIST, "Macrophage", "Treg"), dur: 1.9, focus: false }],
    [4.3, { do: "ring", sel: UI.bar(DIST), dur: 5.0, focus: false }],
    [10.2, { do: "move", to: UI.square(DIST, "CD4 T cell", "B cell"), dur: 1.0 }],
    [11.9, { do: "move", to: UI.square(DIST, "CD4 T cell", "Epithelial"), dur: 1.3 }],
    [13.4, { do: "ring", sel: UI.box(DIST, "CD4 T cell", "Epithelial"), dur: 8.5, focus: false }],
  ],
});
