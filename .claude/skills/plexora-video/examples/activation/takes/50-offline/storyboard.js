// Step 5: no internet, or activation blocked: Offline file. Its panel says what to run.
// Narration f01, f02.
const SC = scroll([[0, 0], [2.6, 400]]);
PV.story({
  duration: 10.8, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  stepCards: [[0, 2.4, "Step 5", "No internet? Use an offline file"]],
  hud: hud(5, 10.8, 2.6),
  tracks(s) { SC(s); },
  screenPoses: { ADD: [1086, 640, 1.45], HELP: [1265, 560, 1.75] },
  screenCam: [[0, "F"], [2.6, "F"], [3.4, "ADD"], [7.4, "ADD"], [8.1, "HELP"], [10.8, "HELP"]],
  voice: [[0.3, "f01"], [6.4, "f02"]],
  cues: [
    [2.8, { do: "cursor", show: true }],
    ...PV.tap(6.3, UI.tab("file"), { move: 0.9 }),
    [8.2, { do: "ring", sel: UI.fileHelp, dur: 2.4, focus: false }],
  ],
});
