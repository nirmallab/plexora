// Each patient counted once: CD8 T cells still pass, at 0.03. Narration c02. State C2
PV.story({
  duration: 12.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 12.0, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.4] },
  screenCam: [[0, "RES"], [12.0, "RES"]],
  voice: [[0.5, "c02"]],
  captions: [[3.4, 9.2, "Each image: p = 0.0065 · Each patient: p = 0.03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: result(COMP), label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.line(COMP, "CD8 T cell", 1.001), dur: 2.0, focus: false }],
    [3.4, { do: "ring", sel: UI.p(COMP, "CD8 T cell"), dur: 4.6, focus: false }],
  ],
});
