// No volcano: the heatmap, then the pairs. Narration g05. State T1
PV.story({
  duration: 12.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 12.8, { from: -1 }),
  screenPoses: { SIDE: [1205, 380, 1.3], V: [1330, 330, 1.6], PAIR: [950, 320, 1.55] },
  screenCam: [[0, "SIDE"], [0.6, "V"], [6.0, "V"], [7.0, "SIDE"], [11.0, "SIDE"], [12.0, "PAIR"], [12.8, "PAIR"]],
  voice: [[0.5, "g05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [7.6, { do: "ring", sel: UI.view("By group"), dur: 1.6, focus: false }], [7.4, { do: "move", to: beside(UI.view("By group"), 20, 20), dur: 1.0 }],
    ...PV.tap(8.8, UI.view("Pairs of\\s*groups"), { move: 0.8 }),
    [10.6, { do: "wait", until: drawn(/every pair of groups/), label: "Pairs", max: 60 }],
  ],
});
