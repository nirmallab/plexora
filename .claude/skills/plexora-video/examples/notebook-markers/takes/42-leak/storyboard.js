// Cluster 1: its top gene is in half of all the other cells. Narration e04. State M
const ready = drive(...shown("In and outside", "7 · Myeloid (likely)", /cluster 7/), () => true);
PV.story({
  duration: 15.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 15.2, { from: -1 }),
  screenPoses: { ALL: [1130, 420, 1.3], PLOT: [880, 470, 1.4] },
  screenCam: [[0, "ALL"], [2.6, "ALL"], [3.8, "PLOT"], [15.2, "PLOT"]],
  voice: [[0.4, "e04"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(GENES), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "cluster 7", max: 240 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1500, 760], dur: 0.05 }],
    ...hit(0.9, UI.side("Group"), { move: 0.6 }), ...hit(1.9, UI.opt("1 · Unknown"), { move: 0.5, ring: false }), [2.4, { do: "wait", until: drawn(/cluster 1 /), label: "cluster 1", max: 240 }], [2.6, { do: "move", to: [1180, 860], dur: 0.7 }],
    [3.6, { do: "ring", sel: UI.near("ighg1", 51.7, 93.5, 34, 26), dur: 6.6, focus: false }],
  ],
});
