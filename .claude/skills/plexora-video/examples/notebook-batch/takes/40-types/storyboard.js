// What it cost: each cell type's own neighborhood. Narration e01 e02 e03. State B
PV.story({
  duration: 42.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 42.4),
  screenPoses: { ALL: [1100, 420, 1.3], ROWS: [760, 380, 1.85], TOP: [760, 290, 2.3] },
  screenCam: [[0, "ALL"], [4.6, "ALL"], [5.7, "ROWS"], [15.2, "ROWS"], [16.4, "TOP"], [42.4, "TOP"]],
  voice: [[0.5, "e01"], [10.4, "e02"], [25.3, "e03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(BATCH), 110)]]),
  cues: [
    sidebar, [0.03, { do: "wait", until: () => settled() && twoUp(), label: "both maps", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...hit(3.6, UI.view("By cell type"), { move: 0.9 }), [3.9, { do: "wait", until: () => settled() && !!UI.who("IgA plasma cell")(), label: "By cell type", max: 240 }], [4.2, { do: "move", to: [1060, 760], dur: 0.8 }],
    [10.4, { do: "ring", sel: UI.who("Epithelial cell"), dur: 1.5, focus: false }], [11.4, { do: "move", to: UI.after("Epithelial cell"), dur: 0.9 }], [15.2, { do: "move", to: [1060, 640], dur: 0.7 }],
    [17.5, { do: "move", to: UI.after("IgA plasma cell"), dur: 0.9 }], [21.4, { do: "move", to: [1060, 640], dur: 0.7 }],
    [16.5, { do: "ring", sel: UI.who("IgA plasma cell"), dur: 1.5, focus: false }], [21.8, { do: "ring", sel: UI.beside("IgA plasma cell"), dur: 3.2, focus: false }],
    [27.4, { do: "ring", sel: UI.who("IgA plasma cell"), dur: 3.0, focus: false }], [31.0, { do: "ring", sel: UI.who("IgG plasma cell"), dur: 6.4, focus: false }],
  ],
});
