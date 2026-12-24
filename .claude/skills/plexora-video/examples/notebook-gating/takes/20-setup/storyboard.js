// The viewer's first question: how the values are stored. Narration b03. State A (Continue saves the choice)
const note = () => [...document.querySelectorAll("dialog.requirements-modal *")].filter((e) => /^Values as stored/.test(e.textContent.trim())).pop();
PV.story({
  duration: 15.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(1, 15.4, { from: -1, at: "top" }),
  screenPoses: { DLG: [960, 540, 2.0] },
  screenCam: [[0, "F"], [0.4, "F"], [1.4, "DLG"], [14.6, "DLG"], [15.4, "F"]],
  voice: [[0.5, "b03"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [3.0, { do: "ring", sel: note, dur: 3.4, focus: false }],
    ...PV.tap(6.6, "dialog.requirements-modal .requirement-inline-check input", { move: 1.0 }),
    ...PV.tap(12.6, 'dialog.requirements-modal [data-action="save"]', { move: 0.9 }),
  ],
});
