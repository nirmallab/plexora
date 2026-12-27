// By image: a column a patient, gray where the controls do as well; AQP8, KRT20; Varies most. Narration f01 f02 f03. State K2
PV.story({
  duration: 33.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 33.6),
  screenPoses: { ALL: [1130, 420, 1.3], GRID: [900, 470, 1.42], HEAD: [900, 400, 1.42] },
  screenCam: [[0, "ALL"], [2.0, "ALL"], [3.2, "GRID"], [24.0, "GRID"], [25.0, "HEAD"], [33.6, "HEAD"]],
  voice: [[0.5, "f01"], [9.8, "f02"], [24.3, "f03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...PV.tap(0.8, UI.view("By image"), { move: 0.8 }), [2.2, { do: "wait", until: drawn(/in each image/), label: "By image", max: 240 }], [2.4, { do: "move", to: [1240, 880], dur: 0.7 }],
    [3.2, { do: "ring", sel: UI.zone("cols", 0, 1.0, 1, 1.08), dur: 1.5, focus: false }], [6.6, { do: "ring", sel: UI.block(GENES, "gr", "KRT19", "Colitis_B", "KRT20", "Colitis_B"), dur: 2.6, focus: false }],
    [10.0, { do: "ring", sel: UI.line(GENES, "AQP8", 1.001), dur: 1.5, focus: false }], [11.6, { do: "ring", sel: UI.box(GENES, "AQP8", "Healthy_B"), dur: 2.0, focus: false }], [13.8, { do: "ring", sel: UI.block(GENES, "a1", "AQP8", "Colitis_A", "AQP8", "Colitis_B"), dur: 2.4, focus: false }], [14.4, { do: "ring", sel: UI.block(GENES, "a2", "AQP8", "Crohns_A", "AQP8", "Crohns_B"), dur: 1.8, focus: false }],
    [20.2, { do: "ring", sel: UI.line(GENES, "KRT20", 1.001), dur: 3.2, focus: false }],
    ...PV.tap(24.6, UI.seg(/^Varies most$/), { move: 0.8 }), [25.9, { do: "wait", until: drawn(/vary most|varies most|differ most|most varied/i), label: "Varies most", max: 240 }], [26.1, { do: "move", to: [1240, 880], dur: 0.7 }],
  ],
});
