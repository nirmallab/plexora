// Batch correction: added by its button, its markers chosen, run. Narration b04-b07. State A1
const MARKERS = ["CD45", "CD3e", "CD20L", "CD11c", "CD163", "CD8a", "Ecad", "CD4", "FOXP3", "CD68", "CD31", "SMA", "SOX10", "MART1"];
PV.story({
  duration: 28.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 28.6),
  screenPoses: { SET: [950, 480, 1.7], PICK: [1010, 700, 1.6] },
  screenCam: [[0, "SET"], [7.8, "SET"], [8.9, "PICK"], [23.6, "PICK"], [24.6, "SET"], [28.6, "SET"]],
  voice: [[0.5, "b04"], [7.6, "b05"], [15.2, "b06"], [24.0, "b07"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(1.0, vis("button", /^Run batch correction before/), { move: 1.0 }),
    [3.2, { do: "wait", until: () => !!within(BATCH, "button", /^Choose$/)(), label: "step added", max: 30 }],
    [3.3, { do: "move", to: [1505, 700], dur: 0.9 }],
    ...PV.tap(7.6, within(BATCH, "button", /^Choose$/), { move: 0.8 }),
    ...PV.tap(9.6, vis("button", /^Clear selection$/), { move: 0.6, ring: false }),
    ...MARKERS.flatMap((m, i) => [[11.0 + i * 0.86, { do: "move", to: beside(UI.marker(m), -40), dur: 0.5 }], [11.6 + i * 0.86, { do: "click" }]]),
    ...PV.tap(23.3, within(BATCH, "button", /^Choose$/), { move: 0.7, ring: false }),
    ...PV.tap(25.0, within(BATCH, "button", /^Run batch correction$/), { move: 0.9 }),
  ],
});
