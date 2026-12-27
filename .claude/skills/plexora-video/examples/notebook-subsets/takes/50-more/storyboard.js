// More conditions, the switch that turns one around, All of and Any of; the markers; undo. Narration f01 f02. State S4 (nothing kept)
const ready = opened("In the tumor", { image: "CRC_34b" });
const hist = (fx, fy) => () => { const r = vis(".sbb .sb-hist")().getBoundingClientRect(); return [r.left + r.width * fx, r.top + r.height * fy]; };
PV.story({
  duration: 35.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 35.4),
  screenPoses: { CARD: [600, 440, 1.5], PANEL: [662, 480, 1.45], UNDO: [1415, 284, 1.9] },
  screenCam: [[0, "CARD"], [3.4, "CARD"], [4.4, "PANEL"], [29.2, "PANEL"], [30.3, "UNDO"], [31.9, "UNDO"], [33.0, "PANEL"], [35.4, "PANEL"]],
  voice: [[0.5, "f01"], [23.6, "f02"]],
  cues: [
    ...from(ready, 900, 760),
    ...at(2.8, vis(".sb-card .is-link"), 0.8, UI.btn(/Condition$/), "the panel"), ...at(6.6, UI.btn(/Condition$/), 0.7, UI.kind("Marker expression"), "the kinds"),
    ...at(8.0, UI.kind("Marker expression"), 0.6, UI.row(/^Ki67/), "the markers"), ...at(9.2, UI.row(/^Ki67/), 0.6, vis(".sbb .sb-hist"), "its values"),
    move(9.5, hist(0.5, 0.5), 0.5), [10.1, { do: "down" }], move(10.2, hist(0.985, 0.55), 1.2), [11.5, { do: "up" }],
    ring(12.6, vis(".sbb .sbb-toggle"), 2.6), ...at(16.0, UI.btn(/^Add the condition$/), 0.7, UI.seg("Any of"), "two conditions"),
    ring(17.0, UI.seg("All of"), 1.8), ...at(20.4, UI.seg("Any of"), 0.7), move(21.0, [1130, 700], 0.6),
    ...at(24.6, UI.part(1), 0.8, vis(".sbb .sbb-mpill"), "the markers"), ...at(27.2, vis(".sbb .sbb-mpill", /CD31$/), 0.6), ...at(28.0, vis(".sbb .sbb-mpill", /SMA$/), 0.5),
    ...at(30.9, UI.undo, 1.0), ...at(31.6, UI.undo, 0.1), move(32.0, [1120, 420], 1.0), ring(33.2, vis(".sb-card *", /^All 16 markers$/), 1.8),
  ],
});
