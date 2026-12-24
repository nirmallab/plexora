// The viewer's first question: how the values are stored. Narration b03. State A (Continue saves the choice)
PV.story({
  duration: 9.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 9.6, { from: -1, at: "top" }),
  screenPoses: { DLG: [960, 540, 1.75] },
  screenCam: [[0, "F"], [0.4, "F"], [1.4, "DLG"], [8.8, "DLG"], [9.6, "F"]],
  voice: [[0.5, "b03"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [2.6, { do: "ring", sel: "dialog.requirements-modal .column-chip, dialog.requirements-modal .requirement-note", dur: 1.6 }],
    ...PV.tap(4.1, "dialog.requirements-modal .requirement-inline-check input", { move: 1.0 }),
    ...PV.tap(6.6, 'dialog.requirements-modal [data-action="save"]', { move: 0.9 }),
  ],
});
