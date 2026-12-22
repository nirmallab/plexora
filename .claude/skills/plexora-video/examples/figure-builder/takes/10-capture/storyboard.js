// Chapter 1: capture. Tools -> Figure Builder; the dock arrives top right. C arms the
// frame, a drag over the whole section sets it, S takes it: capture 1 lands in the strip.
// Narration b01-b03.
PV.story({
  duration: 18.0, hd: true,
  async setup(h) { await UI.channels(h, LOOK, 2); },
  hud: hud(LABEL, N, [[0.4, 1, "Capture"]], 18.0),
  screenPoses: { TOOLS: [420, 200, 1.9], DOCK: [1660, 230, 2.0] },
  screenCam: [[0, "F"], [0.6, "F"], [1.3, "TOOLS"], [3.2, "TOOLS"], [3.9, "DOCK"], [5.4, "DOCK"], [6.1, "F"],
              [12.4, "F"], [13.1, "DOCK"], [16.4, "DOCK"], [17.1, "F"], [18.0, "F"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.5, "b01"], [5.4, "b02"], [11.6, "b03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.9, UI.toolsMenu, { move: 1.0 }),
    ...PV.tap(2.4, UI.toolsFb, { move: 0.6 }),
    [4.0, { do: "ring", sel: UI.dock, dur: 1.6 }],
    [4.2, { do: "move", to: [1280, 620], dur: 1.2 }],
    key(6.6, "c"),
    ...drag(7.4, UI.at(70, 70), UI.at(1995, 1995), { move: 0.9, carry: 1.6 }),
    [10.6, { do: "move", to: [1340, 860], dur: 0.8 }],
    key(11.8, "s"),
    [13.4, { do: "ring", sel: UI.strip, dur: 2.6 }],
  ],
});
