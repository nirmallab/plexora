// Step 9, last: Log brightness, back on Sample_01. Pan-CK sits on a wide window
// ([600, 9000]) so the tumour reads dim; Log (asinh on every channel) lifts it.
// Log's effect depends on the window -- with Pan-CK on [200, 3800] it floods
// the tumour, and on C37 with the pasted look it dims Pan-CK -- hence this setting.
// Narration v25. UI: .layer-card-menu, the menu's "Log brightness" checkbox item.
const LOOK = [HOECHST, ["AF1", null, null, false], ["CD31", null, null, false],
              ["CD45", "#ff2b2b", [2000, 5200]], ["CD68", null, null, false], ["Pan-CK", "#2ee86b", [600, 9000]]];
PV.story({
  duration: 6.0, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) { await UI.channels(h, LOOK, 5); },
  hud: hud([[0, 9, "Image menu"]], 6.0),
  screenPoses: { SIDE: [640, 410, 1.5] },
  screenCam: [[0, "SIDE"]],
  imagePoses: { side: [1250, 820, 1900] },
  imageCam: [[0, "side"]],
  voice: [[0.4, "v25"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.2, UI.menuButton, { move: 0.7 }),
    ...PV.tap(1.5, UI.menuItem("Log brightness"), { move: 0.5 }),
  ],
});
