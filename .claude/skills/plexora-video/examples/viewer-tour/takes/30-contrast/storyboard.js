// Step 4: contrast. CD45 is selected by a row click; the shared contrast bar
// above the rows drives it: the minimum dragged up (background clears), the
// maximum dragged down (positive cells brighten), then the row's Auto wand.
// The handles follow the cursor through the slider's own input path (ui.js slide()). Narration v10-v12.
// UI: #channel_contrast (.plx-slider-track, --plx-lo/--plx-hi), .channel-slot-auto.
PV.story({
  duration: 16.2, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["AF1", null, null, false], ["CD31", null, null, false],
                          ["CD45", "#ff2b2b", [400, 9700]], ["CD68", null, null, false],
                          ["Pan-CK", "#2ee86b", [200, 3800]]], 5);
  },
  hud: hud([[0, 4, "Adjust contrast"]], 16.2),
  screenPoses: { SIDE: [640, 410, 1.5] },
  screenCam: [[0, "SIDE"]],
  imagePoses: { side: [1250, 820, 1900] },
  imageCam: [[0, "side"]],
  tracks(s) { slide.track(s); },
  voice: [[0.4, "v10"], [6.4, "v11"], [11.8, "v12"]],
  cues: [
    [0, { do: "cursor", show: true }],
    // "Select it"
    [1.6, { do: "move", to: UI.rowBody("CD45"), dur: 0.9 }],
    [2.0, { do: "ring", sel: () => UI.row("CD45"), dur: 1.4 }],
    [2.8, { do: "click" }],
    // "use the contrast bar above the rows"
    [3.9, { do: "ring", sel: "#channel_contrast", dur: 2.3 }],
    // "Raise the minimum ... Lower the maximum"
    ...slide(6.4, "lo", 2000, { move: 0.7, carry: 1.2 }),
    ...slide(8.9, "hi", 5200, { move: 0.6, carry: 1.1 }),
    // "Or press Auto"
    ...PV.tap(11.9, UI.inRow("CD45", ".channel-slot-auto"), { move: 0.8 }),
  ],
});
