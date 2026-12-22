// Step 1, the model page: Quantify from a mask (a mask made elsewhere); the model list
// (InstanSeg; Add models… opens Manage models: Cellpose-SAM, its licence and the tick it
// asks for, not installed here); the inputs it suggests, and SMA added; Find (Nuclei shows
// Grow each nucleus; back to Both); the model's settings; the pixel size; on to Preview.
// Narration b04, c01-c09.
PV.story({
  duration: 81.0, hd: true,
  async setup(h) { await UI.channels(h, LOOK, 0); },
  stepCards: [[0, 2.4, "Step 1", "Choose a model"]],
  hud: hud(LABEL, N, [[2.6, 1, "Model"]], 81.0),
  screenPoses: { TOP: [1600, 300, 1.8], INPUTS: [1600, 430, 1.8], FIND: [1600, 560, 1.8], SET: [1600, 640, 1.8],
                 FOOT: [1600, 680, 1.8], MM: [960, 540, 1.25] },
  screenCam: [[0, "F"], [2.5, "F"], [3.2, "TOP"], [16.4, "TOP"], [17.4, "MM"], [28.0, "MM"], [28.9, "TOP"], [30.0, "TOP"],
              [30.7, "INPUTS"], [43.8, "INPUTS"], [44.5, "FIND"], [57.4, "FIND"], [58.1, "SET"], [70.0, "SET"],
              [70.7, "FOOT"], [79.0, "FOOT"], [79.8, "F"], [81.0, "F"]],
  imagePoses: { whole: WHOLE },
  imageCam: [[0, "whole"]],
  voice: [[2.7, "b04"], [8.2, "c01"], [14.5, "c02"], [19.5, "c02b"], [28.1, "c02c"], [30.6, "c03"], [38.4, "c04"],
          [44.2, "c05"], [50.2, "c06"], [57.8, "c07"], [66.4, "c08"], [70.5, "c09"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [3.2, { do: "ring", sel: UI.quantifyLink, dur: 3.8 }],
    [3.1, { do: "move", to: UI.quantifyLink, dur: 1.0 }],
    // the model list, and Add models…
    ...PV.tap(8.8, UI.modelField, { move: 1.0 }),
    [10.9, { do: "move", to: UI.ddItem("InstanSeg"), dur: 0.8 }],
    [11.0, { do: "ring", sel: UI.ddItem("InstanSeg"), dur: 2.8, focus: false }],
    [14.6, { do: "move", to: UI.ddItem("Add models"), dur: 0.7 }],
    ...PV.tap(15.6, UI.ddItem("Add models"), { move: 0.4 }),
    // Manage models: Cellpose-SAM, its licence, the tick (left for the user), Install
    ...PV.tap(19.6, UI.mmItem("Cellpose-SAM"), { move: 1.0 }),
    [21.6, { do: "ring", sel: UI.mmLicence, dur: 2.4, focus: false }],
    [21.5, { do: "move", to: off(UI.mmLicence, 0, 18), dur: 0.9 }],
    [24.2, { do: "ring", sel: UI.mmTick, dur: 2.0, focus: false }],
    [24.1, { do: "move", to: UI.mmTick, dur: 0.8 }],
    [26.3, { do: "ring", sel: UI.mmInstall, dur: 1.6, focus: false }],
    [26.2, { do: "move", to: UI.mmInstall, dur: 0.7 }],
    ...PV.tap(28.0, UI.mmClose, { move: 0.8 }),
    // the inputs, and SMA added
    [31.2, { do: "ring", sel: UI.inputs, dur: 5.6, focus: false }],
    [31.4, { do: "move", to: off(UI.inputs, 120, 0), dur: 1.0 }],
    ...PV.tap(38.5, UI.addChannel, { move: 0.8 }),
    [39.9, { do: "call", fn: () => UI.reveal("SMA") }],
    ...PV.tap(40.2, UI.ddItem("SMA"), { move: 0.7 }),
    [42.3, { do: "move", to: UI.chanX("SMA"), dur: 0.7 }],
    [42.4, { do: "ring", sel: UI.chan("SMA"), dur: 1.6, focus: false }],
    // Find
    [44.8, { do: "ring", sel: UI.find, dur: 4.6, focus: false }],
    [44.9, { do: "move", to: off(UI.find, 0, 34), dur: 0.9 }],
    ...PV.tap(50.4, UI.opt("Nuclei"), { move: 0.8 }),
    ...PV.tap(52.4, UI.grow, { move: 0.8 }),
    [53.7, { do: "type", text: "3", cps: 8 }],
    [54.1, { do: "key", key: "Enter" }],
    [54.3, { do: "ring", sel: UI.growRow, dur: 1.6, focus: false }],
    ...PV.tap(55.8, UI.opt("Both"), { move: 0.8 }),
    // Settings
    ...PV.tap(57.9, UI.settings, { move: 0.9 }),
    [59.4, { do: "call", fn: UI.scrollTo(UI.prow("Seed threshold")) }],
    [60.0, { do: "ring", sel: UI.prow("Seed threshold"), dur: 2.8, focus: false }],
    [59.8, { do: "move", to: UI.prow("Seed threshold"), dur: 0.8 }],
    [62.8, { do: "ring", sel: UI.prow("Mask threshold"), dur: 2.8, focus: false }],
    [62.7, { do: "move", to: UI.prow("Mask threshold"), dur: 0.7 }],
    ...PV.tap(67.4, UI.settings, { move: 0.9 }),
    // the pixel size, then on to Preview
    [71.0, { do: "ring", sel: UI.pixel, dur: 3.6 }],
    [70.9, { do: "move", to: UI.pixel, dur: 0.9 }],
    ...PV.tap(77.8, UI.primary, { move: 0.9 }),
  ],
});
