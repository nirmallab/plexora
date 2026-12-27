// The T cells chosen in the top bar, Cell composition run on them, and the same step on every cell. Narration h01-h03. State S4 (leaves S5)
const ready = opened("In the tumor", { image: "CRC_34b" }), CC = "Cell composition";
PV.story({
  duration: 35.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(7, 35.4),
  screenPoses: { ALL: [960, 540, 1.0], TOP: [960, 330, 1.6], PLOT: [900, 600, 1.3], STRIP: [860, 558, 1.8], HEAD: [860, 420, 1.8] },
  screenCam: [[0, "ALL"], [2.8, "ALL"], [3.8, "TOP"], [8.6, "TOP"], [9.3, "ALL"], [12.4, "ALL"], [13.4, "PLOT"], [17.2, "PLOT"], [18.2, "HEAD"], [20.4, "HEAD"], [21.4, "PLOT"], [24.4, "PLOT"], [25.4, "STRIP"], [30.8, "STRIP"], [31.8, "HEAD"], [35.4, "HEAD"]],
  voice: [[0.5, "h01"], [12.9, "h02"], [21.9, "h03"]],
  tracks: scrolls([[11.9, UI.cell(CC), 280], [20.9, UI.cell(CC, 0), 300], [23.6, UI.cell(CC, 0), 280]]),
  cues: [
    ...from(ready, 1500, 420),
    ...at(2.4, UI.done, 0.8), move(3.0, [1200, 420], 0.6), ring(4.9, UI.data, 2.0),
    ...at(7.3, UI.data, 0.7, UI.opt(/^T cells/), "the groups"), ...at(8.3, UI.opt(/^T cells/), 0.5, () => /T cells/.test(UI.data()?.textContent || ""), "the T cells"),
    ...at(10.0, vis(".sm-tools *", /^Cell composition$/), 0.8, UI.inCell(CC, -1, /^Compute composition$/), "the step"),
    ...at(11.5, UI.inCell(CC, -1, /^Compute composition$/), 0.8, () => !!words(CC, -1, /35\.6%/)(), "the result"), move(12.0, [1560, 940], 0.8),
    ring(13.6, words(CC, -1, /CD8 T cell, 35\.6% of cells/), 4.4), ring(18.4, UI.pill(CC, -1), 2.4),
    ...at(23.2, UI.head(CC, 0), 0.8, () => !!band(CC, 0, 0.7, 1, "x")(), "the earlier plot"), move(23.6, [1560, 940], 0.7),
    ring(25.4, band(CC, 0, 0.76, 0.99, "cd8"), 2.6), ring(32.2, UI.pill(CC, 0), 2.6),
  ],
});
