// Every image on its own; the strongest one, to the tissue. Narration f01. State G1, PD-L1 chosen off film
const ready = show("By image", "PD-L1", null, /PD-L1: the trend in each image/);
PV.story({
  duration: 10.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 10.4),
  screenPoses: { GRID: [940, 430, 1.55], NEAR: [1080, 450, 2.5] },
  screenCam: [[0, "GRID"], [2.9, "GRID"], [3.9, "NEAR"], [8.0, "NEAR"], [9.0, "GRID"], [10.4, "GRID"]],
  voice: [[0.5, "f01"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "By image", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    [3.8, { do: "ring", sel: UI.box(GRAD, "Macrophage", "CRC_16"), dur: 2.0, focus: false }],
    [5.6, { do: "move", to: UI.square(GRAD, "Macrophage", "CRC_16"), dur: 0.9 }], [6.8, { do: "click" }], ...PV.tap(7.6, UI.menu(/^See in tissue$/), { move: 0.7, ring: false }), [8.9, { do: "wait", until: imageUp(GRAD), label: "the image", max: 200 }],
  ],
});
