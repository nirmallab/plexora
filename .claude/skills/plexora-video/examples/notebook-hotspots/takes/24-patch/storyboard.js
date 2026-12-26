// Patches and lone dots, and a map with no blue. Narration c03. State H1
const ready = mapOf("CD8 T cell", "CRC_18", 2.2);
PV.story({
  duration: 10.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 10.0, { from: -1 }),
  screenPoses: { MAP: [950, 440, 1.6], LOW: [760, 590, 1.9] },
  screenCam: [[0, "MAP"], [0.4, "MAP"], [1.6, "LOW"], [5.0, "LOW"], [6.2, "MAP"], [10.0, "MAP"]],
  voice: [[0.5, "c03"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(HOT), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the map", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1300, 860], dur: 0.05 }],
    [6.6, { do: "ring", sel: UI.legend("cold"), dur: 2.8, focus: false }],
  ],
});
