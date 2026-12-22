// The first time: Set up segmentation. What it installs; Set up; the stages and pip's
// lines as they come; the rest of the real wait cut; ready, the Model page, with the real
// time the setup took (the app's own count) in the caption. Narration s01-s04.
const setupJob = () => UI.sq()?.state?.status?.setup;
PV.story({
  duration: 28.0, hd: true,
  async setup(h) { await UI.channels(h, LOOK, 0); },
  stepCards: [[0, 2.4, "First time", "Set up segmentation"]],
  screenPoses: { SET: [1560, 250, 1.8] },
  screenCam: [[0, "F"], [2.5, "F"], [3.2, "SET"], [26.6, "SET"], [27.4, "F"], [28.0, "F"]],
  imagePoses: { whole: WHOLE },
  imageCam: [[0, "whole"]],
  voice: [[2.7, "s01"], [12.6, "s02"], [17.2, "s03"], [23.0, "s04"]],
  captions: [[21.4, 26.4, () => `Set up in ${mmss((setupJob()?.seconds || 0) * 1000)} (real time)`]],
  cues: [
    [0, { do: "cursor", show: true }],
    [3.4, { do: "ring", sel: vis(".sq-page .sq-card"), dur: 5.6, focus: false }],
    [3.3, { do: "move", to: off(vis(".sq-page .sq-card"), 120, 0), dur: 1.0 }],
    [12.8, { do: "ring", sel: UI.pixel, dur: 2.0, focus: false }],
    ...PV.tap(15.0, UI.primary, { move: 0.9 }),
    [16.8, { do: "move", to: off(UI.head, 0, 40), dur: 1.0 }],
    // the stages for as long as they run while filming, then the rest is cut
    [20.8, { do: "wait", label: "setup", max: 2400, until: () => UI.sq()?.state?.status?.ready && !!document.querySelector(".sq-model-field") }],
  ],
});
