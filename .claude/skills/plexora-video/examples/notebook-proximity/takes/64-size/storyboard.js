// The size of the zone, two groups: it follows how many of the cells there are. Narration g03. State P4
TOOL = COMP;
PV.story({
  duration: 16.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 16.6, { from: -1 }),
  screenPoses: { RES: [950, 380, 1.45], TOP: [950, 330, 1.65] },
  screenCam: [[0, "RES"], [1.6, "RES"], [2.6, "TOP"], [16.6, "TOP"]],
  voice: [[0.5, "g03"]],
  captions: [[7.2, 11.4, "CD8 T cells: 5.2 points more of the cells in dMMR"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [2.7, { do: "ring", sel: UI.line(COMP, "All cells in the zone"), dur: 4.0, focus: false }],
    [11.9, { do: "ring", sel: UI.pcol, dur: 2.0, focus: false }],
  ],
});
