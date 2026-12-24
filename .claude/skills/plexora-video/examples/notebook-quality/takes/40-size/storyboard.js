// Images unlike the rest (nothing found), then Too large: the cut-off dragged and put back, the cells near it, and
// Exclude. Narration d01-d06.
PV.story({
  duration: 40.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 40.6, 0.2),
  async setup() { await openReview("images", { layers: { flagged: true } }); },
  screenPoses: { TOP: [972, 420, 1.45], DEC: [972, 470, 1.45], CH: [972, 560, 1.4], GAL: [972, 640, 1.5], NEAR: [860, 625, 1.75] },
  screenCam: [[0, "F"], [0.6, "F"], [1.5, "TOP"], [4.4, "TOP"], [6.0, "DEC"], [10.4, "DEC"], [11.3, "CH"], [21.6, "CH"], [22.6, "GAL"], [25.9, "GAL"], [27.2, "NEAR"], [35.3, "NEAR"], [36.2, "DEC"], [39.5, "DEC"], [40.4, "F"], [40.6, "F"]],
  voice: [[0.4, "d01"], [5.6, "d02"], [11.2, "d03"], [18.4, "d04"], [23.6, "d05"], [30.3, "d06"]],
  tracks: scrollEl(UI.main, [[0, 0], [10.6, scrollTo(UI.chart, 330)], [21.4, scrollTo(UI.cells, 330)], [23.3, scrollTo(UI.cells, 330)], [25.7, scrollTo(UI.cells, 330)], [35.5, 0]]),
  cues: [
    [0.2, { do: "cursor", show: true }],
    ...PV.tap(3.9, UI.dot("Too large"), { move: 0.9, pause: 0.2 }),
    [6.4, { do: "ring", sel: UI.card, dur: 2.6, focus: false }],
    [6.2, { do: "move", to: [1240, 560], dur: 0.8 }],
    [11.6, { do: "move", to: UI.knob, dur: 0.9 }],
    [12.7, { do: "down" }],
    [12.8, { do: "move", to: () => { const r = document.querySelector(UI.chart).getBoundingClientRect(); return [r.left + r.width * 0.8, r.top + r.height * 0.4]; }, dur: 1.6 }],
    [14.6, { do: "move", to: () => { const r = document.querySelector(UI.chart).getBoundingClientRect(); return [r.left + r.width * 0.52, r.top + r.height * 0.4]; }, dur: 1.6 }],
    [16.5, { do: "up" }],
    ...PV.tap(18.6, UI.putBack, { move: 0.9 }),
    ...PV.tap(22.5, UI.cells, { move: 0.4, pause: 0.2, ring: false }),
    ...PV.tap(24.3, UI.how("Near the cut-off"), { move: 0.7 }),
    [25.8, { do: "move", to: [1290, 780], dur: 0.6 }],
    [30.6, { do: "ring", sel: () => document.querySelector(".sm-qr-cells-group"), dur: 3.4, focus: false }],
    ...PV.tap(36.3, UI.exclude, { move: 1.0 }),
  ],
});
