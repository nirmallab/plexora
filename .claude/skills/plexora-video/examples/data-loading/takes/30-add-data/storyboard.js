// Step 3, continued: the project's edit page. Segmentation Mask "Browse..." -> the explorer
// (opens in the image's folder) -> Sample_01_mask.ome.tif -> Select; Data
// "Browse..." -> Sample_01.csv -> Select; the page scrolls to Save. Save
// returns to the viewer (another page), so its press is the last beat;
// prep.mjs add-data then saves the same two paths for real.
// UI it depends on: the two .browse-button next to #edit_segmentation and
// #edit_data (the first two on the page), .plx-explorer-name,
// .plx-explorer-primary, #edit_save (below the fold at 1080 px).
const name = (n) => () => [...document.querySelectorAll(".plx-explorer-name")].find((e) => e.textContent.trim() === n);
const browse = (field) => () => document.querySelector(field)?.closest("div:has(.browse-button)")?.querySelector(".browse-button");
const SCROLL = [10.6, 11.3, 112];   // from, to (s), px: to the bottom of the page (it is 1192 px tall)
PV.story({
  duration: 13.0, hd: false, fadeIn: 0.01, fadeOut: 0.01,
  screenPoses: { FORM: [960, 560, 1.45], SAVE: [1000, 700, 1.45] },
  screenCam: [[0, "F"], [1.0, "F"], [1.8, "FORM"], [10.6, "FORM"], [11.3, "SAVE"]],
  tracks(s) {
    const k = PV.ease(PV.clamp01((s - SCROLL[0]) / (SCROLL[1] - SCROLL[0])));
    document.scrollingElement.scrollTop = Math.round(k * SCROLL[2]);
  },
  voice: [[1.8, "v10a"], [6.0, "v10b"], [11.5, "v10c"]],
  cues: [
    [0.3, { do: "cursor", show: true }],
    ...PV.tap(1.7, browse("#edit_segmentation"), { move: 1.0 }),
    ...PV.tap(3.4, name("Sample_01_mask.ome.tif"), { move: 0.8 }),
    ...PV.tap(4.7, ".plx-explorer-primary", { move: 0.7 }),
    ...PV.tap(5.9, browse("#edit_data"), { move: 0.9 }),
    ...PV.tap(7.5, name("Sample_01.csv"), { move: 0.8 }),
    ...PV.tap(8.8, ".plx-explorer-primary", { move: 0.7 }),
    [10.0, { do: "ring", sel: "#edit_data", dur: 0.9, focus: false }],
    ...PV.tap(11.3, "#edit_save", { move: 0.8, press: true }),
  ],
});
