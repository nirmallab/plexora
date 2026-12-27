// A dot a patient: cluster 8 holds in all nine. Narration f01 f02. State M
PV.story({
  duration: 20.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 20.4),
  screenPoses: { ALL: [1130, 420, 1.3], PLOT: [860, 380, 1.55] },
  screenCam: [[0, "ALL"], [5.6, "ALL"], [6.8, "PLOT"], [20.4, "PLOT"]],
  voice: [[0.5, "f01"], [13.4, "f02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    sidebar, [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...hit(3.3, UI.view("Across samples"), { move: 0.9 }), [3.9, { do: "wait", until: drawn(/patient by patient/), label: "Across samples", max: 240 }],
    ...hit(4.7, UI.side("Group"), { move: 0.5 }), ...hit(5.6, UI.opt("8 · Epithelial"), { move: 0.5, ring: false }), [6.0, { do: "wait", until: drawn(/of cluster 8/), label: "cluster 8", max: 240 }], [6.2, { do: "move", to: [1180, 860], dur: 0.7 }],
    [7.0, { do: "ring", sel: UI.near("sm", 0.75, "EPCAM", 14, 14), dur: 1.3, focus: false }], [8.6, { do: "ring", sel: UI.near("med", 0.907, "EPCAM", 14, 14), dur: 1.5, focus: false }],
    [13.8, { do: "ring", sel: UI.line(GENES, "KRT8", 1.001), dur: 1.4, focus: false }], [15.2, { do: "ring", sel: UI.line(GENES, "EPCAM", 1.001), dur: 1.6, focus: false }],
    [17.0, { do: "ring", sel: UI.zone("half", -0.02, 0, 0.03, 1), dur: 1.6, focus: false }],
  ],
});
