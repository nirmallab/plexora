// Chapter 1: open the tool. Tools -> Cell Explorer (or Command E); the first-open dialog
// (cell id and position columns) answered with Continue; every cell coloured by
// phenotype, and the legend's counts. Narration b01-b03.
PV.story({
  duration: 17.5, hd: true,
  async setup(h) { await UI.channels(h, [HOECHST], 0); },
  hud: hud(LABEL, N, [[0.4, 1, "Open the tool"]], 17.5),
  screenPoses: { MENU: [330, 200, 1.9], DLG: [960, 540, 1.55], PANEL: [300, 560, 1.75] },
  screenCam: [[0, "F"], [0.6, "F"], [1.4, "MENU"], [4.2, "MENU"], [5.0, "DLG"], [10.4, "DLG"], [11.2, "F"],
              [12.6, "F"], [13.5, "PANEL"], [17.5, "PANEL"]],
  imagePoses: { whole: [1033, 1033, 3110] },
  imageCam: [[0, "whole"]],
  voice: [[0.4, "b01"], [4.9, "b02"], [11.2, "b03"]],
  captions: [[1.0, 4.6, "Tools → Cell Explorer   ·   ⌘E"]],
  cues: [
    [0, { do: "cursor", show: true }],
    ...PV.tap(0.9, UI.toolsMenu, { move: 0.9, ring: false }),
    ...PV.tap(2.4, UI.toolsCex, { move: 0.7 }),
    // "The first time, Plexora checks which columns hold the cell ID and position."
    [5.4, { do: "ring", sel: "dialog[open]", dur: 3.4 }],
    ...PV.tap(9.2, UI.setupContinue, { move: 0.8 }),
    // "Every cell takes the colour of its phenotype, and the legend counts each one."
    [10.6, { do: "move", to: [1780, 900], dur: 0.9 }],
    [13.8, { do: "ring", sel: UI.legend, dur: 3.0 }],
    [14.0, { do: "move", to: off(UI.row("Epithelial"), 90, 0), dur: 1.0 }],
  ],
});
