// The patches against chance, patient by patient. Narration c01 c02. State P2
PV.story({
  duration: 32.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 32.0),
  screenPoses: { RES: [950, 400, 1.45], TOP: [950, 370, 1.65] },
  screenCam: [[0, "RES"], [1.8, "RES"], [2.8, "TOP"], [32.0, "TOP"]],
  voice: [[0.5, "c01"], [16.6, "c02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(AGG), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "Samples", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [4.1, { do: "ring", sel: UI.data("zero", -1.5, 1.5, -0.45, 5.45), dur: 1.7, focus: false }],
    [6.0, { do: "ring", sel: UI.line(AGG, "Lymphocyte"), dur: 1.5, focus: false }], [7.6, { do: "ring", sel: median("Lymphocyte"), dur: 4.6, focus: false }], [12.6, { do: "ring", sel: UI.line(AGG, "Lymphocyte"), dur: 3.0, focus: false }],
    [18.2, { do: "ring", sel: UI.line(AGG, "Macrophage"), dur: 1.9, focus: false }], [20.2, { do: "ring", sel: UI.line(AGG, "Smooth muscle"), dur: 4.0, focus: false }],
    [25.2, { do: "ring", sel: UI.line(AGG, "Endothelial"), dur: 3.6, focus: false }], [25.4, { do: "ring", sel: UI.line(AGG, "Unknown"), dur: 3.4, focus: false }],
  ],
});
