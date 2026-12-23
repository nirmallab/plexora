// Step 1, continued. The new notebook opens on Prepare data (scimapSetup.js): Next, Next,
// Prepare data (real; the wait cue cuts the run), then the first-time chooser "How would
// you like to work?" (scimapWorkflow.js). Guided analysis is clicked: its numbered steps in
// the left bar; then Switch to Custom analysis. Narration b02-b06.
PV.story({
  duration: 24.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 24.0, 0.2, [[15.6, 22.4]]),
  screenPoses: { SETUP: [960, 420, 1.3], FOOT: [1100, 640, 1.25], DLG: [960, 540, 1.45], WF: [200, 470, 1.6], BAR: [260, 820, 1.6] },
  screenCam: [[0, "F"], [1.2, "F"], [2.2, "SETUP"], [6.4, "SETUP"], [7.2, "FOOT"], [10.6, "FOOT"], [11.4, "F"],
              [11.6, "F"], [12.4, "DLG"], [15.0, "DLG"], [15.8, "F"], [16.4, "WF"], [19.0, "WF"], [19.6, "BAR"],
              [21.4, "BAR"], [22.2, "F"], [24.0, "F"]],
  voice: [[0.3, "b02"], [5.9, "b03"], [11.6, "b04"], [13.7, "b05"], [19.0, "b06"]],
  captions: [[2.4, 5.6, "Prepare data: three tables → one file"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [2.6, { do: "ring", sel: () => document.querySelector("main.sm-setup .sm-steps, main.sm-setup ol, main.sm-setup nav"), dur: 2.6, focus: false }],
    ...PV.tap(6.5, UI.next, { move: 0.8 }),
    ...PV.tap(7.9, UI.next, { move: 0.5 }),
    [8.9, { do: "ring", sel: UI.cellsRow, dur: 1.4, focus: false }],
    ...PV.tap(9.7, UI.prepare, { move: 0.6 }),
    [10.9, { do: "wait", until: () => !!document.querySelector("button.sm-mode-card"), label: "Prepare data", max: 180 }],
    [11.0, { do: "move", to: [960, 760], dur: 0.8 }],
    [12.2, { do: "ring", sel: UI.modeDialog, dur: 1.6, focus: false }],
    // the click lands on the card's icon, not its centre: when the dialog closes, the centre is
    // over Check quality's "Plexora image QC" switch, whose tooltip would open under the cursor
    [14.2, { do: "ring", sel: UI.modeCard("guided"), dur: 1.0, focus: false }],
    ...PV.tap(13.8, () => { const r = document.querySelector(UI.modeCard("guided"))?.getBoundingClientRect();
      return r && [r.left + 30, r.top + 30]; }, { move: 0.9, ring: false }),
    [15.3, { do: "move", to: [150, 640], dur: 0.9 }],
    [16.6, { do: "ring", sel: UI.wfSteps, dur: 2.2, focus: false }],
    ...PV.tap(19.6, UI.toCustom, { move: 1.0 }),
    [22.0, { do: "move", to: [960, 700], dur: 1.0 }],
  ],
});
