// The first group: four kinds of T cell, named, made, in use. Narration c01-c04. State S1 (leaves S2)
const ready = opened("Passed quality");
PV.story({
  duration: 42.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 42.0),
  screenPoses: { TREE: [1150, 560, 1.8], PANEL: [662, 430, 1.45], MAP: [1360, 780, 1.8], NAME: [560, 330, 1.75], ALL: [845, 600, 1.12] },
  screenCam: [[0, "TREE"], [3.6, "TREE"], [4.6, "PANEL"], [22.4, "PANEL"], [23.6, "MAP"], [29.2, "MAP"], [30.2, "NAME"], [32.0, "NAME"], [32.9, "ALL"], [34.0, "ALL"], [35.0, "TREE"], [42.0, "TREE"]],
  voice: [[0.5, "c01"], [8.3, "c02"], [22.7, "c03"], [34.8, "c04"]],
  cues: [
    ...from(ready, 1350, 800),
    ...at(3.3, UI.plus("Passed quality"), 0.8, UI.kind("Cell type or cluster"), "the kinds"), move(3.9, [820, 760], 0.7),
    ring(5.0, UI.kind("Cell type or cluster"), 1.3), ...at(6.9, UI.kind("Cell type or cluster"), 0.6, UI.row(/^celltypes/), "the columns"), ...at(8.1, UI.row(/^celltypes/), 0.5, UI.value(/^CD8 T cell/), "the types"),
    ...at(14.0, UI.value(/^CD8 T cell/), 0.7), ...at(15.0, UI.value(/^CD4 T cell/), 0.5), ...at(16.2, UI.value(/^Treg/), 0.6), ...at(17.9, UI.value(/^T cell/), 0.7),
    ...at(21.6, UI.btn(/^Add the condition$/), 0.8, say(UI.node("Subset 2"), /26,215/), "the count"), move(22.2, AWAY, 0.8),
    ring(23.0, UI.inNode("Subset 2", ".sb-count"), 1.8), ring(25.2, UI.map, 2.2),
    ...[[31.1, { do: "move", to: UI.name, dur: 0.6 }], [31.8, { do: "click", count: 3 }], [32.0, { do: "type", text: "T cells", cps: 11 }], [32.8, { do: "call", fn: () => UI.name().blur() }]],
    ...at(34.1, UI.finish, 0.8, () => !!UI.badge("T cells")(), "made and in use"), move(34.5, [1400, 640], 0.8),
    ring(35.6, UI.badge("T cells"), 3.2),
  ],
});
