// Against the tissue: a row, a column, red and blue; three rows read. Narration c01 c02. State N1
PV.story({
  duration: 21.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 21.6),
  screenPoses: { RES: [950, 380, 1.45], MAT: [935, 425, 1.75] },
  screenCam: [[0, "RES"], [0.8, "RES"], [2.0, "MAT"], [21.6, "MAT"]],
  voice: [[0.5, "c01"], [12.8, "c02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1525, 900], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.line(NICHE, "domain_4"), dur: 1.4, focus: false }], [2.6, { do: "ring", sel: UI.col(NICHE, "Macrophage"), dur: 1.6, focus: false }],
    [4.6, { do: "ring", sel: UI.box(NICHE, "domain_4", "T cell"), dur: 2.6, focus: false }], [7.7, { do: "ring", sel: UI.box(NICHE, "domain_10", "Endothelial"), dur: 1.4, focus: false }],
    [9.3, { do: "ring", sel: UI.bar(NICHE), dur: 3.0, focus: false }],
    [15.4, { do: "ring", sel: UI.line(NICHE, "domain_11"), dur: 1.9, focus: false }], [17.5, { do: "ring", sel: UI.line(NICHE, "domain_8"), dur: 1.5, focus: false }],
    [19.2, { do: "ring", sel: UI.line(NICHE, "domain_3"), dur: 2.3, focus: false }],
  ],
});
