// Step 3, Run: what is measured (Shape and Cell compartments switched on), where the files
// go, the formats and the device; Run; the stages; the real run cut (its length in the
// caption) until it is done. Narration e01-e05.
const job = () => UI.sq()?.state?.job || {};
PV.story({
  duration: 41.0, hd: true,
  async setup(h) { await UI.channels(h, LOOK, 0); },
  stepCards: [[0, 2.4, "Step 3", "Run on the whole image"]],
  hud: hud(LABEL, N, [[2.6, 3, "Run"], [35.6, 4, "Review"]], 41.0),
  screenPoses: { MEAS: [1600, 330, 1.8], SAVE: [1600, 560, 1.8], FOOT: [1600, 660, 1.8], RUN: [1600, 330, 1.8] },
  screenCam: [[0, "F"], [2.5, "F"], [3.2, "MEAS"], [15.0, "MEAS"], [15.7, "SAVE"], [22.6, "SAVE"], [23.3, "FOOT"],
              [29.4, "FOOT"], [30.6, "RUN"], [41.0, "RUN"]],
  imagePoses: { edge: EDGE },
  imageCam: [[0, "edge"]],
  voice: [[2.7, "e01"], [8.6, "e02"], [15.4, "e03"], [23.0, "e04"], [30.2, "e05"]],
  captions: [[36.4, 40.4, () => {
    // The run's own clock (segment + quantify seconds, from the job): frames are drawn
    // while it works, so the held wait alone is shorter than the run.
    const steps = job().steps || {};
    const secs = Object.values(steps).reduce((a, b) => a + (+b || 0), 0);
    return `Whole image · ${mmss(secs ? secs * 1000 : PV.state.held[0]?.ms || 0)} real time`;
  }]],
  cues: [
    [0, { do: "cursor", show: true }],
    [3.2, { do: "ring", sel: vis(".sq-page .sq-card"), dur: 4.4, focus: false }],
    [3.1, { do: "move", to: off(UI.prow("Intensity"), 60, 0), dur: 1.0 }],
    ...PV.tap(9.4, UI.sw("Shape"), { move: 0.9 }),
    ...PV.tap(11.6, UI.sw("Cell compartments"), { move: 0.6 }),
    [15.8, { do: "ring", sel: UI.save, dur: 3.2, focus: false }],
    [15.7, { do: "move", to: off(UI.save, 80, -10), dur: 0.9 }],
    [19.2, { do: "ring", sel: UI.saveFiles, dur: 2.8, focus: false }],
    [23.4, { do: "ring", sel: UI.device, dur: 3.6, focus: false }],
    [23.3, { do: "move", to: UI.device, dur: 0.9 }],
    ...PV.tap(29.4, UI.primary, { move: 0.9 }),
    [31.2, { do: "move", to: off(UI.head, 0, 60), dur: 0.9 }],
    // the stages for a moment, then the rest of the real run is cut
    [35.0, { do: "wait", label: "run", max: 3600, until: () => job().state === "done" && !!document.querySelector(".sq-hero") }],
  ],
});
