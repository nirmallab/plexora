// The test across patients, then image by image. Narration e03 e04 e07. State H1
PV.story({
  duration: 27.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 27.0),
  screenPoses: { SIDE: [1130, 400, 1.3], RES: [950, 375, 1.6] },
  screenCam: [[0, "SIDE"], [4.0, "SIDE"], [5.0, "RES"], [22.4, "RES"], [23.2, "SIDE"], [24.4, "SIDE"], [25.2, "RES"], [27.0, "RES"]],
  voice: [[0.5, "e03"], [10.8, "e04"], [23.2, "e07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(HOT), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drive(imageUp(HOT), () => true), label: "the step", max: 120 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1420, 760], dur: 0.05 }],
    ...PV.tap(2.4, UI.view("Samples"), { move: 0.9 }), [4.0, { do: "wait", until: drawn(), label: "Samples", max: 90 }], [4.1, { do: "move", to: [1330, 860], dur: 0.7 }],
    [5.6, { do: "ring", sel: UI.data("zero", -0.12, 0.12, -0.5, 3.5), dur: 2.3, focus: false }],
    [11.2, { do: "ring", sel: UI.line(HOT, "CD8 T cell + Macrophage"), dur: 7.0, focus: false }],
    [18.4, { do: "ring", sel: UI.line(HOT, "Macrophage + Endothelial"), dur: 2.3, focus: false }], [18.6, { do: "ring", sel: UI.line(HOT, "CD8 T cell + Endothelial"), dur: 2.1, focus: false }], [20.8, { do: "ring", sel: UI.line(HOT, "All 3 together"), dur: 1.7, focus: false }],
    ...PV.tap(22.6, UI.view("By image"), { move: 0.6 }), [24.2, { do: "wait", until: drawn(/Share of each image/), label: "By image", max: 90 }], [24.3, { do: "move", to: [1330, 860], dur: 0.6 }],
  ],
});
