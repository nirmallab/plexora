// By image: closest pairs on top, farthest at the bottom, one row read across. Narration e01 e02. State D1
PV.story({
  duration: 20.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 20.8),
  screenPoses: { ALL: [1130, 420, 1.3], GRID: [950, 480, 1.42], LOW: [900, 640, 1.85] },
  screenCam: [[0, "ALL"], [3.2, "ALL"], [4.3, "GRID"], [10.8, "GRID"], [12.0, "LOW"], [20.8, "LOW"]],
  voice: [[0.5, "e01"], [11.0, "e02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(DIST), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 640], dur: 0.05 }],
    ...PV.tap(1.4, UI.view("By image"), { move: 1.0 }),
    [3.1, { do: "wait", until: drawn(/in each image/), label: "By image", max: 60 }],
    [3.4, { do: "move", to: [1500, 900], dur: 0.9 }],
    [12.4, { do: "ring", sel: UI.line(DIST, "CD8 T cell to Epithelial", 1.01), dur: 7.8, focus: false }],
  ],
});
