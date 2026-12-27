// Three groups: a column for each against the first, one p for the row. Narration g04. State P5
TOOL = COMP;
PV.story({
  duration: 14.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 14.8, { from: -1 }),
  screenPoses: { RES: [950, 385, 1.5] },
  screenCam: [[0, "RES"], [14.8, "RES"]],
  voice: [[0.5, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [2.3, { do: "ring", sel: UI.zone("cols", 0, 1.01, 1, 1.11), dur: 2.2, focus: false }], [4.7, { do: "ring", sel: UI.pcol, dur: 2.2, focus: false }], [7.2, { do: "ring", sel: UI.line(COMP, "All 3 together"), dur: 2.4, focus: false }],
    [9.8, { do: "ring", sel: UI.text(COMP, /^33 patients \(/), dur: 3.4, focus: false }],
  ],
});
