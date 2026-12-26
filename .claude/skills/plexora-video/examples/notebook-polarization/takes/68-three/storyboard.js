// Three groups: a column each, one p a row. Narration g06. State K6
TOOL = COMP;
PV.story({
  duration: 9.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 9.4, { from: -1 }),
  screenPoses: { RES: [950, 410, 1.45] },
  screenCam: [[0, "RES"], [9.4, "RES"]],
  voice: [[0.5, "g06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [1.7, { do: "ring", sel: UI.zone("cols", 0, -0.05, 1, 1), dur: 1.7, focus: false }], [3.7, { do: "ring", sel: UI.pcol, dur: 2.0, focus: false }],
  ],
});
