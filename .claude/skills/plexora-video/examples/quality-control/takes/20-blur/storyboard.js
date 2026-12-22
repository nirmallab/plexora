// Step 2, Blur: Run (a real wait, cut; the caption says how long it took), the 0.0%
// summary, the section with Hoechst's threshold, then Heatmap over the tissue and off
// again. Narration c01-c03.
PV.story({
  duration: 22.0, hd: true,
  stepCards: [[0, 2.4, "Step 2", "Run the checks"]],
  async setup(h) {
    await UI.channels(h, [HOECHST], 0); UI.imageCardFolded();
    UI.section("stain", false); UI.section("roi", false); UI.section("blur", false);
  },
  tracks(s) { UI.cellMode("none"); },
  hud: hud(LABEL, N, [[0.4, 2, CH[2]]], 22.0),
  screenPoses: { PANEL: [300, 420, 1.75] },
  screenCam: [[0, "F"], [2.4, "F"], [3.1, "PANEL"], [11.0, "PANEL"], [11.8, "F"], [15.6, "F"], [16.4, "PANEL"], [22.0, "PANEL"]],
  imagePoses: { whole: PLACES.whole },
  imageCam: [[0, "whole"]],
  voice: [[0.3, "c01"], [6.6, "c02"], [10.2, "c03"]],
  captions: [[5.2, 9.0, () => `Blur · measured in ${UI.secs("blur", 1)}`]],
  cues: [
    [2.2, { do: "cursor", show: true }],
    ...PV.tap(2.6, UI.run("blur"), { move: 1.0 }),
    [4.1, { do: "wait", label: "Blur QC", max: 120,
            until: () => document.querySelector("#qc_tool_blur")?.getAttribute("data-state") === "done"
              && /%/.test(document.querySelector("#qc_blur_summary")?.textContent || "") }],
    [4.2, { do: "call", fn: UI.runTime("blur") }],
    [4.3, { do: "call", fn: () => UI.section("blur", true) }],
    // "Nothing here is out of focus. Zero percent."
    [6.7, { do: "ring", sel: UI.summary("blur"), dur: 3.0 }],
    // "The heatmap shows every tile's score."
    ...PV.tap(10.2, UI.blurHeat, { move: 0.9 }),
    [12.2, { do: "move", to: [1150, 560], dur: 1.0 }],
    // "Each channel has its own threshold: drag it ... without measuring again."
    [16.2, { do: "move", to: UI.blurSlider, dur: 0.9 }],
    [16.4, { do: "ring", sel: UI.blurRow, dur: 3.6 }],
    ...PV.tap(20.0, UI.blurHeat, { move: 0.7 }),
  ],
});
