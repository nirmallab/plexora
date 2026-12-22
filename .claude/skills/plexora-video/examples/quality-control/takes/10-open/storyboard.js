// Step 1: open QC. The sample on its own (Hoechst: high background, the bright arc), then
// Tools -> Quality Control; the first-open dialog (columns filled from the table) answered
// with Continue; the panel: one check per kind of problem. Registration shows "1 DNA"
// (Orion images every marker in one round: nothing to align); Low quality staining is
// read in an AI session. Narration b01-b06.
PV.story({
  duration: 33.6, hd: true,
  stepCards: [[0, 2.4, "Step 1", "Open Quality Control"]],
  async setup(h) { await UI.channels(h, [HOECHST], 0); UI.imageCardFolded(); },
  tracks(s) { UI.cellMode("none"); },
  hud: hud(LABEL, N, [[0.4, 1, CH[1]]], 33.6),
  screenPoses: { MENU: [330, 200, 1.9], DLG: [960, 545, 1.5], PANEL: [300, 420, 1.75] },
  screenCam: [[0, "F"], [5.2, "F"], [5.9, "MENU"], [8.7, "MENU"], [9.5, "DLG"], [15.6, "DLG"], [16.4, "PANEL"], [33.6, "PANEL"]],
  imagePoses: { whole: PLACES.whole, arc: [1500, 760, 2300] },
  imageCam: [[0, "whole"], [2.6, "whole"], [4.6, "arc"], [16.0, "arc"], [17.0, "whole"]],
  voice: [[0.3, "b01"], [5.6, "b02"], [9.2, "b03"], [16.6, "b04"], [19.3, "b05"], [28.3, "b06"]],
  cues: [
    [2.4, { do: "cursor", show: true }],
    // "...a bright arc runs through the tissue": point along it
    [2.6, { do: "move", to: UI.at(1330, 520), dur: 1.0 }],
    [3.8, { do: "move", to: UI.at(1420, 1000), dur: 1.0 }],
    ...PV.tap(5.6, UI.toolsMenu, { move: 0.9, ring: false }),
    ...PV.tap(7.2, UI.toolsQc, { move: 0.7 }),
    // "The first time, it confirms the columns it will read..."
    [9.8, { do: "ring", sel: "dialog[open]", dur: 3.6 }],
    ...PV.tap(13.7, UI.setupContinue, { move: 0.9 }),
    // "There is one check for each kind of problem."
    [16.8, { do: "ring", sel: UI.panel, dur: 2.2 }],
    // "Registration compares the DNA stain of every cycle ... nothing to align."
    [19.4, { do: "move", to: UI.summary("reg"), dur: 1.0 }],
    [19.6, { do: "ring", sel: UI.head("reg"), dur: 7.6 }],
    // "Low quality staining is judged in an AI session."
    [28.4, { do: "move", to: () => document.querySelector("#qc_stain_fold .qc-tool-title"), dur: 0.9 }],
    [28.6, { do: "ring", sel: UI.tool("stain"), dur: 4.4 }],
  ],
});
