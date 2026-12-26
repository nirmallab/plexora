// Every marker in every cell type: the colors, the middle patient, the outlines, three squares. Narration c01 c02 c03. State G1
PV.story({
  duration: 40.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 40.0),
  screenPoses: { RES: [950, 445, 1.45], MAT: [930, 452, 1.62] },
  screenCam: [[0, "RES"], [10.4, "RES"], [11.6, "MAT"], [40.0, "MAT"]],
  voice: [[0.5, "c01"], [10.7, "c02"], [22.3, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(GRAD)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.names, dur: 1.2, focus: false }], [2.2, { do: "ring", sel: UI.zone("under", 0, 1.0, 1, 1.2), dur: 1.4, focus: false }],
    [4.0, { do: "ring", sel: UI.bar(GRAD), dur: 3.8, focus: false }], [8.2, { do: "ring", sel: UI.box(GRAD, "CD45", "CD8 T cell"), dur: 2.0, focus: false }],
    [17.0, { do: "ring", sel: UI.box(GRAD, "SMA", "Smooth muscle cell"), dur: 4.4, focus: false }], [17.6, { do: "ring", sel: UI.box(GRAD, "CD31", "Endothelial"), dur: 3.8, focus: false }],
    [22.8, { do: "ring", sel: UI.box(GRAD, "PD-L1", "Macrophage"), dur: 3.6 }], [26.7, { do: "ring", sel: UI.box(GRAD, "PD-1", "CD4 T cell"), dur: 2.8 }],
    [30.0, { do: "ring", sel: UI.box(GRAD, "CD163", "Macrophage"), dur: 8.4 }],
  ],
});
