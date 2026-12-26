// By image: three bright columns, and a row bright in most. Narration e03. State N1
PV.story({
  duration: 14.9, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 14.9, { from: -1 }),
  screenPoses: { ALL: [1178, 430, 1.3], GRID: [930, 400, 1.7] },
  screenCam: [[0, "ALL"], [2.6, "ALL"], [3.8, "GRID"], [14.9, "GRID"]],
  voice: [[0.6, "e03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1525, 760], dur: 0.05 }],
    ...PV.tap(0.4, UI.view("By image"), { move: 1.0 }),
    [2.4, { do: "wait", until: drawn(/How much of each image/), label: "By image", max: 60 }],
    [2.6, { do: "move", to: [1525, 920], dur: 0.9 }],
    [8.1, { do: "ring", sel: UI.block(NICHE, "z", "domain_0", "CRC_21", "domain_0", "CRC_27b"), dur: 3.6, focus: false }],
    [12.1, { do: "ring", sel: UI.line(NICHE, "domain_10", 1.001), dur: 2.6, focus: false }],
  ],
});
