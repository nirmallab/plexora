// The interactions against chance. Narration f03 f04. State I1
PV.story({
  duration: 22.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 22.6),
  screenPoses: { RES: [830, 480, 1.35], MAT: [800, 430, 1.8] },
  screenCam: [[0, "RES"], [0.4, "RES"], [1.6, "MAT"], [22.6, "MAT"]],
  voice: [[0.4, "f03"], [8.4, "f04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1190, 640], dur: 0.05 }],
    [1.9, { do: "ring", sel: UI.bar(INTER), dur: 2.8, focus: false }],
    [5.2, { do: "ring", sel: UI.box(INTER, "Immune", "Treg"), dur: 2.4, focus: false }],
    [8.2, { do: "move", to: UI.square(INTER, "Endothelial", "Endothelial"), dur: 1.1 }],
    [9.4, { do: "ring", sel: UI.box(INTER, "Endothelial", "Endothelial"), dur: 5.0, focus: false }],
    [15.0, { do: "move", to: UI.square(INTER, "CD4 T cell", "Epithelial"), dur: 1.1 }],
    [16.2, { do: "ring", sel: UI.box(INTER, "CD4 T cell", "Epithelial"), dur: 5.4, focus: false }],
  ],
});
