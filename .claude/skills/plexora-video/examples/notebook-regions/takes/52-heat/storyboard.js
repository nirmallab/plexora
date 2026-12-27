// Markers by cell type: Pan-CK and E-cadherin up almost everywhere. Narration f02. State R3
TOOL = EXPR;
PV.story({
  duration: 15.3, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 15.3, { from: -1 }),
  screenPoses: { LEFT: [800, 455, 1.5] },
  screenCam: [[0, "LEFT"], [15.3, "LEFT"]],
  voice: [[0.5, "f02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(EXPR), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: drawn(), label: "the plot", max: 200 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1520, 980], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.bar(EXPR), dur: 2.4, focus: false }],
    [5.0, { do: "ring", sel: UI.block(EXPR, "top", "E-cadherin", "Epithelial", "Pan-CK", "Treg"), dur: 4.6, focus: false }],
    [9.9, { do: "ring", sel: UI.block(EXPR, "t", "E-cadherin", "CD8 T cell", "Pan-CK", "CD4 T cell"), dur: 4.6, focus: false }],
  ],
});
