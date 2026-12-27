// The same per mm². Narration g03. State P4
TOOL = COMP;
PV.story({
  duration: 12.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 12.6, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.5] },
  screenCam: [[0, "RES"], [12.6, "RES"]],
  voice: [[0.5, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [3.4, { do: "ring", sel: UI.line(COMP, "CD8 T cell"), dur: 1.8, focus: false }], [5.3, { do: "ring", sel: UI.pcol, dur: 2.4, focus: false }],
  ],
});
