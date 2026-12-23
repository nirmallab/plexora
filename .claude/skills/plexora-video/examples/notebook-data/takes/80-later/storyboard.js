// Step 5: change it later, on the prepared CRC notebook. Data settings on the Prepare step
// (Edit data settings: Cancel); the step's menu, Settings: the setup on Review; its close.
// Narration k01-k02.
PV.story({
  duration: 18.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  hud: hud(5, 18.0, 2.4),
  stepCards: [[0, 2.4, "Step 5", "Change it later"]],
  screenPoses: { HEAD: [1150, 230, 1.6], DLG: [960, 540, 1.35], SUM: [760, 560, 1.3] },
  screenCam: [[0, "F"], [2.4, "F"], [3.0, "HEAD"], [4.0, "HEAD"], [4.6, "F"], [7.4, "F"], [8.0, "HEAD"], [10.8, "HEAD"],
              [11.6, "F"], [18.0, "F"]],
  voice: [[0.3, "k01"], [8.2, "k02"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    ...PV.tap(2.6, UI.dataSettings, { move: 0.9 }),
    [4.8, { do: "ring", sel: () => [...document.querySelectorAll("dialog[open], [role=dialog]")].filter((d) => d.offsetParent || d.open).pop(), dur: 2.2, focus: false }],
    ...PV.tap(6.4, vis("dialog[open] button, [role=dialog] button", /^Cancel$/), { move: 0.7 }),
    ...PV.tap(8.4, UI.stepMenu, { move: 0.8 }),
    ...PV.tap(9.9, UI.menuItem("Settings"), { move: 0.6 }),
    [11.6, { do: "ring", sel: () => document.querySelector("main.sm-setup .is-summary"), dur: 2.0, focus: false }],
    [13.8, { do: "ring", sel: vis("main.sm-setup button.sm-setup-go", /Prepare/), dur: 1.6 }],
    ...PV.tap(15.6, UI.close, { move: 0.8 }),
  ],
});
