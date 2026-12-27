// Cluster 10: one patient's cells. Narration f04. State M
const ready = drive(...shown("Across samples", "8 · Epithelial", /of cluster 8/), () => true);
PV.story({
  duration: 13.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 13.2, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], PLOT: [860, 380, 1.55] },
  screenCam: [[0, "ALL"], [2.4, "ALL"], [3.4, "PLOT"], [13.2, "PLOT"]],
  voice: [[0.4, "f04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "cluster 8", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...hit(1.1, UI.side("Group"), { move: 0.6 }), ...hit(2.2, UI.opt("10 · Immune?"), { move: 0.5, ring: false }), [2.7, { do: "wait", until: drawn(/of cluster 10/), label: "cluster 10", max: 240 }], [2.9, { do: "move", to: [1180, 860], dur: 0.7 }],
    [4.6, { do: "ring", sel: UI.text(GENES, /^a dot is one patient/), dur: 3.4, focus: false }],
  ],
});
