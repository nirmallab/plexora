// Step 2, Artifacts: Run (a real wait, cut), Fold / Tear / Debris / Saturation with their
// counts and thresholds; the one debris on the tissue: the detector's hover card, a click
// shows its channel (PD-1); then the settings menu -> "Add artifact regions to ROI QC…"
// -> Add regions. Narration d01-d04.
const DEB = PLACES.debris;
PV.story({
  duration: 31.0, hd: true,
  async setup(h) {
    await UI.channels(h, [HOECHST], 0); UI.imageCardFolded();
    UI.section("stain", false); UI.section("roi", false); UI.section("art", false);
  },
  tracks(s) {
    UI.cellMode("none");
    holdHover(s, [[16.6, 19.2, 1842, 372]]);
  },
  hud: hud(LABEL, N, [[0.4, 2, CH[2]]], 31.0),
  screenPoses: { PANEL: [300, 420, 1.75], DLG: [960, 545, 1.5] },
  screenCam: [[0, "F"], [0.5, "F"], [1.2, "PANEL"], [13.6, "PANEL"], [14.4, "F"], [21.6, "F"], [22.4, "PANEL"],
              [25.4, "PANEL"], [26.2, "DLG"], [31.0, "DLG"]],
  imagePoses: { whole: PLACES.whole, debris: DEB },
  imageCam: [[0, "whole"], [14.2, "whole"], [15.6, "debris", 1.4], [21.4, "debris"], [22.4, "whole"]],
  voice: [[0.4, "d01"], [7.3, "d02"], [14.0, "d03"], [22.0, "d04"]],
  captions: [[5.0, 8.8, () => `Artifacts · every channel in ${UI.secs("artifacts")}`]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.8, UI.run("art"), { move: 1.0 }),
    [2.4, { do: "wait", label: "Artifact Detector", max: 300,
            until: () => document.querySelector("#qc_tool_art")?.getAttribute("data-state") === "done"
              && /^\d+$/.test((document.querySelector("#qc_art_summary")?.textContent || "").trim()) }],
    [2.5, { do: "call", fn: UI.runTime("artifacts") }],
    [2.6, { do: "call", fn: () => UI.section("art", true) }],
    // "It found one piece of debris. Each kind has its own threshold..."
    [7.6, { do: "move", to: () => document.querySelector('#qc_art_cats .qc-art-cat[data-key="debris"] .qc-art-count'), dur: 0.9 }],
    [7.8, { do: "ring", sel: UI.artCat("debris"), dur: 2.6 }],
    [10.6, { do: "ring", sel: UI.artCats, dur: 2.8 }],
    [10.8, { do: "move", to: () => document.querySelector('#qc_art_cats .qc-art-cat[data-key="fold"] .qc-art-slider'), dur: 1.0 }],
    // "Hover it on the image ... Click, and its channel is shown. A bright speck, in PD-1."
    [15.7, { do: "move", to: UI.at(1842, 372), dur: 0.8 }],
    [19.3, { do: "click" }],
    // "...add the artifact regions to ROI QC."
    ...PV.tap(22.2, UI.artEdit, { move: 1.0 }),
    ...PV.tap(24.0, UI.menuItem("Add artifact regions to ROI QC"), { move: 0.7 }),
    [26.6, { do: "ring", sel: "dialog[open]", dur: 2.0 }],
    ...PV.tap(28.2, UI.dialogBtn("Add regions"), { move: 0.9 }),
  ],
});
