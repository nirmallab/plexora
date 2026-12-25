// Three groups, markers: CD45 in every patient, a bracket for each pair. Narration f06 f07. State G2
PV.story({
  duration: 21.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 21.4, { from: -1 }),
  screenPoses: { RES: [950, 450, 1.35], SIDE: [1205, 400, 1.3], DOT: [950, 360, 1.55], HIT: [1090, 350, 1.7] },
  screenCam: [[0, "RES"], [3.0, "RES"], [4.0, "SIDE"], [5.6, "SIDE"], [6.8, "DOT"], [8.4, "DOT"], [9.6, "HIT"], [21.4, "DOT"]],
  voice: [[0.4, "f06"], [12.0, "f07"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [1.0, { do: "ring", sel: UI.line(COMP, "CD45"), dur: 2.2, focus: false }],
    ...PV.tap(3.4, UI.view("Samples"), { move: 1.0 }),
    [5.2, { do: "wait", until: drawn(/CD45 in each patient/), label: "Samples", max: 60 }],
    [5.8, { do: "move", to: [1240, 780], dur: 1.0 }],
    [8.0, { do: "ring", sel: UI.data("two", 0.7, 2.3, 5.4, 7.16), dur: 3.6, focus: false }],
  ],
});
