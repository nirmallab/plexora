// Every patient, then the volcano; then to the tissue. Narration c05 c06, and c07 starts. State C1
PV.story({
  duration: 33.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 33.0, { from: -1 }),
  screenPoses: { RES: [950, 350, 1.55], SIDE: [1205, 380, 1.35], VOL: [950, 420, 1.35], END: [1080, 700, 1.5] },
  screenCam: [[0, "RES"], [0.5, "RES"], [1.5, "SIDE"], [3.0, "SIDE"], [4.0, "RES"], [13.6, "RES"], [14.6, "SIDE"], [16.6, "SIDE"], [17.6, "VOL"], [29.8, "VOL"], [31.0, "END"], [33.0, "END"]],
  voice: [[1.4, "c05"], [14.7, "c06"], [31.0, "c07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    ...PV.tap(0.8, UI.view("Samples"), { move: 1.0 }),
    [2.6, { do: "wait", until: drawn(/CD8 T cell in each patient/), label: "Samples", max: 60 }],
    [3.4, { do: "move", to: [1240, 760], dur: 0.9 }],
    [7.8, { do: "ring", sel: UI.data("five", 0.72, 1.28, 0.026, 0.127), dur: 2.7, focus: false }],
    [10.7, { do: "ring", sel: UI.data("high", -0.28, 0.28, 0.054, 0.11), dur: 2.6, focus: false }],
    ...PV.tap(14.0, UI.view("Volcano"), { move: 1.0 }),
    [15.8, { do: "wait", until: drawn(/against the adjusted p/), label: "Volcano", max: 60 }],
    [16.8, { do: "move", to: [1240, 860], dur: 0.9 }],
    [23.6, { do: "ring", sel: UI.zone("cut", 0, 0.56, 1, 0.61), dur: 2.4, focus: false }],
    [30.6, { do: "move", to: within(COMP, "button", /^View in tissue$/), dur: 1.2 }], [31.2, { do: "ring", sel: within(COMP, "button", /^View in tissue$/), dur: 1.6 }],
  ],
});
