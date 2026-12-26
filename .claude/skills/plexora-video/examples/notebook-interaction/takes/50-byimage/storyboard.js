// By image: a row that agrees, and a row with too few cells. Narration f01 f02 f03. State J1
PV.story({
  duration: 32.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 32.6),
  screenPoses: { ALL: [1130, 420, 1.3], GRID: [940, 470, 1.62], LOW: [900, 640, 1.85], MID: [900, 500, 1.85] },
  screenCam: [[0, "ALL"], [3.4, "ALL"], [4.5, "GRID"], [12.4, "GRID"], [13.6, "LOW"], [22.4, "LOW"], [23.6, "MID"], [32.6, "MID"]],
  voice: [[0.5, "f01"], [12.8, "f02"], [22.9, "f03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(INTER), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 640], dur: 0.05 }],
    ...PV.tap(1.6, UI.view("By image"), { move: 1.0 }),
    [3.3, { do: "wait", until: drawn(/in each image/), label: "By image", max: 60 }],
    [3.6, { do: "move", to: [1500, 900], dur: 0.9 }],
    [14.6, { do: "ring", sel: UI.line(INTER, "Epithelial next to Treg", 1.01), dur: 7.4, focus: false }],
    [24.0, { do: "ring", sel: UI.line(INTER, "B cell next to T cell", 1.01), dur: 7.6, focus: false }],
  ],
});
