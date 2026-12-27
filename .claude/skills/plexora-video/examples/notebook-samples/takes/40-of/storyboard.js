// A share of what: the macrophages of all the cells, then of the immune cells. Narration e01 e02. State P1
PV.story({
  duration: 32.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 32.2, { at: "bottom-left" }),
  screenPoses: { RES: [950, 410, 1.6], WIDE: [1152, 560, 1.25] },
  screenCam: [[0, "RES"], [11.8, "RES"], [12.8, "WIDE"], [18.7, "WIDE"], [19.6, "RES"], [32.2, "RES"]],
  voice: [[0.5, "e01"], [12.4, "e02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(MIX), 110)]]),
  cues: [
    drivenBy("the two tumors", ...view("Stacked share"), ...pickOne("Order by", "Macrophage"), ...only("Images", TWO)), [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 900], dur: 0.05 }],
    [5.9, { do: "ring", sel: UI.piece("Macrophage", "CRC_05"), dur: 2.4, focus: false }], [8.5, { do: "ring", sel: UI.piece("Macrophage", "CRC_34b"), dur: 2.4, focus: false }],
    ...tapAt(15.4, UI.side("Cell kinds"), { move: 0.7 }),
    ...["Endothelial", "Epithelial", "Smooth muscle cell", "Unknown"].flatMap((n, i) => tapAt(16.1 + i * 0.55, vis(`.sm-ui-picker .sm-ui-opt[title="${n}"]`), { move: 0.22, ring: false })),
    ...tapAt(18.4, vis(".sm-ui-pop-x"), { move: 0.3, ring: false }), [18.6, { do: "wait", until: () => settled() && /7 cell types shown/.test(step(MIX)().innerText), label: "the immune cells", max: 120 }],
    [18.9, { do: "move", to: [1500, 900], dur: 0.6 }],
    [19.8, { do: "ring", sel: UI.piece("Macrophage", "CRC_05"), dur: 1.6, focus: false }], [21.6, { do: "ring", sel: UI.piece("Macrophage", "CRC_34b"), dur: 2.4, focus: false }],
    [25.4, { do: "ring", sel: UI.piece("CD8 T cell", "CRC_34b"), dur: 2.6, focus: false }], [25.4, { do: "ring", sel: UI.piece("CD4 T cell", "CRC_34b"), dur: 2.6, focus: false }],
    [28.9, { do: "ring", sel: UI.text(MIX, /^Share among the 7 cell types shown/), dur: 2.6, focus: false }],
  ],
});
