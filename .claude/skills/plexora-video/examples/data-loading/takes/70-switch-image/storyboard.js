// Step 5: Sample_01 of the dataset in the viewer, filmed wide so the image
// and the dataset navigation (top right, "1 / 3") are both in frame. The
// counter opens the dataset's thumbnails; Sample_03 is picked. That is a
// full page load (datasetNav.js go(); the channels carry over), so its press
// is the last beat and 75 films Sample_03. Narration v17, v18.
// UI it depends on: .dataset-nav-count, .dataset-nav-strip-item[data-sample].
PV.story({
  duration: 6.2, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  // Three channels with windows from the image's own percentiles (README):
  // in HD these crops can open with a collapsed window (~36800-36864) that
  // draws black, so the take sets its windows before frame 0.
  async setup(h) {
    await h.sb.applyLaunchChannels([
      { name: "Hoechst", color: "#3a5596", range: [2200, 15000] },
      { name: "Pan-CK", color: "#2ee86b", range: [1100, 3300] },
      { name: "CD45", color: "#ff2b2b", range: [700, 2000] },
    ], { silent: true });
  },
  stepCards: [[0, 2.4, "Step 5", "Switch between images"]],
  // the full window for the step card, then in on the dataset navigation as the cursor goes there
  screenPoses: { NAV: [1480, 330, 1.75] },
  screenCam: [[0, "F"], [2.3, "F"], [3.2, "NAV"]],
  voice: [[0.3, "v17"], [2.7, "v18"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    ...PV.tap(2.5, ".dataset-nav-count", { move: 1.0 }),
    ...PV.tap(4.3, '.dataset-nav-strip-item[data-sample="Sample_03"]', { move: 0.9, press: true }),
  ],
});
