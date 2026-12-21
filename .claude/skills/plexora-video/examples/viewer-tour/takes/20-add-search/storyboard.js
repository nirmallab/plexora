// Steps 2 and 3: Add slot puts the next unused marker (Argo550) in a new row;
// its name is the search box: "pan" filters the list to Pan-CK, picked; then
// its swatch turns it green. Narration v07-v09.
// UI: #add_channel_button, .marker-combobox-input, .marker-combobox-option[data-value].
PV.story({
  duration: 12.2, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await UI.channels(h, [HOECHST, ["AF1", null, null, false], ["CD31", null, null, false],
                          ["CD45", "#ff2b2b", [400, 9700]], ["CD68", null, null, false]], 3);
  },
  hud: hud([[0, 2, "Add a channel"], [3.3, 3, "Search for a channel"]], 12.2),
  screenPoses: { SIDE: [640, 410, 1.5] },
  screenCam: [[0, "SIDE"]],
  imagePoses: { side: [1250, 820, 1900] },
  imageCam: [[0, "side"]],
  voice: [[0.4, "v07"], [3.4, "v08"], [7.0, "v09"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.3, "#add_channel_button", { move: 1.0 }),
    // "click its name and start typing"
    ...PV.tap(3.6, UI.inRow("Argo550", ".marker-combobox-input"), { move: 0.9 }),
    [5.4, { do: "type", text: "pan", cps: 7 }],
    // "Pick Pan-CK, for the tumour, and give it its own colour"
    ...PV.tap(6.9, UI.option("Pan-CK"), { move: 0.7 }),
    ...PV.tap(8.6, UI.inRow("Pan-CK", ".channel-color-swatch"), { move: 0.6 }),
    ...PV.tap(9.9, UI.swatch("Green"), { move: 0.6 }),
  ],
});
