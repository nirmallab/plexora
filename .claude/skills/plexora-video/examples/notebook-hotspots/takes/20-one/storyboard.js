// One cell type's own map: hot, cold, neither. Narration c01 c02. State H1
const ready = mapOf("All on one map", "CRC_34b", 2.2, "Image overlay");
const page = scrollEl(UI.main, [[0, scrollTo(step(HOT), 110)]]), near = wheelIn(11.4, 1.8, 4.5, 0.27, 0.42);
PV.story({
  duration: 17.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(2, 17.8),
  screenPoses: { SIDE: [1130, 440, 1.3], MAP: [950, 440, 1.6] },
  screenCam: [[0, "SIDE"], [4.4, "SIDE"], [5.4, "MAP"], [17.8, "MAP"]],
  voice: [[0.5, "c01"], [11.3, "c02"]],
  tracks(s) { page(s); near(s); },
  cues: [
    [0.02, { do: "wait", until: ready, label: "the map", max: 160 }], [0.1, { do: "cursor", show: true }], [0.1, { do: "move", to: [1300, 860], dur: 0.05 }],
    ...PV.tap(1.0, UI.mode("Tissue map"), { move: 0.9 }), ...PV.tap(3.0, UI.side("Cell type"), { move: 0.6 }), ...PV.tap(4.0, UI.opt("CD8 T cell"), { move: 0.4, ring: false }),
    [5.3, { do: "wait", until: shows(/Neither/), label: "the T cells' map", max: 90 }], [5.4, { do: "move", to: [1330, 900], dur: 0.6 }],
    [5.7, { do: "ring", sel: UI.legend("hot"), dur: 1.4, focus: false }], [7.1, { do: "ring", sel: UI.legend("cold"), dur: 2.6, focus: false }], [9.8, { do: "ring", sel: UI.legend("Neither"), dur: 1.4, focus: false }],
  ],
});
