// Step 1: open it. Sample_01 of the CRC dataset in the viewer; Tools -> Single-cell
// analysis (⇧⌘A) is pressed, not sent: it opens another page (the notebook, made by
// prep.mjs notebook as the press would). Narration b01.
PV.story({
  duration: 7.8, hd: true, fadeIn: 0.01, fadeOut: 0.01,
  // windows from the image's own percentiles (as in the data-loading video, the same crop)
  async setup(h) {
    await h.sb.applyLaunchChannels([
      { name: "Hoechst", color: "#3a5596", range: [2200, 15000] },
      { name: "Pan-CK", color: "#2ee86b", range: [1100, 3300] },
      { name: "CD45", color: "#ff2b2b", range: [700, 2000] },
    ], { silent: true });
  },
  hud: hud(1, 7.8, 2.4),
  stepCards: [[0, 2.4, "Step 1", "Open the notebook"]],
  screenPoses: { MENU: [420, 230, 1.8] },
  screenCam: [[0, "F"], [2.4, "F"], [3.2, "MENU"], [7.8, "MENU"]],
  imagePoses: { whole: [1033, 1033, 2600] },
  imageCam: [[0, "whole"]],
  voice: [[0.3, "b01"]],
  captions: [[4.4, 7.6, "Tools → Single-cell analysis  ·  ⇧⌘A"]],
  cues: [
    [2.2, { do: "cursor", show: true }],
    ...PV.tap(2.4, UI.toolsMenu, { move: 1.0, ring: false }),
    ...PV.tap(4.3, 'a.dropdown-item[data-tool="scimap"]', { move: 0.9, press: true }),
  ],
});
