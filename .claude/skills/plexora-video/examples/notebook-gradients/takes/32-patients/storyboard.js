// One bar a patient. Narration d03. State G1, the line opened off film
const ready = show("Against distance", "PD-L1", "Macrophage", /against distance/);
PV.story({
  duration: 13.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 13.6, { from: -1 }),
  screenPoses: { SIDE: [1130, 420, 1.3], RES: [950, 400, 1.5] },
  screenCam: [[0, "SIDE"], [2.0, "SIDE"], [3.1, "RES"], [13.6, "RES"]],
  voice: [[0.5, "d03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(TOOL), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the line", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1240, 940], dur: 0.05 }],
    ...PV.tap(0.3, UI.view("Samples"), { move: 0.7 }), [1.6, { do: "wait", until: drawn(/PD-L1 in Macrophage: the trend in each patient/), label: "Samples", max: 90 }], [1.8, { do: "move", to: [1240, 940], dur: 0.8 }],
    [4.0, { do: "ring", sel: UI.text(GRAD, /^Falls with distance in 24 of 33/), dur: 6.6, focus: false }],
  ],
});
