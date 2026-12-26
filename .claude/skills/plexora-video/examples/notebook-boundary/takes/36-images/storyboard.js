// By image: one place, one column an image; Group images by; Where. Narration d06. State K1
PV.story({
  duration: 16.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 16.6, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], GRID: [900, 380, 1.6], SIDE: [1240, 420, 1.45] },
  screenCam: [[0, "ALL"], [1.8, "ALL"], [3.0, "GRID"], [8.8, "GRID"], [9.8, "SIDE"], [16.6, "SIDE"]],
  voice: [[0.5, "d06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EDGE), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...PV.tap(0.3, UI.view("By image"), { move: 0.7 }), [1.6, { do: "wait", until: drawn(/in each image/), label: "By image", max: 240 }], [1.8, { do: "move", to: [1240, 860], dur: 0.6 }],
    [6.3, { do: "ring", sel: UI.line(EDGE, "CD4 T cell", 1.001), dur: 1.9, focus: false }], [8.4, { do: "ring", sel: UI.line(EDGE, "CD8 T cell", 1.001), dur: 1.4, focus: false }],
    [9.9, { do: "ring", sel: UI.side("Group images by"), dur: 2.2, focus: false }],
    ...PV.tap(12.3, UI.seg(/^Inner$/), { move: 0.6 }), [13.6, { do: "wait", until: drawn(/Just inside/), label: "the inner edge", max: 240 }], ...PV.tap(14.6, UI.seg(/^Inside$/), { move: 0.5 }),
  ],
});
