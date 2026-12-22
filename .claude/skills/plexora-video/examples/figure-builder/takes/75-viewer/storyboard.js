// Chapter 5, on: the viewer, editing panel C -- its captured view, outlined, and the
// dock's "Editing this panel". ⌘E opens Cell Explorer (phenotype, the table's first
// annotation); the Cells control set to Outlines, so the stain stays visible; Update
// panel saves the scene and a fresh preview. Its trip back to the canvas is stubbed
// out (take 76 opens the canvas). Narration k02-k04.
PV.story({
  duration: 15.4,
  hud: hud(LABEL, N, [[0.4, 5, "Overlays"]], 15.4),
  async setup(h) {
    // the way back to the canvas is the next take, not a reload mid-take
    window.PlexoraRouter.go = async () => {};
  },
  screenPoses: { SB: [330, 640, 1.5], DOCK: [1500, 480, 1.45] },
  screenCam: [[0, "F"], [5.8, "F"], [6.6, "SB"], [11.0, "SB"], [11.7, "DOCK"], [15.4, "DOCK"]],
  voice: [[0.5, "k02"], [6.0, "k03"], [12.6, "k04"]],
  cues: [
    [0, { do: "cursor", show: true }],
    [0.3, { do: "move", to: [1300, 900], dur: 0.6 }],
    [1.2, { do: "ring", sel: ".fb-viewfinder", dur: 3.2 }],
    [3.6, { do: "ring", sel: '.fb-dock [data-role="edit"]', dur: 2.0 }],
    [6.0, { do: "move", to: [700, 600], dur: 0.6 }],
    key(6.6, "Meta+e", "⌘+E"),
    ...PV.tap(9.0, UI.cellMode("outlines"), { move: 1.0 }),
    ...PV.tap(12.2, UI.editUpdate, { move: 1.0 }),
  ],
});
