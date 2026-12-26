// By distance: across the line, CD8 low at the border and climbing inside. Narration d04. State K1
PV.story({
  duration: 16.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 16.0, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], CURVE: [900, 420, 1.6] },
  screenCam: [[0, "ALL"], [1.8, "ALL"], [3.0, "CURVE"], [16.0, "CURVE"]],
  voice: [[0.5, "d04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EDGE), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...PV.tap(0.3, UI.view("By distance"), { move: 0.7 }), [1.6, { do: "wait", until: drawn(/by distance from the edge/), label: "By distance", max: 240 }], [1.8, { do: "move", to: [1500, 800], dur: 0.6 }],
    [3.2, { do: "ring", sel: UI.said(/^Outside$/), dur: 1.8, focus: false }], [5.2, { do: "ring", sel: UI.said(/^Inside$/), dur: 1.5, focus: false }],
    [8.2, { do: "ring", sel: UI.data("low", 2, 40, 0.035, 0.085), dur: 1.9, focus: false }], [10.8, { do: "ring", sel: UI.data("high", -52, -44, 0.225, 0.275), dur: 4.4, focus: false }],
  ],
});
