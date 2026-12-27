// A panel a cluster, a bar a gene; cluster 8, then the biggest cluster and its empty bars. Narration c01 c02 c03. State M
PV.story({
  duration: 37.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 37.6),
  screenPoses: { RES: [950, 400, 1.45], EIGHT: [760, 500, 2.1], SIX: [1040, 420, 2.1], SAID: [950, 640, 1.5] },
  screenCam: [[0, "RES"], [8.6, "RES"], [9.8, "EIGHT"], [22.4, "EIGHT"], [23.6, "SIX"], [31.2, "SIX"], [32.4, "RES"], [37.6, "RES"]],
  voice: [[0.5, "c01"], [9.0, "c02"], [23.4, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    [0.02, { do: "wait", until: bars, label: "the bars", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 900], dur: 0.05 }],
    [0.9, { do: "ring", sel: UI.panel(0), dur: 2.2, focus: false }], [5.2, { do: "ring", sel: UI.gene(9, "TAGLN"), dur: 2.6, focus: false }],
    [10.0, { do: "ring", sel: UI.gene(8, "PIGR"), dur: 1.0, focus: false }], [11.2, { do: "ring", sel: UI.gene(8, "KRT8"), dur: 1.0, focus: false }], [12.4, { do: "ring", sel: UI.gene(8, "EPCAM"), dur: 1.0, focus: false }],
    [17.0, { do: "ring", sel: () => UI.panel(8)()?.querySelector(".sm-mk-head"), dur: 3.4, focus: false }],
    [24.2, { do: "ring", sel: UI.panel(6), dur: 5.0, focus: false }],
    [33.0, { do: "ring", sel: UI.text(GENES, /^Top markers of 11 clusters by AUROC: .*across patients\.$/), dur: 4.0, focus: false }],
  ],
});
