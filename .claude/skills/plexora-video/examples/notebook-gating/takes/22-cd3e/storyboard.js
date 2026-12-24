// A clear marker: CD3, Auto, and the outlines against the stain. Narration c01-c03. State B
const show = (s, t0, d = 0.6) => { const h = PV.H(), l = window.__plexora.viewerControls?.activeLayer?.(); if (l) h.iv.setLayerOpacity?.(l.name, Math.max(0, Math.min(1, (s - t0) / d))); };
PV.story({
  duration: 21.2, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [NUC, ["CD3e", "#ff2b2b", [320, 1700]]], 1);
    UI.outlines(h);
  },
  hud: hud(2, 21.2, { at: "top" }),
  screenPoses: { PANEL: [560, 400, 1.6], AUTO: [420, 400, 2.0], MID: [1100, 520, 1.25] },
  screenCam: [[0, "F"], [0.4, "F"], [1.3, "PANEL"], [4.2, "PANEL"], [5.2, "F"], [5.8, "F"], [6.6, "AUTO"], [9.4, "AUTO"], [10.4, "MID"], [21.2, "MID"]],
  imagePoses: { whole: [860, 1032, 3500], field: [620, 960, 1100], close: [600, 980, 620] },
  imageCam: [[0, "whole"], [2.6, "whole"], [5.6, "field"], [12.8, "field"], [15.0, "close"], [21.2, "close"]],
  tracks(s) { show(s, 8.0); },
  voice: [[0.4, "c01"], [5.7, "c02"], [13.0, "c03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.6, UI.markerInput, { move: 0.8, ring: false }),
    [1.9, { do: "type", text: "CD3", cps: 12 }],
    ...PV.tap(2.4, UI.option("CD3e"), { move: 0.5, ring: false }),
    ...PV.tap(6.0, UI.auto, { move: 0.8 }),
    [8.6, { do: "move", to: [1150, 640], dur: 1.4 }],
    [15.8, { do: "key", key: "t", cap: "T" }],
    [17.4, { do: "key", key: "t", cap: "T" }],
  ],
});
