// Three groups: no row passes. Narration g03. State G3
TOOL = COMP;
PV.story({
  duration: 12.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 12.2, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], TOP: [950, 370, 1.65] },
  screenCam: [[0, "RES"], [0.8, "RES"], [1.8, "TOP"], [12.2, "TOP"]],
  voice: [[0.5, "g03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(COMP)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [2.4, { do: "ring", sel: UI.zone("cols", 0, 1.0, 1.0, 1.1), dur: 1.8, focus: false }], [4.7, { do: "ring", sel: UI.pcol, dur: 3.2, focus: false }],
    [8.2, { do: "ring", sel: UI.line(COMP, "B cell in Tumor"), dur: 3.0, focus: false }],
  ],
});
