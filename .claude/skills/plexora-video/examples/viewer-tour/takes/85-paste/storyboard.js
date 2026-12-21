// Step 9, second half, on Sample_02 (crop C37): Paste rendering settings gives
// it Sample_01's look; Clear rendering settings puts every channel back to the
// viewer's own defaults; the notice's Undo brings the look back. Narration v27, v28.
// (Log brightness is 88-log, on Sample_01: on C37 with this look Log dims Pan-CK.)
// The clipboard is per browser session (renderClipboard.js, sessionStorage) and
// every take is a new browser, so setup puts in it exactly what 80-menu copies:
// renderClipboard.copyRendering(), the same call the menu's Copy makes.
// UI: .layer-card-menu, .plx-menu items by aria-label, the notice's Undo button.
const COPIED = { opacity: 1, hd: true, slots: [
  { index: 0, name: "Hoechst", colorHex: "#3a5596", enabled: true, visible: true, range: [2000, 14000], curve: null, source: "user" },
  { index: 1, name: "AF1", colorHex: "#ff2d2d", enabled: false, visible: true, range: null, curve: null, source: null },
  { index: 2, name: "CD31", colorHex: "#2bd46f", enabled: false, visible: true, range: null, curve: null, source: null },
  { index: 3, name: "CD45", colorHex: "#ff2b2b", enabled: true, visible: true, range: [2000, 5200], curve: null, source: "user" },
  { index: 4, name: "CD68", colorHex: "#ffd60a", enabled: false, visible: true, range: null, curve: null, source: null },
  { index: 17, name: "Pan-CK", colorHex: "#2ee86b", enabled: true, visible: true, range: [200, 3800], curve: null, source: "user" },
] };
const undo = () => [...document.querySelectorAll("button")].find((b) => b.offsetParent && b.innerText.trim() === "Undo");
PV.story({
  duration: 9.8, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    // Sample_02 as it first opens: Hoechst on, auto-levelled; the next four off
    await UI.channels(h, [["Hoechst"], ["AF1", null, null, false], ["CD31", null, null, false],
                          ["CD45", null, null, false], ["CD68", null, null, false]], 0);
    window.PlexoraRenderClipboard.copyRendering(COPIED, "sample_01");
  },
  hud: hud([[0, 9, "Image menu"]], 9.8),
  screenPoses: { SIDE: [640, 410, 1.5] },
  screenCam: [[0, "SIDE"], [6.3, "SIDE"], [7.0, "F"]],
  imagePoses: { side: [1250, 820, 1900] },
  imageCam: [[0, "side"]],
  voice: [[0.4, "v27"], [4.4, "v28"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.3, UI.menuButton, { move: 0.8 }),
    ...PV.tap(1.7, UI.menuItem("Paste rendering settings"), { move: 0.5 }),
    ...PV.tap(4.2, UI.menuButton, { move: 0.6 }),
    ...PV.tap(5.4, UI.menuItem("Clear rendering settings"), { move: 0.5 }),
    ...PV.tap(7.0, undo, { move: 0.8 }),
  ],
});
