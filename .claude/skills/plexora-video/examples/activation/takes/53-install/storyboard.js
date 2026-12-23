// Back on the offline computer: Offline file -> choose Plexora's .bioc -> Install; the
// plan is Pro (offline licence). SCIMAP Pro: Licence file on its card -> its .bioc.
// The file dialogs are not filmed: the press is shown, the file goes in by `files`.
// Narration f09-f12.
const SC = scroll([[0, 0], [0.4, 400], [5.8, 0], [9.2, 180]]);
const pf = "../../capture/plexora-env_5f0e9d8c7b6a5f4e.bioc", sf = "../../capture/scimappro-env_5f0e9d8c7b6a5f4e.bioc";
PV.story({
  duration: 18.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 18.6, 0),
  tracks(s) { SC(s); },
  captions: [[11.2, 14.0, "or: scimappro license install <file>"]],
  screenPoses: { ADD: [1086, 640, 1.45], PLAN: [1086, 400, 1.55], SMP: [1086, 520, 1.55], BOTH: [1086, 470, 1.2] },
  screenCam: [[0, "F"], [0.4, "F"], [1.2, "ADD"], [5.6, "ADD"], [6.4, "PLAN"], [9.0, "PLAN"], [9.8, "SMP"], [14.0, "SMP"],
              [14.8, "BOTH"], [18.6, "BOTH"]],
  voice: [[0.4, "f09"], [6.6, "f10"], [9.6, "f11"], [14.6, "f12"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    ...PV.tap(1.3, UI.tab("file"), { move: 0.8 }),
    ...PV.tap(2.6, UI.drop, { move: 0.8, press: true }),
    [3.3, { do: "files", sel: UI.fileInput, paths: [pf] }],
    ...PV.tap(4.4, UI.install, { move: 0.7 }),
    [6.6, { do: "ring", sel: UI.plan, dur: 2.2, focus: false }],
    ...PV.tap(10.4, UI.smpFileButton, { move: 0.9, press: true }),
    [11.6, { do: "files", sel: UI.smpFileInput, paths: [sf] }],
    [15.0, { do: "ring", sel: UI.meta, dur: 3.0, focus: false }],
    [15.2, { do: "ring", sel: UI.smp, dur: 3.0, focus: false }],
  ],
});
