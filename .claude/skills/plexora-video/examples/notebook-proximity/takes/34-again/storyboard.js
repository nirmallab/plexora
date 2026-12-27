// What is left with the tumor held in place, and which pair. Narration d03 d04. State P2
PV.story({
  duration: 31.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 31.8, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], TOP: [950, 370, 1.65] },
  screenCam: [[0, "RES"], [8.6, "RES"], [9.6, "TOP"], [31.8, "TOP"]],
  voice: [[0.5, "d03"], [19.6, "d04"]],
  captions: [[2.0, 8.4, "Nothing held: 2.3x chance · Tumor held: 1.1x"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(PROX), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "Samples", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [1.8, { do: "ring", sel: UI.text(PROX, /^CD8 T cell, Macrophage and Treg share.*within 60 px\.$/s), dur: 3.6, focus: false }],
    [10.2, { do: "ring", sel: UI.line(PROX, "All 3 together"), dur: 5.2, focus: false }],
    [22.0, { do: "ring", sel: UI.line(PROX, "CD8 T cell + Treg"), dur: 3.3, focus: false }],
    [25.7, { do: "ring", sel: UI.line(PROX, "Macrophage + Treg"), dur: 3.4, focus: false }], [25.9, { do: "ring", sel: UI.line(PROX, "CD8 T cell + Macrophage"), dur: 3.2, focus: false }],
  ],
});
