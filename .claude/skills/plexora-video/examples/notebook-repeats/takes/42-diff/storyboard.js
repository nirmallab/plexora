// The differences: CD8 T cells pass, and a second type that did not by patient. Narration f02 and f03. State M
TOOL = MIX;
PV.story({
  duration: 25.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 25.0, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.4], TOP: [950, 370, 1.65] },
  screenCam: [[0, "RES"], [0.6, "RES"], [1.6, "TOP"], [25.0, "TOP"]],
  voice: [[0.5, "f02"], [14.7, "f03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MIX), 110)]]),
  cues: [
    [0.02, { do: "wait", until: result(MIX), label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.names, dur: 1.4, focus: false }],
    [2.4, { do: "ring", sel: UI.ci(MIX, "CD8 T cell", 1.7, 8.5), dur: 3.4, focus: false }],
    [6.2, { do: "ring", sel: UI.line(MIX, "CD8 T cell", 1.001), dur: 4.0, focus: false }],
    [10.6, { do: "ring", sel: UI.p(MIX, "CD8 T cell"), dur: 2.6, focus: false }],
    [14.9, { do: "ring", sel: UI.line(MIX, "T cell", 1.001), dur: 3.9, focus: false }], [19.0, { do: "ring", sel: UI.p(MIX, "T cell"), dur: 5.0, focus: false }],
  ],
});
