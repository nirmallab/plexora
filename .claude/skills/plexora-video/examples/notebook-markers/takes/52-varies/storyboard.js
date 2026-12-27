// Varies most: LCN2 and OLFM4. Narration f03. State M
const ready = drive(...shown("Across samples", "8 · Epithelial", /of cluster 8/), () => true);
PV.story({
  duration: 16.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 16.2, { from: -1 }),
  screenPoses: { PLOT: [860, 380, 1.55] },
  screenCam: [[0, "PLOT"], [16.2, "PLOT"]],
  voice: [[0.4, "f03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "cluster 8", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1180, 860], dur: 0.05 }],
    ...hit(1.4, UI.seg(/^Varies most$/), { move: 0.9 }), [2.1, { do: "wait", until: drawn(/LCN2|vary most|varies most|differ/i), label: "Varies most", max: 240 }], [2.4, { do: "move", to: [1180, 860], dur: 0.8 }],
    [3.6, { do: "ring", sel: UI.line(GENES, "LCN2", 1.001), dur: 2.6, focus: false }], [6.2, { do: "ring", sel: UI.line(GENES, "OLFM4", 1.001), dur: 3.4, focus: false }],
  ],
});
