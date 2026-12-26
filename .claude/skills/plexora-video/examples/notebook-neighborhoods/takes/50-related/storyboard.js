// Related: a suggestion to join ten and six, broken up. Narration f01 f02. State N2
PV.story({
  duration: 20.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 20.0),
  screenPoses: { ALL: [1150, 470, 1.25], TREE: [900, 420, 1.7], CARD: [880, 650, 1.75] },
  screenCam: [[0, "ALL"], [3.6, "ALL"], [4.8, "TREE"], [9.2, "TREE"], [10.4, "CARD"], [20.0, "CARD"]],
  voice: [[0.5, "f01"], [8.2, "f02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(NICHE), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1525, 760], dur: 0.05 }],
    ...PV.tap(1.2, UI.view("Related"), { move: 1.0 }),
    [3.2, { do: "wait", until: () => !!UI.card(/Epithelial/)(), label: "Related", max: 60 }],
    [3.4, { do: "move", to: [1525, 940], dur: 0.9 }],
    [10.4, { do: "ring", sel: UI.card(/Epithelial/), dur: 5.6, focus: false }],
    ...PV.tap(16.4, UI.breakup(/Epithelial/), { move: 1.0 }),
    [18.2, { do: "move", to: [1525, 940], dur: 0.8 }],
  ],
});
