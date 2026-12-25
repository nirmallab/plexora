// Three groups: By group, then the pairs for CD8 T cells. Narration f04 f05. State G1
PV.story({
  duration: 28.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 28.0, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], P: [1010, 380, 1.55], SIDE: [1205, 380, 1.3], PAIR: [950, 300, 1.7] },
  screenCam: [[0, "RES"], [8.6, "RES"], [9.8, "P"], [15.4, "P"], [16.4, "SIDE"], [21.4, "SIDE"], [22.6, "PAIR"], [28.0, "PAIR"]],
  voice: [[0.5, "f04"], [16.0, "f05"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0, { do: "cursor", show: true }], [0, { do: "move", to: [1520, 860], dur: 0.05 }],
    [1.8, { do: "ring", sel: UI.zone("cols", 0, 0, 1, 1), dur: 2.4, focus: false }],
    [5.0, { do: "ring", sel: UI.bar(COMP), dur: 3.4, focus: false }],
    [8.8, { do: "ring", sel: UI.pcol, dur: 3.2, focus: false }],
    [12.4, { do: "ring", sel: UI.line(COMP, "CD8 T cell"), dur: 2.8, focus: false }], [12.4, { do: "ring", sel: UI.line(COMP, "B cell"), dur: 2.8, focus: false }],
    ...PV.tap(15.6, UI.view("Pairs of\\s*groups"), { move: 1.0 }),
    [17.4, { do: "wait", until: drawn(/every pair of groups/), label: "Pairs", max: 60 }],
    ...PV.tap(18.0, UI.side("Cell type"), { move: 0.7 }), ...PV.tap(19.4, UI.opt("CD8 T cell"), { move: 0.6, ring: false }),
    [20.8, { do: "wait", until: drawn(/CD8 T cell: every pair/), label: "CD8", max: 60 }],
    [21.2, { do: "move", to: [1240, 760], dur: 1.0 }],
    [21.8, { do: "ring", sel: UI.line(COMP, "pMMR, recurred vs dMMR"), dur: 5.0, focus: false }],
  ],
});
