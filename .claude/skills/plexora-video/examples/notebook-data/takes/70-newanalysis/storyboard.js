// Step 4, continued. Open dataset makes a new notebook on CRC, whose data already has a working
// file: New analysis asks Make a copy of the data / Use the same data (both clicked; the copy kept),
// Continue (real); this notebook's first-time chooser, Custom. The Prepare step keeps the setup's answers.
// Narration j03-j04.
const OPTION = (text) => () => [...document.querySelectorAll("label, button, [role=radio]")]
  .filter((e) => e.offsetParent && e.textContent.trim().startsWith(text)).pop();
PV.story({
  duration: 16.6, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(4, 16.6, 0.2),
  async setup() { for (let i = 0; i < 50 && !OPTION("Use the same data")(); i++) await new Promise((r) => setTimeout(r, 100)); },
  screenPoses: { DLG: [960, 540, 1.6], STEP: [950, 270, 1.5] },
  screenCam: [[0, "F"], [0.4, "F"], [1.2, "DLG"], [9.6, "DLG"], [10.4, "F"], [11.8, "F"], [12.6, "STEP"], [16.6, "STEP"]],
  voice: [[0.3, "j03"], [12.0, "j04"]],
  cues: [
    [0.2, { do: "cursor", show: true }],
    [0.8, { do: "ring", sel: () => OPTION("Make a copy")()?.closest("[role=dialog], .sm-modal, .sm-dialog, dialog") || OPTION("Make a copy")()?.parentElement, dur: 1.6, focus: false }],
    [2.6, { do: "ring", sel: OPTION("Make a copy"), dur: 2.4 }],
    ...PV.tap(5.4, OPTION("Use the same data"), { move: 0.8 }),
    ...PV.tap(7.6, OPTION("Make a copy"), { move: 0.6 }),
    ...PV.tap(8.8, vis("button", /^Continue$/), { move: 0.7 }),
    [10.0, { do: "wait", until: () => !!document.querySelector(UI.modeCard("custom")), label: "the chooser", max: 20 }],
    ...PV.tap(10.2, UI.modeCard("custom"), { move: 0.8 }),
    [12.8, { do: "ring", sel: near("the setup keeps your answers", null, ".sm-cell[data-cell]"), dur: 1.8 }],
    [14.6, { do: "move", to: off(UI.prepBtn, 0, 30), dur: 0.8 }],
    [14.8, { do: "ring", sel: UI.prepBtn, dur: 1.6 }],
  ],
});
