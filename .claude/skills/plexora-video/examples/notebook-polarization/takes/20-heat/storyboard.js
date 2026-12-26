// The heatmap: rows, columns, colors, gray, blank, lines; CD163. Narration c01 c02 c03. State K0
PV.story({
  duration: 35.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 35.0),
  screenPoses: { RES: [950, 445, 1.45], MAT: [760, 435, 1.8] },
  screenCam: [[0, "RES"], [8.6, "RES"], [9.8, "MAT"], [35.0, "MAT"]],
  voice: [[0.5, "c01"], [9.1, "c02"], [18.2, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(POLAR), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(POLAR)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 760], dur: 0.05 }],
    [2.5, { do: "ring", sel: UI.names, dur: 1.4, focus: false }], [4.2, { do: "ring", sel: UI.zone("under", 0, 1.0, 1, 1.13), dur: 1.8, focus: false }], [6.3, { do: "ring", sel: UI.bar(POLAR), dur: 2.4, focus: false }],
    [9.4, { do: "ring", sel: UI.box(POLAR, "CD3e", "CD68"), dur: 2.0, focus: false }], [11.8, { do: "ring", sel: UI.box(POLAR, "E-cadherin", "E-cadherin"), dur: 1.8, focus: false }], [14.0, { do: "ring", sel: UI.box(POLAR, "PD-1", "PD-L1"), dur: 3.6, focus: false }],
    [18.6, { do: "ring", sel: UI.line(POLAR, "CD163", 1.001), dur: 3.2, focus: false }], [22.3, { do: "ring", sel: UI.box(POLAR, "CD163", "CD45"), dur: 5.4, focus: false }], [23.8, { do: "ring", sel: UI.box(POLAR, "CD163", "CD8a"), dur: 3.9, focus: false }],
    [28.5, { do: "ring", sel: UI.bar(POLAR), dur: 5.0, focus: false }],
  ],
});
