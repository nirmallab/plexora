// Part 1, chapter 1: open the tool. Tools -> ROI (or Command D); the first-open dialog
// (image and cell id columns) answered with Continue; the panel and the draw bar.
// Narration b01-b03.
PV.story({
  duration: 16.0, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST, PANCK_G], 0); },
  hud: hud(P1, 4, [[0.4, 1, "Open the tool"]], 16.0),
  screenPoses: { MENU: [330, 200, 1.9], DLG: [960, 540, 1.55], PANEL: [200, 420, 1.9], BAR: [1240, 120, 2.1] },
  screenCam: [[0, "F"], [0.6, "F"], [1.4, "MENU"], [4.2, "MENU"], [5.2, "DLG"], [9.6, "DLG"], [10.6, "PANEL"],
              [12.6, "PANEL"], [13.4, "BAR"], [15.0, "BAR"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "b01"], [5.0, "b02"], [10.9, "b03"]],
  captions: [[1.0, 4.6, "Tools → ROI   ·   ⌘D"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.9, UI.toolsMenu, { move: 0.9, ring: false }),
    ...PV.tap(2.4, UI.toolsRoi, { move: 0.7 }),
    // "The first time, Plexora checks which columns name the image and the cells."
    [5.6, { do: "ring", sel: "dialog[open]", dur: 3.0 }],
    ...PV.tap(8.4, UI.setupContinue, { move: 0.9 }),
    // "The panel lists your categories. The drawing tools sit above the image."
    [11.0, { do: "ring", sel: "#roi_panel_section", dur: 2.0 }],
    [11.2, { do: "move", to: "#roi_category_name", dur: 1.0 }],
    [13.5, { do: "ring", sel: "#roi_toolbar", dur: 2.0 }],
    [13.6, { do: "move", to: "#roi_tool_polygon", dur: 1.0 }],
  ],
});
