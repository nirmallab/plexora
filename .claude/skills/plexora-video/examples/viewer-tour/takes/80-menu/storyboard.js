// Step 9, first half: the Image card's "..." menu, and Copy rendering settings
// (85-paste pastes it onto Sample_02). Narration v24, v26.
// UI: .layer-card-menu on [data-layer-card="__image__"], .plx-menu items by aria-label.
const LOOK = [HOECHST, ["AF1", null, null, false], ["CD31", null, null, false],
              ["CD45", "#ff2b2b", [2000, 5200]], ["CD68", null, null, false], ["Pan-CK", "#2ee86b", [200, 3800]]];
PV.story({
  duration: 8.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) { await UI.channels(h, LOOK, 3); },
  hud: hud([[0, 9, "Image menu"]], 8.4),
  screenPoses: { SIDE: [640, 410, 1.5] },
  screenCam: [[0, "SIDE"]],
  imagePoses: { side: [1250, 820, 1900] },
  imageCam: [[0, "side"]],
  voice: [[0.4, "v24"], [3.9, "v26"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.6, UI.menuButton, { move: 0.9 }),
    // "Copy rendering takes every channel's colour and contrast"
    ...PV.tap(4.0, UI.menuItem("Copy rendering settings"), { move: 0.7 }),
  ],
});
