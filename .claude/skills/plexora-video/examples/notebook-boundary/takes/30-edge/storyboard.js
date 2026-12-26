// The heatmap: rows, places, colors; T cells at the outer edge, macrophages at the inner one. Narration d01 d02 d03. State K1
PV.story({
  duration: 42.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 42.0),
  screenPoses: { RES: [950, 400, 1.45], MAT: [790, 370, 1.8] },
  screenCam: [[0, "RES"], [15.2, "RES"], [16.4, "MAT"], [42.0, "MAT"]],
  voice: [[0.5, "d01"], [15.6, "d02"], [34.2, "d03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EDGE), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 800], dur: 0.05 }],
    [1.8, { do: "ring", sel: UI.names, dur: 1.5, focus: false }], [3.5, { do: "ring", sel: UI.zone("under", 0, 1.0, 1, 1.12), dur: 1.5, focus: false }],
    [5.1, { do: "ring", sel: UI.block(EDGE, "in", "B cell", "Inside", "Unknown", "Inside"), dur: 1.1, focus: false }], [6.4, { do: "ring", sel: UI.block(EDGE, "ie", "B cell", "Inner edge", "Unknown", "Inner edge"), dur: 1.2, focus: false }], [7.8, { do: "ring", sel: UI.block(EDGE, "oe", "B cell", "Outer edge", "Unknown", "Outer edge"), dur: 1.2, focus: false }],
    [9.2, { do: "ring", sel: UI.bar(EDGE), dur: 2.6, focus: false }], [12.2, { do: "ring", sel: UI.box(EDGE, "Smooth muscle cell", "Outer edge"), dur: 2.6, focus: false }],
    [16.0, { do: "ring", sel: UI.block(EDGE, "oe", "B cell", "Outer edge", "Unknown", "Outer edge"), dur: 1.2, focus: false }], [17.4, { do: "ring", sel: UI.box(EDGE, "CD4 T cell", "Outer edge"), dur: 8.6, focus: false }],
    [26.4, { do: "ring", sel: UI.box(EDGE, "CD8 T cell", "Outer edge"), dur: 3.0, focus: false }], [29.6, { do: "ring", sel: UI.block(EDGE, "tc", "CD4 T cell", "Outer edge", "CD8 T cell", "Outer edge"), dur: 4.0, focus: false }],
    [34.9, { do: "ring", sel: UI.box(EDGE, "Macrophage", "Inner edge"), dur: 6.0, focus: false }],
  ],
});
