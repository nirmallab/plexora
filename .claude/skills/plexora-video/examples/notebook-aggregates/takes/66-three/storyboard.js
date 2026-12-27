// Three groups: a column for each against the first, one p for the row. Narration g04. State P6
TOOL = COMP;
PV.story({
  duration: 10.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 10.2, { from: -1 }),
  screenPoses: { RES: [950, 385, 1.5] },
  screenCam: [[0, "RES"], [10.2, "RES"]],
  voice: [[0.5, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [2.6, { do: "ring", sel: UI.zone("cols", 0, 1.01, 1, 1.11), dur: 1.9, focus: false }], [4.6, { do: "ring", sel: UI.pcol, dur: 1.8, focus: false }], [6.6, { do: "ring", sel: UI.line(COMP, "Lymphocyte"), dur: 2.6, focus: false }],
  ],
});
