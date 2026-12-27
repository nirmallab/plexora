// CRC_35b against CRC_35: CD8 T cells at less than half the share. Narration h02. State F
TOOL = FOLD;
PV.story({
  duration: 17.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(6, 17.8, { from: -1 }),
  screenPoses: { RES: [950, 440, 1.4], TOP: [950, 370, 1.65], LOW: [950, 470, 1.45] },
  screenCam: [[0, "RES"], [0.6, "RES"], [1.6, "TOP"], [12.4, "TOP"], [13.4, "LOW"], [17.8, "LOW"]],
  voice: [[0.5, "h02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(FOLD), 110)]]),
  cues: [
    [0.02, { do: "wait", until: result(FOLD), label: "the picture", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [5.3, { do: "ring", sel: UI.line(FOLD, "CD8 T cell", 1.17), dur: 6.6, focus: false }],
    [13.2, { do: "ring", sel: UI.text(FOLD, /describes these images\.$/), dur: 4.0, focus: false }],
  ],
});
