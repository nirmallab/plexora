// Part 3 card, then step 7: Saved views (the place-marking tool; no feature is
// called "landmark"). In close on the tumour edge, M saves the view ("View 1
// bookmarked"); out to the whole image; the pin opens the tray; its thumbnail
// flies back. Narration v21, v22.
// UI: key M (bookmarkTray.js), #viewer_bookmark_button, .plx-bookmark-open.
const LOOK = [HOECHST, ["AF1", null, null, false], ["CD31", null, null, false],
              ["CD45", "#ff2b2b", [2000, 5200]], ["CD68", null, null, false], ["Pan-CK", "#2ee86b", [200, 3800]]];
PV.story({
  duration: 13.8, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) { await UI.channels(h, LOOK, 3); },
  stepCards: [[0, 2.4, "Part 3", "Move around and keep your look"]],
  hud: hud([[2.6, 7, "Saved views"]], 13.8),
  imagePoses: { wide: [1033, 1033, 3150], spot: [1235, 858, 760] },
  imageCam: [[0, "wide"], [2.6, "wide"], [4.2, "spot"], [6.7, "spot"], [7.9, "wide"], [8.0, "free"]],   // free: the saved view flies back
  voice: [[2.8, "v21"], [7.6, "v22"]],
  cues: [
    [5.5, { do: "key", key: "m" }],
    [7.0, { do: "cursor", show: true }],
    ...PV.tap(7.4, "#viewer_bookmark_button", { move: 1.0 }),
    ...PV.tap(9.7, ".plx-bookmark-open", { move: 0.9 }),
  ],
});
