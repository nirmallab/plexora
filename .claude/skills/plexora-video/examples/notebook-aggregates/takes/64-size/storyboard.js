// The plain share, two groups: it follows how many of the cells there are. Narration g03. State P3
TOOL = COMP;
PV.story({
  duration: 16.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 16.0, { from: -1 }),
  screenPoses: { RES: [950, 390, 1.5] },
  screenCam: [[0, "RES"], [16.0, "RES"]],
  voice: [[0.5, "g03"]],
  captions: [[6.2, 10.6, "Lymphocytes: 17% of cells in dMMR, 10% in pMMR"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [2.5, { do: "ring", sel: UI.line(COMP, "Lymphocyte"), dur: 3.4, focus: false }], [13.4, { do: "ring", sel: UI.pcol, dur: 2.0, focus: false }],
  ],
});
