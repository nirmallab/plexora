// Three groups: a column for each against the first, one p for the row. Narration g04. State C3
TOOL = COMP;
PV.story({
  duration: 15.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 15.4, { from: -1 }),
  screenPoses: { RES: [950, 385, 1.55] },
  screenCam: [[0, "RES"], [15.4, "RES"]],
  voice: [[0.5, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [2.4, { do: "ring", sel: UI.pcol, dur: 3.4, focus: false }], [7.3, { do: "ring", sel: UI.text(COMP, /^33 patients \(/), dur: 4.0, focus: false }],
  ],
});
