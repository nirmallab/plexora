// The T cells without the regulatory ones: what is counted again, what goes out of date, and running it. Narration i01-i03. State S5
const ready = opened("Passed quality", { image: "CRC_34b" }), CC = "Cell composition";
PV.story({
  duration: 34.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(8, 34.2),
  screenPoses: { TREE: [1150, 600, 1.4], PANEL: [830, 520, 1.3], ALL: [960, 540, 1.0], PLOT: [900, 600, 1.3] },
  screenCam: [[0, "TREE"], [10.4, "TREE"], [11.4, "PANEL"], [17.8, "PANEL"], [18.8, "ALL"], [19.6, "ALL"], [20.6, "PLOT"], [34.2, "PLOT"]],
  voice: [[0.5, "i01"], [15.1, "i02"], [26.6, "i03"]],
  tracks: scrolls([[19.7, UI.cell(CC), 325], [25.7, UI.cell(CC), 325]]),
  cues: [
    ...from(ready, 1400, 860),
    ...at(7.6, UI.node("T cells"), 0.8, vis("button", /^Edit anyway$/), "the warning"), ...at(11.0, vis("button", /^Edit anyway$/), 0.8, UI.text(/^celltypes/), "the condition"),
    ...at(12.2, UI.text(/^celltypes/), 0.6, UI.value(/^Treg/), "the types"), ...at(13.4, UI.value(/^Treg/), 0.6),
    ...at(14.8, UI.btn(/^Save the condition$/), 0.7, () => /19,856/.test(UI.foot().textContent) && /5,570/.test(UI.node("PD-1 positive")().textContent) && /43/.test(UI.node("In the tumor")().textContent), "the counts"), move(15.2, [1400, 420], 0.6),
    ring(15.6, UI.inNode("PD-1 positive", ".sb-count"), 2.2), ring(16.0, UI.inNode("In the tumor", ".sb-count"), 1.8),
    ...at(18.4, UI.finish, 0.7), ...at(19.4, UI.done, 0.6), move(19.8, [1560, 940], 0.7),
    ring(20.9, words(CC, -1, /The subset T cells is out of date[^.]*/), 1.6), ring(22.6, band(CC, -1, 0, 1, "old"), 1.6),
    ...at(25.4, UI.inCell(CC, -1, /^Run again$/), 0.8, () => !!words(CC, -1, /47(\.0)?% of cells/)(), "the new result"), move(25.8, [1560, 940], 0.7),
    ring(27.0, words(CC, -1, /CD8 T cell, 47(\.0)?% of cells/), 2.6),
  ],
});
