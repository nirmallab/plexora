// The overlap against chance, right against left. Narration g03. State C2
TOOL = COMP;
PV.story({
  duration: 7.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 7.6, { from: -1 }),
  screenPoses: { TOP: [950, 350, 1.65] },
  screenCam: [[0, "TOP"], [7.6, "TOP"]],
  voice: [[0.5, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 900], dur: 0.05 }],
    [4.0, { do: "ring", sel: UI.pcol, dur: 3.2, focus: false }],
  ],
});
