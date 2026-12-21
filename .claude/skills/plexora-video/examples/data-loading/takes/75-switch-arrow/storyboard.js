// Step 5, continued: Sample_03 opened from the list ("3 / 3", same channels,
// its own windows). The previous-sample arrow goes to Sample_02: a full page
// load again, so its press is the last beat and 80 films Sample_02.
// Narration v19a. UI it depends on: .dataset-nav-count,
// .dataset-nav-button[data-direction="previous"].
PV.story({
  duration: 3.0, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  async setup(h) {
    await h.sb.applyLaunchChannels([
      { name: "Hoechst", color: "#3a5596", range: [2400, 15600] },
      { name: "Pan-CK", color: "#2ee86b", range: [700, 3000] },
      { name: "CD45", color: "#ff2b2b", range: [2300, 4900] },
    ], { silent: true });
  },
  screenPoses: { NAV: [1480, 330, 1.75] },
  screenCam: [[0, "NAV"]],
  voice: [[0.5, "v19a"]],
  cues: [
    [0.1, { do: "ring", sel: ".dataset-nav-count", dur: 1.0 }],
    [0.2, { do: "cursor", show: true }],
    ...PV.tap(0.9, '.dataset-nav-button[data-direction="previous"]', { move: 0.9, press: true }),
  ],
});
