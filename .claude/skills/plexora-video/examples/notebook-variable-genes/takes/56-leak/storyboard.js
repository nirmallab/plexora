// The antibody genes are still on top. Narration e06. State K2
PV.story({
  duration: 13.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 13.2, { from: -1 }),
  screenPoses: { RES: [950, 400, 1.45], ROWS: [860, 330, 1.75] },
  screenCam: [[0, "RES"], [1.2, "RES"], [2.4, "ROWS"], [13.2, "ROWS"]],
  voice: [[0.5, "e06"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    [0.02, { do: "wait", until: () => !!UI.plot(TOOL)()?._fullLayout, label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1190, 700], dur: 0.05 }],
    [1.6, { do: "ring", sel: UI.zone("ab", -0.14, 0.03, 1, 0.18), dur: 6.0, focus: false }],
  ],
});
