// Step 2: Plexora's home page. File -> Settings (pressed: it opens another page).
// Narration c01.
PV.story({
  duration: 6.4, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  stepCards: [[0, 2.4, "Step 2", "Activate in Settings"]],
  hud: hud(2, 6.4, 2.6),
  screenPoses: { MENU: [330, 200, 2.0] },
  screenCam: [[0, "F"], [2.6, "F"], [3.3, "MENU"], [6.4, "MENU"]],
  voice: [[0.3, "c01"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    ...PV.tap(3.0, UI.fileMenu, { move: 0.9 }),
    ...PV.tap(4.6, UI.settingsItem, { move: 0.6, press: true }),
  ],
});
