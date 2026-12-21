// The image open on its own (no mask, no data yet); the camera eases in a
// little. Then Step 3's card, and the cursor goes to "Add Seg Mask / Data".
// That link opens the project's edit page (another page), so its press is
// the last beat. Narration v08, v09.
// UI it depends on: #cell_data_cta.
PV.story({
  duration: 7.6, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  // DNA only, as the image opens; window from its own percentiles (README).
  async setup(h) {
    await h.sb.applyLaunchChannels([{ name: "DNA_6", color: "#3a5596", range: [4000, 30000] }], { silent: true });
  },
  imagePoses: { whole: [1255, 1570, 4300], closer: [1255, 1570, 3700] },
  imageCam: [[0, "whole"], [3.2, "closer"]],
  stepCards: [[3.0, 2.5, "Step 3", "Add mask and cell data"]],
  voice: [[0.4, "v08"], [3.3, "v09"]],
  cues: [
    [5.4, { do: "cursor", show: true }],
    ...PV.tap(5.5, "#cell_data_cta", { move: 1.0, press: true }),
  ],
});
