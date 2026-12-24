// A harder marker: CD4 is faint on macrophages, so Auto stops above them; CD163 says which they are, and the gate
// comes down to 6.58 (gates.json). Narration c04-c08. State B
const show = (s, t0, d = 0.6) => { const h = PV.H(), l = window.__plexora.viewerControls?.activeLayer?.(); if (l) h.iv.setLayerOpacity?.(l.name, Math.max(0, Math.min(1, (s - t0) / d))); };
const eye = (name) => () => UI.row(name)?.querySelector(".channel-slot-eye");
PV.story({
  duration: 38.8, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [NUC, ["CD4", "#ff2b2b", [300, 6500]], ["CD163", "#2ee86b", [2000, 20000], false]], 1);
    UI.gate(h, "CD4");
    UI.outlines(h);
  },
  hud: hud(2, 38.8, { at: "top", from: -1 }),
  screenPoses: { AUTO: [420, 400, 2.0], ROWS: [420, 340, 1.9], MID: [1100, 520, 1.25], GATE: [760, 480, 1.3] },
  screenCam: [[0, "MID"], [6.0, "MID"], [6.9, "AUTO"], [9.0, "AUTO"], [10.0, "MID"], [13.4, "MID"], [14.4, "ROWS"], [17.0, "ROWS"], [18.0, "MID"],
              [22.2, "MID"], [23.2, "GATE"], [30.2, "GATE"], [31.4, "MID"], [38.8, "MID"]],
  imagePoses: { wide: [11000, 15500, 1500], field: [10450, 16430, 900], late: [10450, 16430, 760] },
  imageCam: [[0, "wide"], [2.6, "wide"], [5.0, "field"], [31.4, "field"], [37.0, "late"]],
  tracks(s) { show(s, 8.2); slide.track(s); },
  voice: [[0.4, "c04"], [6.7, "c05"], [14.1, "c06"], [23.9, "c07"], [31.6, "c08"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(6.7, UI.auto, { move: 0.8 }),
    [9.4, { do: "move", to: [1180, 620], dur: 1.2 }],
    ...PV.tap(13.6, UI.imageHeader, { move: 0.9, ring: false }),
    ...PV.tap(15.3, eye("CD163"), { move: 0.7 }),
    [17.6, { do: "move", to: [1240, 700], dur: 1.2 }],
    ...PV.tap(22.4, UI.gateHeader, { move: 0.9, ring: false }),
    ...slide(24.6, 6.58, { move: 0.8, carry: 3.0 }),
    [31.0, { do: "move", to: [1300, 760], dur: 1.2 }],
  ],
});
