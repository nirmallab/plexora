// The next image: the gates came with it, and CD3, dimmer here, is brought down to this image's own gate (5.98,
// gates.json). Narration n02-n04. State C (opening the image carries the gates over, as N does)
const show = (s, t0, d = 0.6) => { const h = PV.H(), l = window.__plexora.viewerControls?.activeLayer?.(); if (l) h.iv.setLayerOpacity?.(l.name, Math.max(0, Math.min(1, (s - t0) / d))); };
PV.story({
  duration: 22.0, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [NUC, ["CD3e", "#ff2b2b", [280, 1050]]], 1);
    UI.gate(h, "CD3e");
    UI.outlines(h);
  },
  hud: hud(2, 22.0, { at: "top", from: -1 }),
  screenPoses: { TOAST: [1520, 820, 1.75], MID: [1100, 520, 1.25], GATE: [760, 480, 1.3], CARD: [1140, 860, 1.7] },
  screenCam: [[0, "F"], [0.9, "F"], [1.9, "TOAST"], [5.3, "TOAST"], [6.4, "MID"], [8.6, "MID"], [9.6, "GATE"], [14.6, "GATE"], [15.6, "F"], [18.6, "F"], [19.6, "CARD"], [22.0, "CARD"]],
  imagePoses: { whole: [860, 1032, 3500], field: [1560, 480, 1100], close: [1560, 480, 800] },
  imageCam: [[0, "whole"], [5.0, "whole"], [7.4, "field"], [8.4, "field"], [10.4, "close"], [14.8, "close"], [17.2, "whole"]],
  tracks(s) { show(s, 0.6); slide.track(s); },
  voice: [[0.5, "n02"], [6.0, "n03"], [15.0, "n04"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(8.4, UI.gateHeader, { move: 0.9, ring: false }),
    ...slide(9.8, 5.98, { move: 0.8, carry: 2.2 }),
    [14.4, { do: "move", to: [1300, 860], dur: 1.2 }],
    ...PV.tap(19.2, UI.back, { move: 1.0, press: true }),
  ],
});
