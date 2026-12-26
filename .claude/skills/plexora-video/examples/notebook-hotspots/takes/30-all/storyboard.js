// All on one map, then the stricter Hot together. Narration d01 d02. State H1
const ready = mapOf("CD8 T cell", "CRC_26", 2.2);
PV.story({
  duration: 22.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 22.2),
  screenPoses: { SIDE: [1130, 440, 1.3], MAP: [950, 440, 1.6], EDGE: [1060, 420, 2.0], SAID: [950, 640, 1.5] },
  screenCam: [[0, "SIDE"], [2.9, "SIDE"], [3.9, "MAP"], [6.6, "MAP"], [7.7, "EDGE"], [11.9, "EDGE"], [12.9, "SIDE"], [14.8, "SIDE"], [15.8, "MAP"], [18.0, "MAP"], [19.0, "SAID"], [22.2, "SAID"]],
  voice: [[0.5, "d01"], [10.9, "d02"]],
  tracks: scrollEl(UI.main, [[0, scrollTo(step(HOT), 110)]]),
  cues: [
    [0.02, { do: "wait", until: ready, label: "the map", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1420, 760], dur: 0.05 }],
    ...PV.tap(0.8, UI.side("Cell type"), { move: 0.6 }), ...PV.tap(1.9, UI.opt("All on one map"), { move: 0.4, ring: false }),
    [3.2, { do: "wait", until: shows(/2 of 3/), label: "all on one map", max: 90 }], [3.3, { do: "move", to: [1330, 900], dur: 0.6 }],
    [4.4, { do: "ring", sel: UI.legend("CD8 T cell"), dur: 0.8, focus: false }], [5.0, { do: "ring", sel: UI.legend("Macrophage"), dur: 0.8, focus: false }], [5.6, { do: "ring", sel: UI.legend("Endothelial"), dur: 0.9, focus: false }], [6.8, { do: "ring", sel: UI.legend("2 of 3"), dur: 1.8, focus: false }], [8.7, { do: "ring", sel: UI.legend("3 of 3"), dur: 2.6, focus: false }],
    ...PV.tap(12.6, UI.side("Cell type"), { move: 0.6 }), ...PV.tap(13.6, UI.opt("Hot together"), { move: 0.4, ring: false }),
    [14.8, { do: "wait", until: shows(/hotspots_together|Not hot|Neither/), label: "hot together", max: 90 }], [14.9, { do: "move", to: [1330, 960], dur: 0.6 }],
    [18.8, { do: "ring", sel: UI.text(HOT, /^CD8 T cell, Macrophage and Endothelial are concentrated together/), dur: 3.0, focus: false }],
  ],
});
