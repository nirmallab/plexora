// Who carries each gene, cluster 7: CD74 is everywhere, C1QC and CD163 are not. Narration e01 e02 e03. State M
PV.story({
  duration: 40.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 40.4),
  screenPoses: { ALL: [1130, 420, 1.3], PLOT: [880, 470, 1.4], TOP: [790, 330, 2.0] },
  screenCam: [[0, "ALL"], [6.4, "ALL"], [7.6, "PLOT"], [13.0, "PLOT"], [14.0, "TOP"], [40.4, "TOP"]],
  voice: [[0.5, "e01"], [13.2, "e02"], [25.9, "e03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...hit(2.4, UI.view("In and outside"), { move: 0.9 }), [3.2, { do: "wait", until: drawn(/Who carries each gene/), label: "In and outside", max: 240 }],
    ...hit(4.4, UI.side("Group"), { move: 0.7 }), ...hit(5.4, UI.opt("7 · Myeloid (likely)"), { move: 0.5, ring: false }), [6.0, { do: "wait", until: drawn(/cluster 7/), label: "cluster 7", max: 240 }], [6.2, { do: "move", to: [1180, 860], dur: 0.7 }],
    [7.4, { do: "ring", sel: UI.zone("y", -0.11, 0, -0.01, 1), dur: 2.6, focus: false }], [10.4, { do: "ring", sel: UI.zone("x", 0, 1.0, 1, 1.12), dur: 2.4, focus: false }],
    [13.6, { do: "ring", sel: UI.near("cd74", 42.8, 99, 30, 24), dur: 9.6, focus: false }],
    [26.6, { do: "ring", sel: UI.zone("good", 0, 0, 0.24, 0.42), dur: 1.8, focus: false }],
    [28.6, { do: "ring", sel: UI.near("c1qc", 14.2, 85.5, 38, 12), dur: 5.0, focus: false }], [34.0, { do: "ring", sel: UI.near("cd163", 9, 66, 26, 26), dur: 5.6, focus: false }],
  ],
});
