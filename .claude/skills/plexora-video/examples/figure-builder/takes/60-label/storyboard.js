// Chapter 3: label. Select all; Channel labels: the size typed first (14 pt, so the names
// read in print), then the preset Channels -> +: each channel's name, in its colour, on
// every panel. Scale bars -> length 50 um for all four. Narration f01-f02.
PV.story({
  duration: 16.4, hd: false,
  hud: hud(LABEL, N, [[0.4, 3, "Label"]], 16.4),
  screenPoses: { INSP: [1690, 420, 1.8], PAGE: [950, 520, 1.45] },
  screenCam: [[0, "F"], [1.1, "F"], [1.8, "INSP"], [8.4, "INSP"], [9.0, "PAGE"], [9.9, "PAGE"], [10.5, "INSP"],
              [13.9, "INSP"], [14.5, "PAGE"], [16.4, "PAGE"]],
  voice: [[0.5, "f01"], [9.7, "f02"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.3, { do: "move", to: [1400, 700], dur: 0.6 }],
    key(1.0, "Meta+a", "⌘+A"),
    ...PV.tap(1.6, UI.section("Channel labels"), { move: 0.8 }),
    ...PV.tap(3.0, UI.labelSize, { move: 0.5 }),
    [3.9, { do: "key", key: "Meta+a" }],
    [4.0, { do: "type", text: "14", cps: 8 }],
    ...PV.tap(4.7, UI.newLabel, { move: 0.5 }),
    ...PV.tap(5.7, UI.choice("Channels"), { move: 0.4 }),
    ...PV.tap(6.6, UI.addLabel, { move: 0.5 }),
    ...PV.tap(10.3, UI.section("Scale bars"), { move: 0.7 }),
    ...PV.tap(11.6, UI.scaleLength, { move: 0.6 }),
    [12.7, { do: "key", key: "Meta+a" }],
    [12.8, { do: "type", text: "50", cps: 10 }],
    [13.6, { do: "move", to: [1400, 760], dur: 0.8 }],
  ],
});
