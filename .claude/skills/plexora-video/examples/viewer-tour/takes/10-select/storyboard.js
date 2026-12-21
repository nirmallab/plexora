// Part 1 card, then step 1: select a channel. A row click selects CD45 and
// switches it on; its swatch turns it red; the eye hides and shows Hoechst;
// K steps the selected row through the markers and Escape puts CD45 back.
// Narration v03-v06. Starts as a fresh project opens: Hoechst on and selected,
// AF1, CD31, CD45, CD68 off (the viewer's own first rows for this image).
// UI: .channel-slot rows, .channel-color-swatch, .color-swatch-popover, .channel-slot-eye,
// .channel-contrast-next (the K button).
PV.story({
  duration: 20.4, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["AF1", null, null, false], ["CD31", null, null, false],
                          ["CD45", null, [400, 9700], false], ["CD68", null, null, false]], 0);
  },
  stepCards: [[0, 2.4, "Part 1", "See your markers"]],
  hud: hud([[2.6, 1, "Select a channel"]], 20.4),
  // SIDE: the Image card and the left of the tissue, 1.5x
  screenPoses: { SIDE: [640, 410, 1.5] },
  screenCam: [[0, "F"], [2.5, "F"], [3.4, "SIDE"]],
  imagePoses: { side: [1250, 820, 1900] },
  imageCam: [[0, "side"]],
  voice: [[2.8, "v03"], [8.2, "v04"], [11.6, "v05"], [14.9, "v06"]],
  cues: [
    [3.0, { do: "cursor", show: true }],
    // "Click a row to select it, and switch it on"
    [3.3, { do: "move", to: UI.rowBody("CD45"), dur: 1.1 }],
    [3.8, { do: "ring", sel: () => UI.row("CD45"), dur: 2.4 }],
    [5.6, { do: "click" }],
    // "Click the colour swatch"
    ...PV.tap(8.3, UI.inRow("CD45", ".channel-color-swatch"), { move: 0.8 }),
    ...PV.tap(10.0, UI.swatch("Red"), { move: 0.6 }),
    // "The eye hides a channel, and keeps its settings": off, then on again
    ...PV.tap(11.7, UI.inRow("Hoechst", ".channel-slot-eye"), { move: 0.9 }),
    [13.9, { do: "click" }],
    // "Press J and K to step through every marker. Escape puts it back."
    [15.1, { do: "ring", sel: ".channel-contrast-next", dur: 2.6 }],
    [15.9, { do: "key", key: "k" }],
    [16.8, { do: "key", key: "k" }],
    [18.4, { do: "key", key: "Escape" }],
  ],
});
