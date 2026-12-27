// Subsets, from the notebook: all cells, the ones that passed quality, and the label In use. Narration b01 b02. State S1
PV.story({
  duration: 20.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 20.4),
  screenPoses: { ALL: [960, 540, 1.0], TOP: [960, 330, 1.7], TREE: [985, 540, 2.0] },
  screenCam: [[0, "ALL"], [0.6, "ALL"], [1.5, "TOP"], [3.0, "TOP"], [4.0, "TREE"], [20.4, "TREE"]],
  voice: [[0.5, "b01"], [12.3, "b02"]],
  cues: [
    START, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1250, 620], dur: 0.05 }],
    ...at(2.4, UI.open, 0.9, () => /204,829/.test(UI.node("Passed quality")()?.textContent || "") && /204,865/.test(UI.node("All cells")()?.textContent || ""), "the tree"), move(3.0, [1240, 700], 0.8),
    ring(3.6, UI.node("All cells"), 1.8), ring(5.6, UI.node("Passed quality"), 2.6),
    ring(10.3, UI.inNode("All cells", ".sb-count"), 1.7), ring(10.6, UI.inNode("Passed quality", ".sb-count"), 1.7),
    ring(13.0, UI.badge("Passed quality"), 4.0),
  ],
});
