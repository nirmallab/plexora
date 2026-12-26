// Composition: red is more than usual, not most; ten and six. Narration c03 c04 c05. State N1
PV.story({
  duration: 29.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 29.6, { from: -1 }),
  screenPoses: { MAT: [935, 425, 1.75], ALL: [1178, 430, 1.3], BARS: [950, 400, 1.65] },
  screenCam: [[0, "MAT"], [2.4, "MAT"], [3.6, "ALL"], [6.4, "ALL"], [7.6, "BARS"], [29.6, "BARS"]],
  voice: [[0.5, "c03"], [10.2, "c04"], [17.5, "c05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1525, 900], dur: 0.05 }], sidebar,
    ...PV.tap(4.2, UI.view("Composition"), { move: 1.0 }),
    [6.0, { do: "wait", until: drawn(/What each neighborhood holds/), label: "Composition", max: 60 }],
    [6.2, { do: "move", to: [1525, 900], dur: 0.9 }],
    [7.0, { do: "ring", sel: UI.data("one", 0.55, 1.45, 0, 100), dur: 2.4, focus: false }],
    [10.6, { do: "ring", sel: UI.data("three", 2.55, 3.45, 0, 100), dur: 2.2, focus: false }], [13.0, { do: "ring", sel: UI.data("threeb", 2.55, 3.45, 0, 25.5), dur: 3.8, focus: false }],
    [19.0, { do: "ring", sel: UI.data("ten", 9.55, 10.45, 0, 100), dur: 2.6, focus: false }], [21.8, { do: "ring", sel: UI.data("six", 5.55, 6.45, 0, 100), dur: 3.6, focus: false }],
    [25.8, { do: "ring", sel: UI.data("ten", 9.55, 10.45, 0, 100), dur: 3.2, focus: false }], [25.8, { do: "ring", sel: UI.data("six", 5.55, 6.45, 0, 100), dur: 3.2, focus: false }],
  ],
});
