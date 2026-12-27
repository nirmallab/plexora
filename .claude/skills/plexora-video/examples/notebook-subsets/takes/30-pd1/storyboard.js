// One level down: the T cells positive for PD-1, what the percent is of, and the name. Narration d01-d03. State S2 (leaves S3)
const ready = opened("T cells");
PV.story({
  duration: 41.2, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(3, 41.2),
  screenPoses: { TREE: [1150, 600, 1.8], PANEL: [662, 480, 1.45], CARD: [480, 330, 1.9], BOTH: [845, 560, 1.15], MAP: [1360, 740, 1.6] },
  screenCam: [[0, "TREE"], [3.6, "TREE"], [4.6, "PANEL"], [15.0, "PANEL"], [16.0, "CARD"], [24.6, "CARD"], [25.7, "MAP"], [34.8, "MAP"], [36.0, "CARD"], [38.4, "CARD"], [39.3, "BOTH"], [41.2, "BOTH"]],
  voice: [[0.5, "d01"], [13.7, "d02"], [24.5, "d03"]],
  cues: [
    ...from(ready, 1350, 800),
    ...at(3.4, UI.plus("T cells"), 0.8, UI.kind("Gate"), "the kinds"), ...at(5.6, UI.kind("Gate"), 0.7, UI.row(/^PD-1$/), "the gates"),
    ...at(7.0, UI.row(/^PD-1$/), 0.7, UI.seg("positive"), "the gate"), ring(8.0, UI.seg("positive"), 1.2),
    ...at(9.8, UI.btn(/^Add the condition$/), 0.7, say(UI.foot, /6,479/), "the count"), move(10.4, [1120, 330], 0.8),
    ring(10.4, UI.foot, 2.8), ring(16.6, vis(".sb-from"), 2.4), ring(19.0, vis(".sb-result"), 4.4), ring(28.0, UI.node("Subset 3"), 2.2),
    ...[[35.2, { do: "move", to: UI.name, dur: 0.8 }], [36.2, { do: "click", count: 3 }], [36.5, { do: "type", text: "PD-1 positive", cps: 11 }], [38.0, { do: "call", fn: () => UI.name().blur() }]],
    ...at(39.4, UI.finish, 0.9, () => !!UI.badge("PD-1 positive")(), "made and in use"), move(39.7, [1400, 700], 0.7),
  ],
});
