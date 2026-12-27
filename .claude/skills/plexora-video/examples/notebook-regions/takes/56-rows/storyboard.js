// Reading along a row; Ki67. Narration f04. State R3
TOOL = EXPR;
PV.story({
  duration: 20.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 20.4, { from: -1 }),
  screenPoses: { LEFT: [800, 455, 1.5], RES: [950, 560, 1.4] },
  screenCam: [[0, "LEFT"], [16.9, "LEFT"], [17.9, "RES"], [20.4, "RES"]],
  voice: [[0.5, "f04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EXPR), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the plot", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [2.2, { do: "ring", sel: UI.block(EXPR, "ck", "Pan-CK", "Epithelial", "Pan-CK", "Treg"), dur: 5.6, focus: false }],
    [8.7, { do: "ring", sel: UI.block(EXPR, "ki", "Ki67", "Epithelial", "Ki67", "Treg"), dur: 2.0, focus: false }],
    [11.1, { do: "ring", sel: UI.box(EXPR, "Ki67", "CD8 T cell"), dur: 2.6, focus: false }], [14.2, { do: "ring", sel: UI.box(EXPR, "Ki67", "Epithelial"), dur: 2.6, focus: false }],
    [18.2, { do: "ring", sel: within(EXPR, "button", /^View in tissue$/), dur: 1.8, focus: false }],
  ],
});
