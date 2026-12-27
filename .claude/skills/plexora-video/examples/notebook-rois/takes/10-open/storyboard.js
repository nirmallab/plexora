// ROIs, from the notebook: the two drawn in the viewer are there; color the map; click one. Narration b01 b02. State V
PV.story({
  duration: 27.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 27.4),
  screenPoses: { ALL: [960, 540, 1.0], TOP: [960, 330, 1.6], LIST: [620, 420, 1.5], MAP: [1280, 440, 1.5], PICK: [800, 380, 1.5] },
  screenCam: [[0, "ALL"], [0.8, "TOP"], [2.6, "TOP"], [3.6, "ALL"], [4.4, "LIST"], [6.0, "LIST"], [7.0, "ALL"], [11.8, "ALL"], [12.7, "PICK"], [15.2, "PICK"], [16.2, "MAP"], [27.4, "MAP"]],
  voice: [[0.5, "b01"], [13.0, "b02"]],
  cues: [
    START, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1560, 1000], dur: 0.05 }],
    ...at(2.0, UI.open, 0.9, () => !!UI.row("Lumen")() && !busy(), "the ROIs"), move(2.8, [900, 900], 0.8),
    ring(4.9, UI.row("Lumen"), 1.7), ring(7.2, spot("big", 960, 20, 1985, 615), 2.0), ring(7.4, spot("edge", 1735, 670, 2075, 1160), 1.8),
    ...at(13.5, UI.color, 0.8, () => !!colorList(), "the list"), [13.8, { do: "type", text: "cellt", cps: 10 }], [14.7, { do: "key", key: "Enter" }], [14.8, { do: "wait", until: colored, label: "colored", max: 200 }],
    ...at(18.3, on([1500, 250]), 1.0, () => /Lumen 1/.test(UI.counted()?.textContent || ""), "Lumen 1"), move(18.8, [1120, 900], 0.8),
    ring(19.7, UI.counted, 2.4), ring(23.4, UI.legend("Immune"), 3.0),
  ],
});
