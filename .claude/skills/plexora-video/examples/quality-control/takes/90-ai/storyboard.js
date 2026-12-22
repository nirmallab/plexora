// Close: Plexora AI's QC session, shown, not run. The AI panel opens; AI Quality Control
// and its button are pointed at; nothing is clicked (stubs.mjs refuses a run and shows a
// placeholder balance). Narration j01.
PV.story({
  duration: 15.4, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST], 0); UI.imageCardFolded();
    for (const k of ["stain", "blur", "art", "seg"]) UI.section(k, false);
    UI.section("roi", true);
  },
  tracks(s) { UI.cellMode("none"); },
  hud: hud(LABEL, N, [[0.4, 5, CH[5]]], 15.4),
  screenPoses: { AI: [300, 95, 2.2], DLG: [960, 560, 1.55] },
  screenCam: [[0, "F"], [0.4, "F"], [1.0, "AI"], [2.4, "AI"], [3.2, "DLG"], [15.4, "DLG"]],
  imagePoses: { whole: PLACES.whole },
  imageCam: [[0, "whole"]],
  voice: [[0.5, "j01"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.6, UI.aiButton, { move: 0.9 }),
    [3.4, { do: "ring", sel: UI.aiBlock, dur: 8.6, focus: false }],
    [4.2, { do: "move", to: UI.aiQcButton, dur: 1.0 }],
    key(13.4, "Escape", "esc"),
  ],
});
