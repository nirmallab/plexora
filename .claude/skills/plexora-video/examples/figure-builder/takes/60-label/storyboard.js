// Chapter 3: label. Select all; Channel labels -> Channels -> +: each channel's name, in
// its colour, on every panel. Scale bars -> length 50 um for all four. Narration f01-f02.
PV.story({
  duration: 14.0, hd: false,
  hud: hud(LABEL, N, [[0.4, 3, "Label"]], 14.0),
  screenPoses: { INSP: [1690, 420, 1.8], PAGE: [950, 520, 1.45] },
  screenCam: [[0, "F"], [1.1, "F"], [1.8, "INSP"], [5.4, "INSP"], [6.0, "PAGE"], [6.8, "PAGE"], [7.4, "INSP"],
              [9.9, "INSP"], [10.5, "PAGE"], [13.2, "PAGE"], [14.0, "PAGE"]],
  voice: [[0.5, "f01"], [6.6, "f02"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.3, { do: "move", to: [1400, 700], dur: 0.6 }],
    key(1.0, "Meta+a", "⌘+A"),
    ...PV.tap(1.6, UI.section("Channel labels"), { move: 0.8 }),
    ...PV.tap(2.9, UI.newLabel, { move: 0.5 }),
    ...PV.tap(3.9, UI.choice("Channels"), { move: 0.4 }),
    ...PV.tap(4.7, UI.addLabel, { move: 0.5 }),
    ...PV.tap(6.9, UI.section("Scale bars"), { move: 0.7 }),
    ...PV.tap(8.2, UI.scaleLength, { move: 0.6 }),
    [9.3, { do: "key", key: "Meta+a" }],
    [9.4, { do: "type", text: "50", cps: 10 }],
    [10.2, { do: "move", to: [1400, 760], dur: 0.8 }],
  ],
});
