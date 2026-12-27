// Each image counted: CD8 T cells pass at 0.0065, and the line under it says ten. Narration b02. State C1
PV.story({
  duration: 16.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 16.6, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.4], TOP: [950, 370, 1.65], LOW: [960, 640, 1.62] },
  screenCam: [[0, "RES"], [0.6, "RES"], [1.5, "TOP"], [7.4, "TOP"], [8.4, "LOW"], [16.6, "LOW"]],
  voice: [[0.5, "b02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(COMP), 110)]]),
  cues: [
    [0.02, { do: "wait", until: result(COMP), label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [1.0, { do: "ring", sel: UI.line(COMP, "CD8 T cell", 1.001), dur: 3.0, focus: false }],
    [4.3, { do: "ring", sel: UI.p(COMP, "CD8 T cell"), dur: 3.0, focus: false }],
    [8.3, { do: "ring", sel: UI.text(COMP, /^43 images \(.*each counted once\.$/s), dur: 7.4, focus: false }],
  ],
});
