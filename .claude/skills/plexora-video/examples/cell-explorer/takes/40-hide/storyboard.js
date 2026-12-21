// Chapter 4: which categories are drawn. A row click hides Epithelial and brings it back;
// Hide all, then CD8 T cell and Macrophage; the filter ("T cell") narrows the list, not
// the image; Show all. Narration e01-e04.
PV.story({
  duration: 15.0, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST], 0); },
  hud: hud(LABEL, N, [[0.4, 4, "Hide and show"]], 15.0),
  screenPoses: { WIDE: [790, 545, 1.22] },
  screenCam: [[0, "F"], [0.4, "F"], [1.2, "WIDE"], [15.0, "WIDE"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "e01"], [4.2, "e02"], [7.6, "e03"], [11.6, "e04"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.1, UI.rowLabel("Epithelial"), { move: 0.9, ring: false }),
    ...PV.tap(2.9, UI.rowLabel("Epithelial"), { move: 0.2, ring: false }),
    ...PV.tap(4.4, UI.hideAll, { move: 0.8 }),
    ...PV.tap(5.6, UI.rowLabel("CD8 T cell"), { move: 0.7, ring: false }),
    ...PV.tap(6.5, UI.rowLabel("Macrophage"), { move: 0.6, ring: false }),
    ...PV.tap(7.9, UI.searchToggle, { move: 0.8 }),
    [9.1, { do: "type", text: "T cell", cps: 12 }],
    [10.6, { do: "ring", sel: UI.legend, dur: 1.6 }],
    [11.0, { do: "key", key: "Escape" }],
    ...PV.tap(11.8, UI.showAll, { move: 0.8 }),
    [13.4, { do: "move", to: [1500, 760], dur: 1.0 }],
  ],
});
