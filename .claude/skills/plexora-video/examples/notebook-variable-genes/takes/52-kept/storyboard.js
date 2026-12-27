// Cell type or not: what is left of each pattern. Narration e02 e03 e04. State K2
PV.story({
  duration: 37.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 37.4, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], PLOT: [900, 450, 1.42] },
  screenCam: [[0, "ALL"], [6.8, "ALL"], [8.0, "PLOT"], [37.4, "PLOT"]],
  voice: [[0.5, "e02"], [14.5, "e03"], [27.7, "e04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...PV.tap(5.3, UI.view("Cell type or not"), { move: 0.9 }), [6.5, { do: "wait", until: drawn(/left of each pattern/), label: "Cell type or not", max: 240 }], [6.7, { do: "move", to: [1240, 860], dur: 0.7 }],
    [9.8, { do: "ring", sel: UI.zone("x", 0, 1.0, 1, 1.12), dur: 1.7, focus: false }], [11.7, { do: "ring", sel: UI.zone("y", -0.11, 0, -0.01, 1), dur: 2.0, focus: false }],
    [15.0, { do: "ring", sel: UI.near("ig", 0.27, 0.236, 30, 24), dur: 2.0, focus: false }],
    [20.6, { do: "ring", sel: UI.near("pigr", 0.419, 0.143), dur: 4.0, focus: false }], [25.0, { do: "ring", sel: UI.near("epcam", 0.303, 0.079), dur: 2.0, focus: false }],
    [28.0, { do: "ring", sel: UI.near("krt", 0.278, 0.168, 36, 15), dur: 6.0, focus: false }],
  ],
});
