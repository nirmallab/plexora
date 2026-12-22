// The sample with no cells yet; Tools -> Segment & Quantify; the four steps in the card,
// the step page beside the image (the first time: Set up segmentation). Narration b01-b03.
PV.story({
  duration: 17.0, hd: true,
  async setup(h) { await UI.channels(h, LOOK, 0); },
  screenPoses: { TOOLS: [420, 200, 1.9], CARD: [560, 380, 1.6] },
  screenCam: [[0, "F"], [6.6, "F"], [7.3, "TOOLS"], [10.2, "TOOLS"], [10.9, "F"], [12.2, "F"], [12.9, "CARD"],
              [15.4, "CARD"], [16.1, "F"], [17.0, "F"]],
  imagePoses: { whole: WHOLE },
  imageCam: [[0, "whole"]],
  voice: [[0.6, "b01"], [7.2, "b02"], [11.0, "b03"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [2.6, { do: "ring", sel: UI.addMask, dur: 2.8, focus: false }],
    [2.4, { do: "move", to: off(UI.addMask, 60, -60), dur: 1.0 }],
    ...PV.tap(7.6, UI.toolsMenu, { move: 1.0 }),
    ...PV.tap(9.1, UI.toolsSq, { move: 0.6 }),
    [13.0, { do: "ring", sel: UI.steps, dur: 2.4, focus: false }],
    [13.1, { do: "move", to: off(UI.steps, 150, 40), dur: 0.9 }],
  ],
});
