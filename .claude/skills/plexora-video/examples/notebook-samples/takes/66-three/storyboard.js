// The share, three groups. Narration g04. State P5
TOOL = COMP;
PV.story({
  duration: 10.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 10.8, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.5] },
  screenCam: [[0, "RES"], [10.8, "RES"]],
  voice: [[0.5, "g04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [2.8, { do: "ring", sel: UI.pcol, dur: 2.0, focus: false }], [5.0, { do: "ring", sel: UI.line(COMP, "CD8 T cell"), dur: 1.8, focus: false }], [6.6, { do: "ring", sel: UI.line(COMP, "B cell"), dur: 1.8, focus: false }],
  ],
});
