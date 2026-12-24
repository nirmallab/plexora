// A harder marker: some macrophages are bright in CD163 and some faint. Auto stops at the bright ones (6.21); the
// gate comes down to 5.68 (gates.json). Narration c04-c07. State B
const show = (s, t0, d = 0.6) => { const h = PV.H(), l = window.__plexora.viewerControls?.activeLayer?.(); if (l) h.iv.setLayerOpacity?.(l.name, Math.max(0, Math.min(1, (s - t0) / d))); };
PV.story({
  duration: 30.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [NUC, ["CD163", "#ff2b2b", [230, 1500]]], 1);
    UI.gate(h, "CD163");
    UI.outlines(h);
  },
  hud: hud(2, 30.6, { at: "top", from: -1 }),
  screenPoses: { AUTO: [420, 400, 2.0], MID: [1100, 520, 1.25], GATE: [760, 480, 1.3] },
  screenCam: [[0, "MID"], [8.0, "MID"], [8.9, "AUTO"], [10.8, "AUTO"], [11.8, "MID"], [15.2, "MID"], [16.2, "GATE"], [23.0, "GATE"], [24.2, "MID"], [30.6, "MID"]],
  imagePoses: { wide: [1230, 1100, 1700], field: [1560, 1270, 900], late: [1560, 1270, 720] },
  imageCam: [[0, "wide"], [3.4, "wide"], [6.4, "field"], [23.6, "field"], [29.6, "late"]],
  tracks(s) { show(s, 10.2); slide.track(s); },
  voice: [[0.4, "c04"], [8.5, "c05"], [15.9, "c06"], [23.7, "c07"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(8.7, UI.auto, { move: 0.8 }),
    [11.2, { do: "move", to: [1180, 620], dur: 1.2 }],
    ...PV.tap(14.9, UI.gateHeader, { move: 0.9, ring: false }),
    ...slide(16.6, 5.68, { move: 0.8, carry: 3.6 }),
    [23.2, { do: "move", to: [1300, 860], dur: 1.2 }],
  ],
});
